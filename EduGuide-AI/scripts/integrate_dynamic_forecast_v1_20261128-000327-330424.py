import sys
import json
import hashlib
import shutil
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

engine_path = (
    "backend/app/features/predictions/dynamic_forecast.py"
)

route_path = (
    "backend/app/features/admissions/pdf_routes.py"
)

assert not (ROOT / engine_path).exists()

original = (ROOT / route_path).read_bytes()

engine = r'''
"""Dynamic experimental cutoff forecasts.

Reads historical candidates and verified uploaded PDF versions.
No LLM, external API, payment or production publication.
"""

import unicodedata
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from statistics import median

from sqlalchemy import select

from app.core.models import (
    CandidateAdmissionSource,
    CandidateAdmissionRecord,
    AdmissionSource,
    DataImport,
    AuditLog
)

from app.core.admission_scope import allowed_categories
from app.core.ranks import validate_student_rank, rank_text

from app.features.career.branch_discovery import classify_branch

VERSION = "dynamic-cutoff-forecast-v1"


def normalize(value):

    return " ".join(
        unicodedata.normalize(
            "NFC", str(value or "")
        ).upper().split()
    )


def identity(row):

    # Deliberately conservative matching.
    # No fuzzy cross-year programme equivalence.

    return (
        normalize(row["college_code"]),
        normalize(row["college"]),
        normalize(row["branch"]),
        normalize(
            row.get("source_branch_code")
            or row.get("branch_code")
        )
    )


def valid_request(
    exam, year, round_no, as_of_round, quota, category
):

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Invalid examination")

    if not 2023 <= year <= date.today().year + 2:
        raise ValueError("Unsupported target year")

    maximum = 4 if exam == "COMEDK" else 3

    if not 1 <= round_no <= maximum:
        raise ValueError("Invalid target round")

    if not 0 <= as_of_round < round_no:
        raise ValueError(
            "Only completed earlier rounds can be used"
        )

    categories = set(
        allowed_categories(exam, min(year, 2026), quota)
    )

    if year > 2026:
        categories.update(
            allowed_categories(exam, 2025, quota)
        )

    if category not in categories:
        raise ValueError("Unsupported category or quota")


def eligible_period(year, rnd, target, as_of):

    return year < target or (
        year == target and rnd <= as_of
    )


def eligible_stage(stage, year, target):

    stage = str(stage or "").upper()

    if "MOCK" in stage:
        return False

    # Earlier provisional rounds may be examined as
    # current-year research signals, not historical truth.

    if "PROVISIONAL" in stage and year < target:
        return False

    return True


def insert_rank(records, key, rank):

    if not all(key[:3]):
        raise ValueError("Incomplete programme identity")

    if key in records:
        raise ValueError("Duplicate programme identity")

    records[key] = rank


def load_versions(
    db, exam, target, as_of, quota, category
):

    versions = defaultdict(list)
    excluded = []

    historical = db.scalars(
        select(CandidateAdmissionSource).where(
            CandidateAdmissionSource.exam == exam,
            CandidateAdmissionSource.quota == quota,
            CandidateAdmissionSource.year <= target
        )
    ).all()

    selected = {}

    for src in historical:

        if not eligible_period(
            src.year, src.round_no, target, as_of
        ):
            continue

        if not eligible_stage(
            src.document_stage, src.year, target
        ):
            excluded.append({
                "source": src.slot,
                "reason": "DOCUMENT_STAGE_EXCLUDED"
            })
            continue

        selected[src.slot] = {
            "source": src.slot,
            "digest": src.csv_sha256,
            "digest_type": "CSV_SHA256",
            "kind": "HISTORICAL_CANDIDATE",
            "year": src.year,
            "round": src.round_no,
            "document_stage": src.document_stage,
            "records": {},
            "valid": True
        }

    if selected:

        rows = db.scalars(
            select(CandidateAdmissionRecord).where(
                CandidateAdmissionRecord.slot.in_(selected),
                CandidateAdmissionRecord.category == category
            )
        )

        for record in rows:

            entry = selected[record.slot]

            item = record.payload
            reference = item["reference"]
            info = item["identity"]

            if reference.get("scope") == "NON_ENGINEERING_REVIEW":
                continue

            # Limit V1 to mapped engineering pathways.

            if not classify_branch(info["branch"]):
                continue

            try:

                key = identity(info)

                rank = validate_student_rank(
                    record.closing_rank, exam
                )

                insert_rank(entry["records"], key, rank)

            except ValueError:

                entry["valid"] = False

    for entry in selected.values():

        if not entry["valid"]:

            excluded.append({
                "source": entry["source"],
                "reason": "INVALID_HISTORICAL_IDENTITIES"
            })

            continue

        versions[
            (entry["year"], entry["round"])
        ].append(entry)

    # Read newly uploaded, independently checked PDF data.
    # No copy into a second database is required.

    uploaded = db.execute(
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
            AdmissionSource.exam == exam,
            AdmissionSource.quota == quota,
            AdmissionSource.year <= target,
            AdmissionSource.status.in_([
                "pdf_candidate",
                "pdf_needs_review"
            ]),
            AuditLog.action == "stage_cutoff_pdf_v1"
        )
    ).all()

    for src, batch, audit in uploaded:

        try:
            rnd = int(src.round.removeprefix("Round "))
        except ValueError:
            continue

        if not eligible_period(
            src.year, rnd, target, as_of
        ):
            continue

        summary = audit.details

        stage = summary.get("document_stage", "")

        if not eligible_stage(
            stage, src.year, target
        ):

            excluded.append({
                "source": src.id,
                "reason": "DOCUMENT_STAGE_EXCLUDED"
            })

            continue

        independent = summary.get(
            "independent_cell_verification", {}
        )

        valid = (
            summary.get("technical_validation") == "PASS"
            and independent.get("status") == "PASS"
            and independent.get("mismatch_count") == 0
            and independent.get("matched_numeric_cells")
                == len(batch.rows)
            and summary.get("records") == len(batch.rows)
            and summary.get("pdf_sha256") == src.upload_sha256
            and src.document_sha256 == src.upload_sha256
            and summary.get("exam") == src.exam
            and summary.get("year") == src.year
            and summary.get("round_no") == rnd
            and summary.get("quota") == src.quota
            and summary.get("production_approved") is False
        )

        # Uncertain scope is not suitable even for
        # automatically matched forecasts.

        allowed_issues = {
            "DOCUMENT_FINALITY_REVIEW",
            "PROVISIONAL_ALLOTMENT"
        }

        valid = valid and set(
            summary.get("issues", [])
        ).issubset(allowed_issues)

        if not valid:

            excluded.append({
                "source": src.id,
                "reason": "PDF_VALIDATION_OR_SCOPE_UNRESOLVED"
            })

            continue

        records = {}

        try:

            for row in batch.rows:

                if (
                    row["exam"] != exam
                    or int(row["year"]) != src.year
                    or int(row["round"]) != rnd
                    or row["quota"] != quota
                    or row["source_sha256"] != src.upload_sha256
                ):
                    raise ValueError("Uploaded row scope mismatch")

                if row["category"] != category:
                    continue

                if not classify_branch(row["branch"]):
                    continue

                insert_rank(
                    records,
                    identity(row),
                    validate_student_rank(
                        row["closing_rank"], exam
                    )
                )

        except (ValueError, KeyError, TypeError):

            excluded.append({
                "source": src.id,
                "reason": "UPLOADED_RECORD_INTEGRITY_FAILURE"
            })

            continue

        versions[(src.year, rnd)].append({
            "source": src.id,
            "digest": src.upload_sha256,
            "digest_type": "PDF_SHA256",
            "kind": "VERIFIED_PDF_CANDIDATE",
            "year": src.year,
            "round": rnd,
            "document_stage": stage,
            "records": records,
            "valid": True
        })

    return versions, excluded


def resolve_versions(versions):

    resolved = {}
    conflicts = []

    for period, entries in sorted(versions.items()):

        first = entries[0]["records"]

        # Equivalent versions may coexist.
        # Conflicting versions must not be silently chosen.

        if any(
            item["records"] != first
            for item in entries[1:]
        ):

            conflicts.append({
                "year": period[0],
                "round": period[1],
                "sources": [
                    item["source"] for item in entries
                ],
                "reason": "CONFLICTING_SOURCE_VERSIONS"
            })

            continue

        resolved[period] = {
            "records": first,
            "sources": [
                {
                    k: v
                    for k, v in item.items()
                    if k not in {"records", "valid"}
                }
                for item in entries
            ]
        }

    return resolved, conflicts


def estimate_programme(
    key, resolved, year, round_no, as_of_round
):

    history = []

    for (yr, rnd), item in sorted(resolved.items()):

        if yr >= year or rnd != round_no:
            continue

        if key in item["records"]:

            history.append((
                yr,
                item["records"][key]
            ))

    current = []

    for (yr, rnd), item in sorted(resolved.items()):

        if yr != year or rnd > as_of_round:
            continue

        if key in item["records"]:

            current.append((
                rnd,
                item["records"][key]
            ))

    estimate = None
    baseline = None
    pairs = []

    method = "INSUFFICIENT_COMPARABLE_HISTORY"

    if len(history) >= 2:

        baseline = median([
            rank for _, rank in history
        ])

        estimate = baseline

        method = "HISTORICAL_SAME_ROUND_MEDIAN"

    if current:

        latest_round, current_rank = current[-1]

        for historical_year, final_rank in history:

            earlier = resolved.get(
                (historical_year, latest_round)
            )

            if earlier and key in earlier["records"]:

                prior = earlier["records"][key]

                pairs.append({
                    "year": historical_year,
                    "earlier_rank": rank_text(prior),
                    "target_rank": rank_text(final_rank),
                    "ratio": final_rank / prior
                })

        if len(pairs) >= 2:

            movement = median([
                pair["ratio"] for pair in pairs
            ])

            estimate = current_rank * movement

            method = "CURRENT_ROUND_ADJUSTED_MEDIAN"

        elif not history:

            method = "CURRENT_ROUND_ONLY_NO_FORECAST"

    if estimate is not None:

        estimate = max(
            Decimal(1),
            min(Decimal(5000000), estimate)
        )

        estimate = estimate.quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )

    return {
        "college_code": key[0],
        "college": key[1],
        "branch": key[2],
        "source_branch_code": key[3] or None,
        "historical_observations": [
            {
                "year": yr,
                "round": round_no,
                "closing_rank": rank_text(rank),
                "sources": resolved[(yr, round_no)]["sources"]
            }
            for yr, rank in history
        ],
        "current_year_observations": [
            {
                "year": year,
                "round": rnd,
                "closing_rank": rank_text(rank),
                "sources": resolved[(year, rnd)]["sources"]
            }
            for rnd, rank in current
        ],
        "historical_baseline": (
            rank_text(baseline)
            if baseline is not None else None
        ),
        "experimental_estimate": (
            rank_text(estimate)
            if estimate is not None else None
        ),
        "historical_year_count": len(history),
        "paired_round_year_count": len(pairs),
        "method": method,
        "admission_probability": None,
        "cross_year_identity_approved": False
    }


def preview(
    db, exam, year, round_no,
    as_of_round, quota, category, limit=100
):

    exam = exam.upper().strip()
    quota = quota.upper().strip()
    category = category.upper().strip()

    valid_request(
        exam, year, round_no,
        as_of_round, quota, category
    )

    if not 1 <= limit <= 200:
        raise ValueError("Invalid result limit")

    versions, excluded = load_versions(
        db, exam, year, as_of_round,
        quota, category
    )

    resolved, conflicts = resolve_versions(versions)

    keys = set()

    for (yr, rnd), item in resolved.items():

        if (
            (yr < year and rnd == round_no)
            or (yr == year and rnd <= as_of_round)
        ):
            keys.update(item["records"])

    items = [
        estimate_programme(
            key, resolved, year, round_no, as_of_round
        )
        for key in sorted(keys)
    ]

    items.sort(key=lambda item: (
        item["experimental_estimate"] is None,
        -item["historical_year_count"],
        item["college"],
        item["branch"],
        item["source_branch_code"] or ""
    ))

    return {
        "version": VERSION,
        "exam": exam,
        "target_year": year,
        "target_round": round_no,
        "as_of_round": as_of_round,
        "quota": quota,
        "category": category,
        "source_periods": len(resolved),
        "programmes_examined": len(items),
        "programmes_with_estimates": sum(
            x["experimental_estimate"] is not None
            for x in items
        ),
        "current_round_adjusted": sum(
            x["method"] == "CURRENT_ROUND_ADJUSTED_MEDIAN"
            for x in items
        ),
        "conflicting_versions": conflicts,
        "excluded_sources": excluded,
        "results": items[:limit],
        "refresh_strategy": "READ_LATEST_DATABASE_VERSIONS",
        "preview_only": True,
        "production_approved": False,
        "admission_probability_available": False,
        "payment_allowed": False,
        "notice": (
            "Experimental estimates only. Cross-year identities, "
            "source authorization and forecast accuracy require "
            "validation before production use."
        )
    }
'''

route = original.decode("utf-8-sig") + r'''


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

        return dynamic_forecast_preview(
            db, exam, year, round_no,
            as_of_round, quota, category, limit
        )

    except ValueError as exc:

        raise HTTPException(
            422, str(exc)
        ) from exc
'''

changes = {
    engine_path: engine,
    route_path: route
}

for name, source in changes.items():
    compile(source, name, "exec")

backup = OUT / "backups" / route_path

backup.parent.mkdir(parents=True, exist_ok=True)

shutil.copy2(ROOT / route_path, backup)

assert (ROOT / route_path).read_bytes() == original

written = []

try:

    for name, source in changes.items():

        written.append(name)

        (ROOT / name).write_text(
            source, encoding="utf-8"
        )

except Exception:

    for name in written:

        path = ROOT / name

        if name == route_path:
            path.write_bytes(original)
        else:
            path.unlink(missing_ok=True)

    raise

manifest = {
    name: {
        "before": (
            hashlib.sha256(original).hexdigest()
            if name == route_path else None
        ),
        "after": hashlib.sha256(
            (ROOT / name).read_bytes()
        ).hexdigest()
    }
    for name in changes
}

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

print("DYNAMIC_FORECAST_INTEGRATION: PASS")
print("EXISTING_ADMIN_API_REUSED: YES")
print("NEW_DASHBOARD_CREATED: NO")
print("DATABASE_MIGRATION_REQUIRED: NO")
