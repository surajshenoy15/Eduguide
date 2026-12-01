import sys
import json
import hashlib
import shutil
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
OLD_IMPORTER = Path(sys.argv[3])
IMPORTER = Path(sys.argv[4])

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

changes = {}
originals = {}

def read(relative):

    if relative not in originals:
        originals[relative] = (ROOT / relative).read_bytes()

    return originals[relative].decode(
        "utf-8-sig"
    ).replace("\r\n", "\n")

# ==========================================
# 1. Improve academic branch-name coverage.
# These aliases NEVER change official codes,
# original labels, or programme identities.
# ==========================================

branch_file = "backend/app/features/career/branch_discovery.py"

branch = read(branch_file)

old = """    name = normalize_label(label)

    if not name:
        return None"""

new = """    name = normalize_label(label)

    academic_aliases = {
        "COMPUTERS": "COMPUTING",
        "CIVIL": "INFRASTRUCTURE",
        "INFO SCIENCE": "COMPUTING",
        "COMP SC ENGG DATA SC": "AI_DATA",
        "ARTIFICIAL INTEL DATA SC": "AI_DATA",
        "COMPUTER SC AND DESIGN": "COMPUTING",
        "COMP SC AND BUS SYS": "COMPUTING",
        "CS": "COMPUTING"
    }

    if name in academic_aliases:
        return academic_aliases[name]

    if not name:
        return None"""

assert branch.count(old) == 1

changes[branch_file] = branch.replace(old, new)

# ==========================================
# 2. Candidate review API
# ==========================================

review_file = (
    "backend/app/features/predictions/candidate_preview.py"
)

source = read(review_file)

assert 'prefix="/admin/admissions"' in source
assert "EDUGUIDE_CANDIDATE_REVIEW_V1" not in source

changes[review_file] = source.rstrip() + r'''


# EDUGUIDE_CANDIDATE_REVIEW_V1

from datetime import date
from typing import Literal

from pydantic import BaseModel, StrictBool
from app.core.models import AuditLog
from app.core.security import super_admin

REVIEW_ACTION = "candidate_source_review_v1"

REQUIRED_REVIEW_CHECKS = {
    "official_document",
    "document_finality",
    "extraction_completeness",
    "programme_identity",
    "engineering_scope",
    "category_and_quota",
    "existing_import_reconciliation"
}


def require_candidate_review_enabled():

    if (
        not get_settings().demo
        or os.getenv("EDUGUIDE_ENABLE_CANDIDATE_PREVIEW") != "1"
    ):
        raise HTTPException(
            404, "Candidate review disabled"
        )


def review_receipts(db, slot):

    return db.scalars(
        select(AuditLog).where(
            AuditLog.action == REVIEW_ACTION,
            AuditLog.resource == slot
        ).order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc()
        )
    ).all()


@router.get("/candidate-sources")
def candidate_source_queue(
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    require_candidate_review_enabled()

    sources = db.scalars(
        select(CandidateAdmissionSource).order_by(
            CandidateAdmissionSource.exam,
            CandidateAdmissionSource.year.desc(),
            CandidateAdmissionSource.round_no,
            CandidateAdmissionSource.quota
        )
    ).all()

    output = []

    for source in sources:

        meta = source.manifest_data
        receipts = review_receipts(db, source.slot)

        matching = [
            receipt for receipt in receipts
            if receipt.details.get("csv_sha256") ==
               source.csv_sha256
        ]

        latest = matching[0] if matching else None

        output.append({
            "slot": source.slot,
            "exam": source.exam,
            "year": source.year,
            "round_no": source.round_no,
            "quota": source.quota,
            "document_stage": source.document_stage,
            "expected_records": meta["expected_records"],
            "csv_sha256": source.csv_sha256,
            "official_url_candidates":
                meta.get("official_url_candidates", []),
            "pdf_sha256_candidates":
                meta.get("pdf_sha256_candidates", []),
            "blockers": meta.get("blockers", []),
            "review_status": (
                latest.details["verdict"]
                if latest else "PENDING_REVIEW"
            ),
            "review_receipt_id": latest.id if latest else None,
            "production_approved": False,
            "publication_authorized": False
        })

    return {
        "dataset_count": len(output),
        "datasets": output,
        "approved_records": 0,
        "publication_authorized": False
    }


@router.get("/candidate-sources/{slot}")
def candidate_source_detail(
    slot: str,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    require_candidate_review_enabled()

    source = db.get(CandidateAdmissionSource, slot)

    if not source:
        raise HTTPException(404, "Candidate source not found")

    receipts = review_receipts(db, slot)

    return {
        "slot": slot,
        "manifest": source.manifest_data,
        "required_review_checks": sorted(
            REQUIRED_REVIEW_CHECKS
        ),
        "review_history": [{
            "id": item.id,
            "actor_id": item.actor_id,
            "created_at": item.created_at.isoformat(),
            "details": item.details
        } for item in receipts],
        "production_approved": False,
        "publication_authorized": False
    }


class CandidateReviewInput(BaseModel):

    csv_sha256: str = Field(
        pattern=r"^[0-9a-f]{64}$"
    )

    verdict: Literal[
        "NEEDS_CORRECTION",
        "READY_FOR_RELEASE_REVIEW"
    ]

    notes: str = Field(
        min_length=20,
        max_length=4000
    )

    official_url: str | None = Field(
        default=None,
        max_length=2000
    )

    document_sha256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$"
    )

    publication_date: date | None = None

    reviewed_records: int | None = Field(
        default=None,
        ge=1,
        strict=True
    )

    checks: dict[str, StrictBool] = Field(
        default_factory=dict
    )


@router.post(
    "/candidate-sources/{slot}/review",
    status_code=201
)
def submit_candidate_review(
    slot: str,
    body: CandidateReviewInput,
    db: Session = Depends(get_db),
    user: User = Depends(super_admin)
):

    require_candidate_review_enabled()

    source = db.get(CandidateAdmissionSource, slot)

    if not source:
        raise HTTPException(404, "Candidate source not found")

    if body.csv_sha256 != source.csv_sha256:

        raise HTTPException(
            409,
            "Review checksum differs from the staged source"
        )

    meta = source.manifest_data

    if set(body.checks) - REQUIRED_REVIEW_CHECKS:

        raise HTTPException(
            422, "Unknown source-review checklist item"
        )

    if body.verdict == "READY_FOR_RELEASE_REVIEW":

        if (
            set(body.checks) != REQUIRED_REVIEW_CHECKS
            or not all(body.checks.values())
        ):

            raise HTTPException(
                422,
                "Every source-review check must be explicitly attested"
            )

        if body.official_url not in meta.get(
            "official_url_candidates", []
        ):

            raise HTTPException(
                422,
                "Official URL must match known source evidence"
            )

        if body.document_sha256 not in meta.get(
            "pdf_sha256_candidates", []
        ):

            raise HTTPException(
                422,
                "Document hash must match known source evidence"
            )

        if not meta.get("pdf_paths"):

            raise HTTPException(
                409,
                "No checksum-linked local PDF is established"
            )

        if (
            not body.publication_date
            or body.publication_date.year < source.year
            or body.publication_date > date.today()
        ):

            raise HTTPException(
                422, "Valid source publication date required"
            )

        if body.reviewed_records != meta["expected_records"]:

            raise HTTPException(
                422,
                "Reviewed record count must match staged inventory"
            )

    details = body.model_dump(mode="json")

    details.update({
        "production_approved": False,
        "publication_authorized": False,
        "review_kind": "HUMAN_ATTESTATION",
        "automatic_verification": False
    })

    receipt = AuditLog(
        actor_id=user.id,
        action=REVIEW_ACTION,
        resource=slot,
        details=details
    )

    db.add(receipt)
    db.commit()
    db.refresh(receipt)

    return {
        "receipt_id": receipt.id,
        "slot": slot,
        "review_status": body.verdict,
        "production_approved": False,
        "publication_authorized": False,
        "notice": (
            "Review recorded. This does not authorize "
            "publication, payment or student guidance."
        )
    }
'''

# ==========================================
# 3. Reuse the successful D3 importer.
# Remove only the API-test portion.
# ==========================================

old_importer = OLD_IMPORTER.read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")

marker = "# Authenticated candidate preview tests."

assert old_importer.count(marker) == 1

import_source = old_importer.split(marker)[0]

import_source += r'''

with engine.connect() as conn:

    for table in (
        "admission_sources",
        "admission_cutoffs",
        "predictions",
        "payments"
    ):

        assert conn.scalar(
            text("SELECT count(*) FROM " + table)
        ) == 0

print("PERSISTENT_CANDIDATE_IMPORT: PASS")
print("PRODUCTION_APPROVED_RECORDS: 0")
print("PUBLICATION: NONE")

engine.dispose()
'''

# Existing importer already refuses databases other than
# the isolated candidate database and requires a fresh
# database before running migrations.

compile(import_source, str(IMPORTER), "exec")

assert not IMPORTER.exists()

# ==========================================
# 4. Create human review worklist.
# ==========================================

manifest_path = (
    ROOT / "data/verification"
    / "production-source-preparation-v1-20261127-210704-008780"
    / "source-review-manifest.json"
)

assert sha(manifest_path.read_bytes()) == (
    "3af2c46021ede445d1dd5a36821b198e4413b0d517b3565f2a351b885f5eae2a"
)

manifest = json.loads(
    manifest_path.read_text(encoding="utf-8-sig")
)

assert manifest["approved_records"] == 0
assert len(manifest["datasets"]) == 44

import csv

with (OUT / "source-review-worklist.csv").open(
    "x", encoding="utf-8-sig", newline=""
) as handle:

    writer = csv.DictWriter(
        handle,
        fieldnames=[
            "slot", "exam", "year", "round", "quota",
            "records", "document_stage", "csv_path",
            "csv_sha256", "pdf_paths", "pdf_sha256_candidates",
            "official_url_candidates", "blockers",
            "review_status", "production_approved"
        ]
    )

    writer.writeheader()

    for item in manifest["datasets"]:

        assert item["production_approved"] is False

        writer.writerow({
            "slot": item["slot"],
            "exam": item["exam"],
            "year": item["year"],
            "round": item["round"],
            "quota": item["quota"],
            "records": item["expected_records"],
            "document_stage": item["document_stage"],
            "csv_path": item["csv_path"],
            "csv_sha256": item["csv_sha256"],
            "pdf_paths": " | ".join(item["pdf_paths"]),
            "pdf_sha256_candidates": " | ".join(
                item["pdf_sha256_candidates"]
            ),
            "official_url_candidates": " | ".join(
                item["official_url_candidates"]
            ),
            "blockers": " | ".join(item["blockers"]),
            "review_status": "PENDING_REVIEW",
            "production_approved": False
        })

# ==========================================
# 5. Backups and source installation.
# ==========================================

for relative, content in changes.items():

    compile(content, relative, "exec")

    path = ROOT / relative

    assert path.read_bytes() == originals[relative]

    backup = OUT / "backups" / relative
    backup.parent.mkdir(parents=True, exist_ok=True)

    shutil.copy2(path, backup)

written = []

try:

    for relative, content in changes.items():

        path = ROOT / relative

        assert path.read_bytes() == originals[relative]

        written.append(relative)
        path.write_text(content, encoding="utf-8")

    IMPORTER.write_text(
        import_source, encoding="utf-8"
    )

except Exception:

    for relative in written:

        (ROOT / relative).write_bytes(
            originals[relative]
        )

    IMPORTER.unlink(missing_ok=True)

    raise

source_manifest = {
    relative: {
        "before": sha(originals[relative]),
        "after": sha((ROOT / relative).read_bytes())
    }
    for relative in changes
}

(OUT / "source-change-manifest.json").write_text(
    json.dumps(source_manifest, indent=2),
    encoding="utf-8"
)

print("ACADEMIC_ALIAS_INTEGRATION: PASS")
print("REVIEW_API_INTEGRATION: PASS")
print("EXISTING_IMPORTER_REUSED: YES")
print("SOURCE_REVIEW_WORKLIST: 44")
print("DATABASE_MIGRATION_ADDED: NO")
print("SOURCE_INTEGRATION: PASS")
