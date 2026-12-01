
import os
import re
import json
import gzip
import hashlib

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import (
    BaseModel, Field, StrictStr, StrictInt, StrictBool
)

from app.core.security import admin_user

router = APIRouter(
    prefix="/admin/admissions/2026",
    tags=["Admin 2026 historical preview"]
)

VERSION = "admission-2026-preview-v1"

BUNDLE_SHA256 = "9c951adb53727b13213e26132812c1cdd32aa92304057671295335c5e1b69a38"

FLAG = "EDUGUIDE_ENABLE_2026_HISTORICAL_PREVIEW"

GENERAL = set(['1G', '1K', '1R', '2AG', '2AK', '2AR', '2BG', '2BK', '2BR', '3AG', '3AK', '3AR', '3BG', '3BK', '3BR', 'GM', 'GMK', 'GMP', 'GMR', 'NRI', 'OPN', 'OTH', 'S1G', 'S1K', 'S1R', 'S2G', 'S2K', 'S2R', 'S3G', 'S3K', 'S3R', 'S4G', 'S4K', 'S4R', 'STG', 'STK', 'STR'])
HK = set(['1H', '1KH', '1RH', '2AH', '2AKH', '2ARH', '2BH', '2BKH', '2BRH', '3AH', '3AKH', '3ARH', '3BH', '3BKH', '3BRH', 'GMH', 'GMKH', 'GMPH', 'GMRH', 'S1H', 'S1KH', 'S1RH', 'S2H', 'S2KH', 'S2RH', 'S3H', 'S3KH', 'S3RH', 'S4H', 'S4KH', 'S4RH', 'STH', 'STKH', 'STRH'])

class PreviewRequest(BaseModel):

    exam: Literal["KCET", "COMEDK"]

    rank: StrictStr = Field(
        min_length=1, max_length=32
    )

    quota: Literal["GENERAL", "HK"] = "GENERAL"

    category: StrictStr = Field(
        min_length=1, max_length=12
    )

    round_no: StrictInt = Field(ge=1, le=4)

    branch_search: StrictStr | None = Field(
        default=None, max_length=100
    )

    limit: StrictInt = Field(default=40, ge=1, le=100)

    acknowledge_unconfirmed_source: StrictBool = False

def require_enabled():

    if os.getenv(FLAG) != "1":

        raise HTTPException(
            404, "2026 historical preview is disabled"
        )

def validate_rank(value, exam):

    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,6})?", value):

        raise HTTPException(
            422, "Rank must be a positive decimal string"
        )

    rank = Decimal(value)

    if not Decimal(1) <= rank <= Decimal(5000000):

        raise HTTPException(422, "Rank outside supported range")

    if exam == "COMEDK" and rank % 1:

        raise HTTPException(422, "COMEDK rank must be an integer")

    return rank

@lru_cache(maxsize=1)
def load_data():

    path = Path(__file__).with_name(
        "admission_2026_preview_data.json.gz"
    )

    raw = path.read_bytes()

    if hashlib.sha256(raw).hexdigest() != BUNDLE_SHA256:

        raise RuntimeError("2026 bundle checksum mismatch")

    data = json.loads(gzip.decompress(raw))

    if (
        data["version"] != "admission-2026-preview-data-v1"
        or data["observed_year"] != 2026
        or len(data["records"]) != 48125
        or len(data["sources"]) != 8
        or data["production_approved"] is not False
    ):

        raise RuntimeError("Invalid 2026 data bundle")

    index = {}

    for row in data["records"]:

        if row["production_approved"] is not False:

            raise RuntimeError("Invalid approval status")

        key = (
            row["source_slot"],
            row["category"]
        )

        cutoff = Decimal(row["closing_rank"])

        index.setdefault(key, []).append(
            (cutoff, row)
        )

    return data["sources"], data["missing_sources"], index

def base_response():

    return {
        "observed_year": 2026,
        "engine_version": VERSION,
        "mode": "HISTORICAL_PREVIEW_ONLY",
        "forecast": False,
        "production_approved": False,
        "admission_probability": None,
        "eligibility_confirmed": False,
        "seat_availability_confirmed": False,
        "disclaimer": (
            "Historical candidate cutoff comparison only. "
            "Admission, eligibility and seat availability "
            "are not guaranteed."
        )
    }

@router.get("/coverage")
def coverage(admin=Depends(admin_user)):

    require_enabled()

    sources, missing, _ = load_data()

    return {
        **base_response(),
        "datasets": list(sources.values()),
        "missing_sources": missing,
        "total_records": sum(
            item["records"] for item in sources.values()
        )
    }

@router.post("/historical-preview")
def historical_preview(
    request: PreviewRequest,
    admin=Depends(admin_user)
):

    require_enabled()

    rank = validate_rank(request.rank, request.exam)

    category = request.category.strip().upper()

    if request.exam == "COMEDK":

        if request.quota != "GENERAL":

            raise HTTPException(
                422, "COMEDK uses GM or KKR categories, not KCET HK quota"
            )

        allowed = {"GM", "KKR"}

        slot = f"COMEDK-2026-R{request.round_no}"

    else:

        if request.round_no > 3:

            raise HTTPException(422, "Invalid KCET round")

        allowed = (
            HK if request.quota == "HK" else GENERAL
        )

        slot = (
            f"KCET-2026-R{request.round_no}"
            f"-{request.quota}"
        )

    if category not in allowed:

        raise HTTPException(
            422, "Category is invalid for the requested examination and quota"
        )

    sources, missing, index = load_data()

    response = {
        **base_response(),
        "exam": request.exam,
        "quota": request.quota,
        "category": category,
        "round": request.round_no,
        "student_rank": format(rank, "f"),
        "source_slot": slot,
        "category_fallback": False,
        "round_fallback": False,
        "quota_fallback": False
    }

    if slot not in sources:

        return {
            **response,
            "coverage_status": "SOURCE_UNAVAILABLE",
            "total_matches": 0,
            "results": []
        }

    source = sources[slot]

    if (
        source["document_stage"] != "POST_ROUND_ALLOTMENT"
        and not request.acknowledge_unconfirmed_source
    ):

        raise HTTPException(
            409,
            detail={
                "code": "SOURCE_FINALITY_UNCONFIRMED",
                "document_stage": source["document_stage"],
                "source_slot": slot
            }
        )

    response.update({
        "document_stage": source["document_stage"],
        "source_url": source["source_url"],
        "source_sha256": source["source_sha256"],
        "source_finality_acknowledged": (
            request.acknowledge_unconfirmed_source
        )
    })

    group = index.get((slot, category), [])

    if not group:

        return {
            **response,
            "coverage_status": "CATEGORY_NO_RECORDS",
            "total_matches": 0,
            "results": []
        }

    search = (request.branch_search or "").strip().casefold()

    matches = []

    for cutoff, row in group:

        if search and search not in row["branch"].casefold():
            continue

        within = rank <= cutoff

        item = {
            **row,
            "student_rank": format(rank, "f"),
            "rank_difference": format(cutoff - rank, "f"),
            "historical_fit": (
                "WITHIN_OBSERVED_CUTOFF"
                if within else "ABOVE_OBSERVED_CUTOFF"
            ),
            "source_url": source["source_url"],
            "source_sha256": source["source_sha256"],
            "admission_probability": None,
            "eligibility_confirmed": False,
            "seat_availability_confirmed": False
        }

        matches.append((
            not within,
            abs(cutoff - rank),
            row["programme_id"],
            item
        ))

    matches.sort(key=lambda item: item[:3])

    return {
        **response,
        "coverage_status": (
            "AVAILABLE" if matches
            else "NO_BRANCH_MATCHES"
        ),
        "total_matches": len(matches),
        "within_observed_cutoff": sum(
            not item[0] for item in matches
        ),
        "results": [
            item[3] for item in matches[:request.limit]
        ]
    }
