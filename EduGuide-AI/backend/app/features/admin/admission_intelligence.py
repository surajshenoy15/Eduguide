
"""Read-only historical admission evidence workspace."""

import gzip
import json
import hashlib

from pathlib import Path
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.security import admin_user
from app.core.config import get_settings

router = APIRouter(
    prefix="/admission-intelligence",
    tags=["Admin admission intelligence"],
    dependencies=[Depends(admin_user)]
)

BASE = Path(__file__).resolve().parent

@lru_cache(maxsize=1)
def load_bundle():

    raw = (
        BASE / "admission_evidence_v601.json.gz"
    ).read_bytes()

    expected = (
        BASE / "admission_evidence_v601.sha256"
    ).read_text(encoding="utf-8").strip()

    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Evidence checksum mismatch")

    data = json.loads(gzip.decompress(raw))

    if (
        data["version"] != "admin-intelligence-v601"
        or data["production_approved"] is not False
        or data["publication_enabled"] is not False
    ):
        raise ValueError("Invalid evidence release state")

    return data

def evidence(response):

    response.headers["Cache-Control"] = "no-store"

    if not get_settings().real_staging:
        raise HTTPException(
            503, "Evidence workspace release review required"
        )

    try:
        return load_bundle()

    except (OSError, ValueError, KeyError):
        raise HTTPException(
            503, "Admission evidence unavailable"
        )

@router.get("/summary")
def summary(response: Response):

    data = evidence(response)

    return {
        "version": data["version"],
        "generated_at": data["generated_at"],
        "records": data["records"],
        "programme_identities": data["programme_identities"],
        "source_datasets": data["source_datasets"],
        "pdf_datasets_matched": data["pdf_datasets_matched"],
        "official_equivalences_authorized":
            data["official_equivalences_authorized"],
        "production_approved": False,
        "publication_enabled": False,
        "release_blockers": data["release_blockers"],
        "queues": {
            key: len(value)
            for key, value in data["queues"].items()
        },
        "forecast": {
            "adaptive_model_scopes":
                data["summaries"]["models"]["trained_scopes"],
            "calibration_policies":
                data["summaries"]["calibration"]["policies"]
        }
    }

@router.get("/review")
def review(
    response: Response,
    queue: str = Query(default="sources", max_length=80),
    query: str = Query(default="", max_length=120),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=20, ge=1, le=100)
):

    data = evidence(response)

    if queue not in data["queues"]:
        raise HTTPException(422, "Unknown review queue")

    needle = query.casefold().strip()

    rows = [
        row for row in data["queues"][queue]
        if not needle
        or needle in json.dumps(
            row, ensure_ascii=False
        ).casefold()
    ]

    return {
        "queue": queue,
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "items": rows[offset:offset+limit],
        "production_approved": False,
        "publication_enabled": False
    }
