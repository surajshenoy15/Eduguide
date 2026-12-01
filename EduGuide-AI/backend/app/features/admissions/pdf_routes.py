
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import uuid

from pathlib import Path
from datetime import date

from fastapi import (
    APIRouter, Depends, File, Form,
    HTTPException, UploadFile
)

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import admin_user
from app.core.models import (
    User, DataImport, AdmissionSource, AuditLog
)

from app.integrations.r2 import store

router = APIRouter(
    prefix="/admin/data",
    tags=["Cutoff PDF ingestion"]
)

MAX_BYTES = 32 * 1024 * 1024

ACTION = "stage_cutoff_pdf_v1"


@router.get("/pdf-imports")
def pdf_imports(
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    rows = db.execute(
        select(AdmissionSource, AuditLog)
        .join(AuditLog, AuditLog.resource == AdmissionSource.id)
        .where(AuditLog.action == ACTION)
        .order_by(AdmissionSource.created_at.desc())
        .limit(100)
    ).all()

    return [{
        "id": source.id,
        "status": source.status,
        **audit.details
    } for source, audit in rows]


@router.post("/pdf-imports", status_code=201)
def upload_cutoff_pdf(
    file: UploadFile = File(...),
    exam: str = Form(...),
    year: int = Form(...),
    round_no: int = Form(...),
    quota: str = Form(...),
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    exam = exam.strip().upper()
    quota = quota.strip().upper()

    if exam not in {"KCET", "COMEDK"}:
        raise HTTPException(422, "Unsupported examination")

    if not 2022 <= year <= date.today().year + 2:
        raise HTTPException(422, "Unsupported admission year")

    if not 1 <= round_no <= (4 if exam == "COMEDK" else 3):
        raise HTTPException(422, "Unsupported counselling round")

    if quota not in {"GENERAL", "HK"}:
        raise HTTPException(422, "Invalid quota")

    if exam == "COMEDK" and quota != "GENERAL":
        raise HTTPException(422, "COMEDK does not use the KCET HK quota")

    filename = (
        file.filename or ""
    ).replace("\\", "/").rsplit("/", 1)[-1]

    if (
        not filename.lower().endswith(".pdf")
        or len(filename) > 200
        or not re.fullmatch(r"[\w. ()-]+", filename)
    ):
        raise HTTPException(422, "Select a valid PDF file")

    try:

        raw = file.file.read(MAX_BYTES + 1)

    finally:

        file.file.close()

    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Maximum PDF size is 32 MB")

    if not raw.startswith(b"%PDF-"):
        raise HTTPException(422, "Invalid PDF content")

    digest = hashlib.sha256(raw).hexdigest()

    previous = db.scalar(
        select(AdmissionSource).where(
            AdmissionSource.upload_sha256 == digest,
            AdmissionSource.exam == exam,
            AdmissionSource.year == year,
            AdmissionSource.round == f"Round {round_no}",
            AdmissionSource.quota == quota,
            AdmissionSource.status.in_([
                "pdf_candidate", "pdf_needs_review"
            ])
        )
    )

    if previous:

        raise HTTPException(
            409, "This exact PDF is already staged for this scope"
        )

    with tempfile.TemporaryDirectory(
        prefix="eduguide-cutoff-"
    ) as directory:

        work = Path(directory)
        path = work / "source.pdf"
        path.write_bytes(raw)

        try:

            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "app.features.admissions.pdf_extractor",
                    str(path),
                    str(work),
                    exam,
                    str(year),
                    str(round_no),
                    quota
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=420,
                check=False
            )

        except subprocess.TimeoutExpired:

            raise HTTPException(
                422,
                "PDF processing exceeded its time limit"
            )

        result_file = work / "result.json"

        if result.returncode != 0 or not result_file.exists():

            raise HTTPException(
                422,
                "PDF layout or document scope not supported. "
                "Check the exam, year, round, quota and original document."
            )

        output = json.loads(
            result_file.read_text(encoding="utf-8")
        )

        summary = output["summary"]
        rows = output["rows"]

        if (
            summary["pdf_sha256"] != digest
            or summary["records"] != len(rows)
            or summary["production_approved"] is not False
        ):
            raise HTTPException(500, "Extraction integrity check failed")

        # Automatic identity checks before staging.
        if get_settings().real_staging:

            from .automatic_identity import validate

            try:
                summary["identity_validation"] = validate(
                    rows, summary
                )

            except (OSError, ValueError, KeyError, TypeError):

                raise HTTPException(
                    503,
                    "Historical identity registry unavailable"
                )

            # New uploads must not enter student forecasts
            # until the source release workflow authorizes them.

            issues = list(summary["issues"])

            issues.append(
                "IDENTITY_RELEASE_AUTHORIZATION_REQUIRED"
            )

            if summary["identity_validation"]["status"] != (
                "READY_FOR_SOURCE_AUTHORIZATION"
            ):

                issues.append(
                    "AUTOMATIC_IDENTITY_REVIEW_REQUIRED"
                )

            summary["issues"] = list(dict.fromkeys(issues))
            summary["status"] = "pdf_needs_review"

        import_id = uuid.uuid4().hex
        source_id = uuid.uuid4().hex

        prefix = f"imports/cutoff-pdf/{import_id}"

        try:

            object_key = store(
                raw,
                prefix + "/source.pdf",
                "application/pdf"
            )

            evidence_keys = []

            for evidence in sorted(work.glob("*-raw-tables.jsonl")):

                evidence_keys.append(store(
                    evidence.read_bytes(),
                    prefix + "/raw-tables.jsonl",
                    "application/x-ndjson"
                ))

            # V606_ARCHIVE_EVIDENCE

            import csv
            import io

            fields = sorted({
                key for row in rows for key in row
            })

            csv_buffer = io.StringIO(newline="")

            writer = csv.DictWriter(
                csv_buffer,
                fieldnames=fields
            )

            writer.writeheader()
            writer.writerows(rows)

            evidence_keys.append(
                store(
                    csv_buffer.getvalue().encode("utf-8"),
                    prefix + "/extracted-cutoffs.csv",
                    "text/csv"
                )
            )

            evidence_payload = {

                "version": "r2-document-storage-v606",

                "source_sha256": digest,

                "source_id": source_id,

                "import_id": import_id,

                "validation": summary,

                "record_count": len(rows),

                "evidence_keys": list(evidence_keys),

                "production_approved": False
            }

            evidence_keys.append(
                store(
                    json.dumps(
                        evidence_payload,
                        ensure_ascii=False,
                        allow_nan=False
                    ).encode("utf-8"),

                    prefix + "/validation.json",

                    "application/json"
                )
            )

        except Exception:

            raise HTTPException(
                503, "Private document storage unavailable"
            )

        batch = DataImport(
            id=import_id,
            filename=filename,
            object_key=object_key,
            status=summary["status"],
            rows=rows,
            errors=summary["issues"],
            uploaded_by=user.id
        )

        source = AdmissionSource(
            id=source_id,
            import_id=import_id,
            upload_sha256=digest,
            document_sha256=digest,
            exam=exam,
            year=year,
            round=f"Round {round_no}",
            quota=quota,
            publication_date=summary["publication_date"],
            status=summary["status"],
            is_current=False
        )

        summary["filename"] = filename

        db.add(batch)
        db.flush()

        db.add(source)
        db.flush()

        db.add(AuditLog(
            actor_id=user.id,
            action=ACTION,
            resource=source_id,
            details={
                **summary,
                "evidence_keys": evidence_keys
            }
        ))

        db.commit()

        return {
            "id": source_id,
            **summary,
            "preview": rows[:10]
        }



# Dynamic prediction preview uses the existing admin API.

import os

from app.core.config import get_settings

from app.features.predictions.dynamic_forecast import (
    preview as dynamic_forecast_preview
)


@router.get("/forecast-preview")
def forecast_preview(
    exam: str,
    year: int,
    round_no: int,
    as_of_round: int = 0,
    quota: str = "GENERAL",
    category: str = "GM",
    limit: int = 100,
    location: str = "Any",
    rank: str | None = None,
    interests: str = "",
    include_intelligence: bool = False,
    annual_budget: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    if (
        not get_settings().demo
        or os.getenv(
            "EDUGUIDE_ENABLE_CANDIDATE_PREVIEW"
        ) != "1"
    ):
        raise HTTPException(
            409, "Experimental forecast preview is disabled"
        )

    try:

        selected_interests = [
            item.strip()
            for item in interests.split(",")
            if item.strip()
        ]

        if len(selected_interests) > 5:
            raise ValueError("Maximum five interests")

        if any(
            len(item) > 100
            for item in selected_interests
        ):
            raise ValueError("Invalid interest")

        enricher = None

        if annual_budget is not None and not include_intelligence:

            raise ValueError(
                "Enable college intelligence to filter by historical fees"
            )

        if include_intelligence:

            from app.features.predictions.college_intelligence import (
                current_enricher
            )

            enricher = current_enricher(annual_budget)

        return dynamic_forecast_preview(
            db, exam, year, round_no,
            as_of_round, quota, category, limit,
            location=location,
            rank=rank,
            interests=selected_interests,
            intelligence_enricher=enricher
        )

    except ValueError as exc:

        raise HTTPException(
            422, str(exc)
        ) from exc


# Read-only inspection of existing and newly staged PDFs.

from fastapi import Response

@router.get("/pdf-imports/{source_id}/identity-validation")
def inspect_pdf_identity(
    source_id: str,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    from .automatic_identity import validate

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().real_staging:
        raise HTTPException(503, "Identity workspace unavailable")

    result = db.execute(
        select(AdmissionSource, DataImport, AuditLog)
        .join(
            DataImport,
            DataImport.id == AdmissionSource.import_id
        )
        .join(
            AuditLog,
            AuditLog.resource == AdmissionSource.id
        )
        .where(
            AdmissionSource.id == source_id,
            AuditLog.action == ACTION
        )
        .limit(1)
    ).first()

    if result is None:
        raise HTTPException(404, "PDF import not found")

    source, batch, audit = result

    details = audit.details

    try:

        # Preserve the original ingestion report, but
        # calculate inspection using the current rules.
        stored = "identity_validation" in details
        report = validate(batch.rows, details)

    except (OSError, ValueError, KeyError, TypeError):

        raise HTTPException(
            503, "Identity evidence unavailable"
        )

    return {
        "id": source.id,
        "report_stored_at_ingestion": stored,
        "inspection_read_only": True,
        **report
    }


# V6.0.3: Version-bound release review.

from .release_governance import (
    router as release_governance_router
)

# This existing router already has /admin/data as
# its prefix. Register child routes without duplicating it.

release_governance_router.prefix = ""

for release_route in release_governance_router.routes:
    assert release_route.path.startswith("/admin/data/")
    release_route.path = release_route.path.removeprefix(
        "/admin/data"
    )

router.include_router(release_governance_router)
