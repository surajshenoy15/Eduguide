
"""Temporary fail-closed production admission release policy.

A reviewed database status alone does not establish that the
current evidence inventory has been approved for paid use.

Do not enable production release until a reviewed,
checksum-bound source authorization workflow is integrated.
"""

from fastapi import HTTPException

PRODUCTION_RELEASE_READY = False

RELEASE_BLOCK_REASON = (
    "Production admission guidance is not released. "
    "Approved source coverage and release authorization "
    "are required before publication or payment."
)


def production_release_blocked(settings):
    return not settings.demo and not PRODUCTION_RELEASE_READY


def require_production_release(settings):
    if production_release_blocked(settings):
        raise HTTPException(
            status_code=409,
            detail=RELEASE_BLOCK_REASON
        )


def unavailable_result():

    return {
        "version": "historical-verified-v3-release-hold",
        "is_demo": False,
        "source_years": [],
        "recommendations": [],
        "coverage_status": "PRODUCTION_RELEASE_BLOCKED",
        "notice": RELEASE_BLOCK_REASON,
        "methodology": (
            "Unapproved candidate records and experimental "
            "forecasts are excluded from paid recommendations."
        ),
        "admission_probability": None
    }
