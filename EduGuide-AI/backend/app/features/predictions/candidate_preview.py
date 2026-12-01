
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
