
import os
import json
import gzip
import hashlib

from pathlib import Path
from functools import lru_cache
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictInt, StrictStr

from app.features.predictions import kcet_historical_preview as kcet

from app.core.security import admin_user as admin_user

router = APIRouter(tags=["Admin historical preview"])

VERSION = "unified-historical-preview-v1"
BUNDLE_SHA256 = "9b6973e4dc0f92025faedfbf410285f62cd202f16daac9bfc8939af2e6f8f116"


class HistoricalRequest(BaseModel):

    exam: Literal["KCET", "COMEDK"]

    # String input preserves exact decimal values.
    rank: StrictStr = Field(min_length=1, max_length=32)

    category: StrictStr = Field(min_length=1, max_length=12)

    round_no: StrictInt = Field(ge=1, le=3)

    branch_search: Optional[str] = Field(
        default=None, max_length=100
    )

    limit: StrictInt = Field(default=40, ge=1, le=100)


@lru_cache(maxsize=1)
def load_indexes():

    path = Path(__file__).with_name(
        "historical_preview_data_v1.json.gz"
    )

    raw = path.read_bytes()

    if hashlib.sha256(raw).hexdigest() != BUNDLE_SHA256:
        raise RuntimeError("Historical bundle checksum mismatch")

    payload = json.loads(gzip.decompress(raw))

    if payload["version"] != "historical-preview-data-v1":
        raise RuntimeError("Unsupported historical bundle")

    if payload["observed_year"] != 2025:
        raise RuntimeError("Invalid historical year")

    if len(payload["KCET"]) != 44374:
        raise RuntimeError("Unexpected KCET record count")

    if len(payload["COMEDK"]) != 1784:
        raise RuntimeError("Unexpected COMEDK record count")

    kcet_index = kcet.build_index(payload["KCET"])

    comedk_index = {}
    seen = set()

    for row in payload["COMEDK"]:

        if (
            row["exam"] != "COMEDK"
            or row["observed_year"] != 2025
            or row["category"] not in {"GM", "KKR"}
            or row["round"] not in (1, 2, 3)
            or row["production_approved"] is not False
        ):
            raise RuntimeError("Invalid COMEDK preview record")

        rank = kcet.parse_rank(row["closing_rank"])

        if rank != rank.to_integral_value():
            raise RuntimeError("Non-integer COMEDK rank")

        key = (
            row["programme_id"],
            row["category"],
            row["round"]
        )

        if key in seen:
            raise RuntimeError("Duplicate COMEDK record")

        seen.add(key)

        group = (row["category"], row["round"])

        comedk_index.setdefault(group, []).append(
            (rank, row)
        )

    return kcet_index, comedk_index


def recommend_comedk(index, request):

    rank = kcet.parse_rank(request.rank)

    if rank != rank.to_integral_value():
        raise ValueError("COMEDK rank must be an integer")

    category = request.category.strip().upper()

    if category not in {"GM", "KKR"}:
        raise ValueError("Unsupported COMEDK category")

    search = (
        request.branch_search or ""
    ).strip().casefold()

    matches = []

    for cutoff, row in index.get(
        (category, request.round_no), []
    ):

        if search and search not in row["branch"].casefold():
            continue

        within = rank <= cutoff

        item = dict(row)

        item.update({
            "student_rank": format(rank, "f"),
            "historical_fit": (
                "WITHIN_OBSERVED_CUTOFF"
                if within
                else "ABOVE_OBSERVED_CUTOFF"
            ),
            "rank_difference": format(cutoff - rank, "f"),
            "admission_probability": None,
            "eligibility_confirmed": False,
            "seat_availability_confirmed": False,
            "production_approved": False
        })

        matches.append((
            not within,
            abs(rank - cutoff),
            row["programme_id"],
            item
        ))

    matches.sort(key=lambda item: item[:3])

    return {
        "observed_year": 2025,
        "category": category,
        "round": request.round_no,
        "total_matches": len(matches),
        "within_observed_cutoff": sum(
            not item[0] for item in matches
        ),
        "results": [
            item[3] for item in matches[:request.limit]
        ]
    }


@router.post("/admin/admissions/historical-preview")
def historical_preview(
    request: HistoricalRequest,
    admin=Depends(admin_user)
):

    if os.getenv(
        "EDUGUIDE_ENABLE_HISTORICAL_PREVIEW"
    ) != "1":

        raise HTTPException(
            status_code=404,
            detail="Historical preview is disabled"
        )

    try:

        kcet_index, comedk_index = load_indexes()

        if request.exam == "KCET":

            response = kcet.recommend(
                kcet_index,
                rank=request.rank,
                category=request.category,
                round_no=request.round_no,
                branch_search=request.branch_search,
                limit=request.limit
            )

        else:

            response = recommend_comedk(
                comedk_index, request
            )

    except ValueError as exc:

        raise HTTPException(
            status_code=422,
            detail=str(exc)
        ) from exc

    response.update({
        "exam": request.exam,
        "engine_version": VERSION,
        "mode": "HISTORICAL_PREVIEW_ONLY",
        "source_status": "CANDIDATE_ONLY",
        "forecast": False,
        "production_approved": False,
        "admission_probability": None,
        "disclaimer": (
            "Historical cutoff comparison only. "
            "Admission, eligibility and seat availability "
            "are not guaranteed."
        )
    })

    return response
