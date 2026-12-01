
"""Version-bound admission release preparation.

Review actions are not publication authorizations.
"""

import json
import hashlib

from typing import Literal

from fastapi import (
    APIRouter, Depends, HTTPException, Response
)

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import admin_user, super_admin

from app.core.models import (
    AdmissionSource, DataImport, AuditLog, User
)

from .automatic_identity import validate

VERSION = "release-governance-v603"

STAGE_ACTION = "stage_cutoff_pdf_v1"

REVIEW_ACTION = "admission_release_review_v603"
SOURCE_CHECK_ACTION = "official_pdf_verification_v604"

router = APIRouter(
    prefix="/admin/data",
    tags=["Admission release governance"],
    dependencies=[Depends(admin_user)]
)


def digest(value):

    raw = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":")
    ).encode("utf-8")

    return hashlib.sha256(raw).hexdigest()


def require_staging():

    if not get_settings().real_staging:

        raise HTTPException(
            503, "Release governance unavailable"
        )


def source_record(db, source_id, lock=False):

    statement = select(
        AdmissionSource
    ).where(
        AdmissionSource.id == source_id
    )

    if lock:
        statement = statement.with_for_update()

    source = db.scalar(statement)

    if source is None:
        raise HTTPException(404, "PDF source not found")

    batch = db.get(
        DataImport, source.import_id
    )

    audits = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.resource == source_id,
            AuditLog.action == STAGE_ACTION
        )
        .limit(2)
    ).all()

    if batch is None or len(audits) != 1:

        raise HTTPException(
            409, "Unique PDF ingestion evidence required"
        )

    if source.is_current or source.status not in (
        "pdf_candidate", "pdf_needs_review"
    ):

        raise HTTPException(
            409, "Only unpublished staged PDFs supported"
        )

    return source, batch, audits[0]


def snapshot(source, batch, audit):

    details = audit.details

    if not isinstance(batch.rows, list):

        raise HTTPException(
            409, "Invalid extracted records"
        )

    try:

        identity = validate(
            batch.rows,
            details
        )

        rows_hash = digest(batch.rows)

        ingestion_hash = digest(details)

        evidence_version = digest({
            "governance_version": VERSION,
            "source_id": source.id,
            "document_sha256": source.upload_sha256,
            "rows_sha256": rows_hash,
            "ingestion_sha256": ingestion_hash,
            "registry_sha256": identity["registry_sha256"],
            "identity_report_sha256": digest(identity),
            "validation_revision": identity["validation_revision"]
        })

    except (OSError, ValueError, TypeError, KeyError):

        raise HTTPException(
            503, "Validation evidence unavailable"
        )

    blockers = []

    expected = (
        source.exam,
        source.year,
        source.round,
        source.quota,
        source.upload_sha256
    )

    observed = (
        details.get("exam"),
        details.get("year"),
        "Round " + str(details.get("round_no")),
        details.get("quota"),
        details.get("pdf_sha256")
    )

    if (
        expected != observed
        or source.document_sha256 != source.upload_sha256
    ):
        blockers.append("SOURCE_SCOPE_OR_HASH_MISMATCH")

    independent = details.get(
        "independent_cell_verification", {}
    )

    if (
        details.get("technical_validation") != "PASS"
        or independent.get("status") != "PASS"
        or independent.get("mismatch_count") != 0
        or independent.get("matched_numeric_cells") != len(batch.rows)
        or details.get("records") != len(batch.rows)
    ):
        blockers.append("INDEPENDENT_VALIDATION_REQUIRED")

    if identity["validation_errors"]:
        blockers.append("NUMERIC_OR_SCOPE_EXCEPTIONS")

    if identity["identity_exception_programmes"]:
        blockers.append("PROGRAMME_IDENTITY_EXCEPTIONS")

    stage = details.get("document_stage", "")

    if stage != "POST_ROUND_ALLOTMENT":
        blockers.append("DOCUMENT_FINALITY_REVIEW_REQUIRED")

    unresolved_issues = sorted(
        set(details.get("issues") or [])
        | set(batch.errors or [])
    )

    unresolved_issues = [
        value for value in unresolved_issues
        if value not in (
            "IDENTITY_RELEASE_AUTHORIZATION_REQUIRED",
            "AUTOMATIC_IDENTITY_REVIEW_REQUIRED"
        )
    ]

    if unresolved_issues:
        blockers.append("INGESTION_EXCEPTIONS_REQUIRE_REVIEW")

    # Historical hash matching is not equivalent
    # to fresh verification of an official remote source.

    blockers.extend([
        "OFFICIAL_SOURCE_AUTHORIZATION_REQUIRED",
        "PRODUCTION_RELEASE_NOT_AUTHORIZED"
    ])

    return {
        "version": VERSION,
        "source_id": source.id,
        "filename": batch.filename,

        "scope": {
            "exam": source.exam,
            "year": source.year,
            "round": source.round,
            "quota": source.quota
        },

        "document_stage": stage,
        "document_sha256": source.upload_sha256,
        "rows_sha256": rows_hash,
        "ingestion_sha256": ingestion_hash,
        "registry_sha256": identity["registry_sha256"],

        "version_fingerprint": evidence_version,

        "records": len(batch.rows),
        "identity_status": identity["status"],
        "validation_revision": identity["validation_revision"],
        "identity_exception_programmes":
            identity["identity_exception_programmes"],

        "validation_errors":
            identity["validation_errors"],

        "identity_review_examples":
            identity["identity_review_examples"],

        "unresolved_ingestion_issues":
            unresolved_issues,

        "blockers": blockers,
        "source_authorized": False,
        "publication_enabled": False,
        "production_approved": False,
        "student_predictions_updated": False
    }


def review_history(db, source_id, fingerprint):

    events = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.resource == source_id,
            AuditLog.action == REVIEW_ACTION
        )
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc()
        )
        .limit(100)
    ).all()

    return [
        {
            "id": event.id,
            "decision": event.details["decision"],
            "notes": event.details["notes"],
            "created_at": event.created_at.isoformat(),
            "version_fingerprint":
                event.details["version_fingerprint"],

            "matches_current_version": (
                event.details["version_fingerprint"]
                == fingerprint
            ),

            "production_approved": False
        }
        for event in events
    ]


@router.get(
    "/pdf-imports/{source_id}/release-review"
)
def release_review(
    source_id: str,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(admin_user)
):

    require_staging()

    response.headers["Cache-Control"] = "no-store"

    source, batch, audit = source_record(
        db, source_id
    )

    result = snapshot(
        source, batch, audit
    )

    versions = db.scalars(
        select(AdmissionSource)
        .where(
            AdmissionSource.exam == source.exam,
            AdmissionSource.year == source.year,
            AdmissionSource.round == source.round,
            AdmissionSource.quota == source.quota
        )
        .order_by(
            AdmissionSource.created_at.desc()
        )
        .limit(100)
    ).all()

    result["source_versions"] = [
        {
            "id": row.id,
            "document_sha256": row.upload_sha256,
            "status": row.status,
            "is_current": row.is_current,
            "created_at": row.created_at.isoformat()
        }
        for row in versions
    ]

    result["review_history"] = review_history(
        db,
        source_id,
        result["version_fingerprint"]
    )

    result["can_record_review"] = (
        user.role == "super_admin"
    )

    result["official_verification"] = latest_source_check(
        db, source_id, result["version_fingerprint"]
    )

    return result


class ReviewDecision(BaseModel):

    version_fingerprint: str = Field(
        pattern=r"^[a-f0-9]{64}$"
    )

    decision: Literal[
        "HOLD",
        "REQUEST_RELEASE_REVIEW"
    ]

    notes: str = Field(
        min_length=20,
        max_length=2000
    )


@router.post(
    "/pdf-imports/{source_id}/release-review",
    status_code=201
)
def record_review(
    source_id: str,
    body: ReviewDecision,
    db: Session = Depends(get_db),
    user: User = Depends(super_admin)
):

    require_staging()

    source, batch, audit = source_record(
        db, source_id, lock=True
    )

    result = snapshot(
        source, batch, audit
    )

    if (
        body.version_fingerprint
        != result["version_fingerprint"]
    ):

        raise HTTPException(
            409,
            "Evidence version changed; refresh the review"
        )

    notes = body.notes.strip()

    if len(notes) < 20:

        raise HTTPException(
            422,
            "Provide meaningful review notes"
        )

    event = AuditLog(
        actor_id=user.id,
        action=REVIEW_ACTION,
        resource=source_id,
        details={
            "decision": body.decision,
            "notes": notes,
            "version_fingerprint":
                result["version_fingerprint"],
            "document_sha256":
                result["document_sha256"],
            "rows_sha256":
                result["rows_sha256"],
            "blockers": result["blockers"],
            "production_approved": False,
            "publication_enabled": False
        }
    )

    db.add(event)
    db.commit()
    db.refresh(event)

    # No AdmissionSource or AdmissionCutoff
    # records are changed by this operation.

    return {
        "review_id": event.id,
        "decision": body.decision,
        "version_fingerprint":
            result["version_fingerprint"],
        "production_approved": False,
        "publication_enabled": False,
        "student_predictions_updated": False
    }


def latest_source_check(db, source_id, fingerprint):

    events = db.scalars(
        select(AuditLog)
        .where(
            AuditLog.resource == source_id,
            AuditLog.action == SOURCE_CHECK_ACTION
        )
        .order_by(
            AuditLog.created_at.desc(),
            AuditLog.id.desc()
        )
        .limit(100)
    ).all()

    for event in events:
        if event.details.get("version_fingerprint") == fingerprint:
            return event.details

    return None


class OfficialSourceRequest(BaseModel):

    version_fingerprint: str = Field(
        pattern=r"^[a-f0-9]{64}$"
    )


@router.post("/pdf-imports/{source_id}/official-source-check")
def check_official_source(
    source_id: str,
    body: OfficialSourceRequest,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(super_admin)
):

    from .official_source_verification import verify

    require_staging()
    response.headers["Cache-Control"] = "no-store"

    actor_id = user.id

    source, batch, audit = source_record(db, source_id)

    before = snapshot(source, batch, audit)

    if body.version_fingerprint != before["version_fingerprint"]:
        raise HTTPException(409, "Evidence version changed")

    # No database lock is held during the network fetch.
    db.rollback()

    result = verify(
        before["scope"],
        before["document_sha256"]
    )

    source, batch, audit = source_record(
        db, source_id, lock=True
    )

    after = snapshot(source, batch, audit)

    if before["version_fingerprint"] != after["version_fingerprint"]:
        raise HTTPException(409, "Evidence changed during verification")

    result["version_fingerprint"] = after["version_fingerprint"]

    event = AuditLog(
        actor_id=actor_id,
        action=SOURCE_CHECK_ACTION,
        resource=source_id,
        details=result
    )

    db.add(event)
    db.commit()

    return result
