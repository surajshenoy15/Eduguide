import sys
import json
import hashlib
import shutil
from pathlib import Path

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])

changes = {}
originals = {}

def read(name):
    if name in changes:
        return changes[name]
    originals.setdefault(name, (ROOT / name).read_bytes())
    return originals[name].decode("utf-8-sig").replace("\r\n", "\n")

def replace(name, old, new):
    source = read(name)
    assert source.count(old) == 1, (name, old)
    changes[name] = source.replace(old, new)

def create(name, source):
    assert not (ROOT / name).exists(), name
    changes[name] = source

def append(name, source):
    changes[name] = read(name) + source

# ========================================
# 1. Separate candidate database models
# ========================================

append(
    "backend/app/core/models.py",
    '''

class CandidateAdmissionSource(Base):
    __tablename__ = "candidate_admission_sources"

    slot: Mapped[str] = mapped_column(String(80), primary_key=True)
    exam: Mapped[str] = mapped_column(String(10))
    year: Mapped[int] = mapped_column(Integer)
    round_no: Mapped[int] = mapped_column(Integer)
    quota: Mapped[str] = mapped_column(String(30))
    csv_sha256: Mapped[str] = mapped_column(String(64))
    document_stage: Mapped[str] = mapped_column(String(80))
    manifest_data: Mapped[dict] = mapped_column(JSON)


class CandidateAdmissionRecord(Base):
    __tablename__ = "candidate_admission_records"

    slot: Mapped[str] = mapped_column(
        String(80),
        ForeignKey("candidate_admission_sources.slot"),
        primary_key=True
    )
    programme_id: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )
    category: Mapped[str] = mapped_column(
        String(30), primary_key=True
    )
    closing_rank: Mapped[Decimal] = mapped_column(Numeric(14, 6))
    csv_record_number: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)

    __table_args__ = (
        UniqueConstraint(
            "slot", "csv_record_number",
            name="uq_candidate_csv_record"
        ),
    )
'''
)

create(
    "backend/alembic/versions/0009_candidate_admission.py",
    '''
"""Store unapproved candidate data separately from published admission data."""

from alembic import op
import sqlalchemy as sa

revision = "0009_candidate_admission"
down_revision = "0008_student_admission_scope"
branch_labels = None
depends_on = None


def upgrade():

    op.create_table(
        "candidate_admission_sources",
        sa.Column("slot", sa.String(80), primary_key=True),
        sa.Column("exam", sa.String(10), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("quota", sa.String(30), nullable=False),
        sa.Column("csv_sha256", sa.String(64), nullable=False),
        sa.Column("document_stage", sa.String(80), nullable=False),
        sa.Column("manifest_data", sa.JSON(), nullable=False)
    )

    op.create_table(
        "candidate_admission_records",
        sa.Column(
            "slot", sa.String(80),
            sa.ForeignKey("candidate_admission_sources.slot"),
            primary_key=True
        ),
        sa.Column("programme_id", sa.String(64), primary_key=True),
        sa.Column("category", sa.String(30), primary_key=True),
        sa.Column("closing_rank", sa.Numeric(14,6), nullable=False),
        sa.Column("csv_record_number", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint(
            "slot", "csv_record_number",
            name="uq_candidate_csv_record"
        )
    )


def downgrade():
    raise RuntimeError(
        "Restore an approved backup instead of deleting candidate evidence."
    )
'''
)

# ========================================
# 2. Reuse existing recommendation scoring
# ========================================

engine = "backend/app/features/predictions/scoped_engine.py"

replace(
    engine,
    """def scoped_result(db, prediction):

    scope = scope_of(prediction)

    rank = validate_student_rank(
        prediction.rank, prediction.exam
    )

    status, rows = source_rows(db, scope)

    matches = programme_rows(scope, rows)""",
    """def scoped_result(db, prediction):

    scope = scope_of(prediction)
    status, rows = source_rows(db, scope)

    return rank_scoped_rows(prediction, scope, status, rows)


def rank_scoped_rows(prediction, scope, status, rows):

    rank = validate_student_rank(
        prediction.rank, prediction.exam
    )

    matches = programme_rows(scope, rows)"""
)

# ========================================
# 3. Admin-only candidate preview
# ========================================

create(
    "backend/app/features/predictions/candidate_preview.py",
    r'''
"""Candidate preview: never an approved or purchasable report."""

import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import (
    User, CandidateAdmissionSource, CandidateAdmissionRecord
)
from app.core.security import admin_user
from app.core.ranks import rank_text

from .routes import DraftInput
from .scoped_engine import scope_of, rank_scoped_rows

router = APIRouter(
    prefix="/admin/admissions",
    tags=["Candidate admission review"]
)


class CandidatePreviewInput(DraftInput):
    acknowledge_candidate: bool = Field(
        default=False, strict=True
    )


@router.post("/candidate-preview")
def preview(
    body: CandidatePreviewInput,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    if (
        not get_settings().demo
        or os.getenv("EDUGUIDE_ENABLE_CANDIDATE_PREVIEW") != "1"
    ):
        raise HTTPException(404, "Candidate preview disabled")

    if body.evidence_year is None:
        raise HTTPException(422, "Explicit admission scope required")

    if not body.acknowledge_candidate:
        raise HTTPException(
            409, "Acknowledge that this is unapproved candidate data"
        )

    scope = scope_of(body)

    sources = db.scalars(
        select(CandidateAdmissionSource).where(
            CandidateAdmissionSource.exam == scope["exam"],
            CandidateAdmissionSource.year == scope["evidence_year"],
            CandidateAdmissionSource.round_no == scope["round_no"],
            CandidateAdmissionSource.quota == scope["quota"]
        )
    ).all()

    rows = []
    source_info = None
    excluded = 0
    status = "SOURCE_UNAVAILABLE"

    if len(sources) > 1:

        status = "AMBIGUOUS_SOURCE"

    elif sources:

        source = sources[0]
        meta = source.manifest_data

        urls = meta.get("official_url_candidates", [])
        hashes = meta.get("pdf_sha256_candidates", [])

        source_info = {
            "slot": source.slot,
            "document_stage": source.document_stage,
            "csv_sha256": source.csv_sha256,
            "official_url_candidates": urls,
            "pdf_sha256_candidates": hashes,
            "source_approved": False,
            "publication_authorized": False
        }

        records = db.scalars(
            select(CandidateAdmissionRecord).where(
                CandidateAdmissionRecord.slot == source.slot,
                CandidateAdmissionRecord.category == scope["category"]
            )
        ).all()

        for record in records:

            item = record.payload
            identity = item["identity"]
            reference = item["reference"]

            if reference.get("scope") == "NON_ENGINEERING_REVIEW":
                excluded += 1
                continue

            rows.append({
                "college": identity["college"],
                "college_code": identity["college_code"],
                "branch": identity["branch"],
                "branch_code": identity["source_branch_code"],
                "category": record.category,
                "closing_rank": rank_text(record.closing_rank),
                "year": source.year,
                "round": str(source.round_no),
                "quota": source.quota,
                "source_id": source.slot,
                "source_url": urls[0] if len(urls) == 1 else None,
                "source_sha256": hashes[0] if len(hashes) == 1 else None,
                "source_csv_sha256": source.csv_sha256,
                "source_page": reference.get("source_page"),
                "table_index": reference.get("table_index"),
                "csv_record_number": record.csv_record_number,
                "document_stage": source.document_stage,
                "scope_review_status": reference.get("scope"),
                "source_type": "UNAPPROVED HISTORICAL CANDIDATE",
                "is_demo": True
            })

        status = (
            "CANDIDATE_PREVIEW_AVAILABLE" if rows
            else "CATEGORY_NO_USABLE_RECORDS"
        )

    result = rank_scoped_rows(body, scope, status, rows)

    result.update({
        "version": "candidate-historical-preview-v1",
        "preview_only": True,
        "production_approved": False,
        "publication_authorized": False,
        "can_continue": False,
        "payment_allowed": False,
        "source": source_info,
        "excluded_non_engineering_review_rows": excluded,
        "notice": (
            "Admin evaluation only. Historical candidate data is not "
            "approved for paid guidance. Source finality, identity, "
            "engineering scope and eligibility may require review. "
            "No admission guarantee or probability is provided."
        )
    })

    return result
'''
)

append(
    "backend/app/main.py",
    '''

# EDUGUIDE_CANDIDATE_ADMISSION_PREVIEW_V1
from app.features.predictions.candidate_preview import (
    router as candidate_preview_router
)

app.include_router(candidate_preview_router, prefix="/api/v1")
'''
)

# ========================================
# 4. Safe source installation
# ========================================

for name, source in changes.items():
    compile(source, name, "exec")

for name, raw in originals.items():
    path = ROOT / name
    assert path.read_bytes() == raw

    backup = OUT / "backups" / name
    backup.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, backup)

written = []

try:
    for name, source in changes.items():
        written.append(name)
        (ROOT / name).write_text(source, encoding="utf-8")

except Exception:
    for name in written:
        path = ROOT / name
        if name in originals:
            path.write_bytes(originals[name])
        else:
            path.unlink(missing_ok=True)
    raise

manifest = {}

for name in changes:
    manifest[name] = {
        "before": hashlib.sha256(originals[name]).hexdigest()
            if name in originals else None,
        "after": hashlib.sha256(
            (ROOT / name).read_bytes()
        ).hexdigest()
    }

    print("PATCHED:", name)

(OUT / "source-change-manifest.json").write_text(
    json.dumps(manifest, indent=2),
    encoding="utf-8"
)

print("SOURCE_INTEGRATION: PASS")
print("MIGRATION_CREATED: 0009_candidate_admission")
print("PRODUCTION_RELEASE_ENABLED: NO")
