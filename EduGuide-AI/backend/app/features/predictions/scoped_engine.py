from app.features.predictions.college_location import filter_programmes

"""Exact historical comparison. Not a probabilistic admission forecast."""

from collections import Counter
from decimal import Decimal
import re

from sqlalchemy import select

from app.core.models import AdmissionSource, AdmissionCutoff, Cutoff
from app.core.config import get_settings
from app.core.ranks import validate_student_rank, rank_text
from app.core.admission_scope import validate_scope
from app.core.programme_identity import internal_programme_identity
from app.core.production_release import production_release_blocked
from app.features.career.branch_discovery import assess_branch


def has_explicit_scope(prediction):
    return any(
        getattr(prediction, field, None) is not None
        for field in ("evidence_year", "round_no", "quota")
    )


def scope_of(prediction):
    scope = {
        "exam": prediction.exam,
        "category": prediction.category,
        "evidence_year": prediction.evidence_year,
        "round_no": prediction.round_no,
        "quota": prediction.quota
    }

    validate_scope(
        scope["exam"], scope["category"],
        scope["evidence_year"], scope["round_no"], scope["quota"]
    )

    return scope


def source_rows(db, scope):

    if production_release_blocked(get_settings()):
        return "PRODUCTION_RELEASE_BLOCKED", []

    exam = scope["exam"]
    year = scope["evidence_year"]
    round_no = scope["round_no"]
    quota = scope["quota"]
    category = scope["category"]

    # Accept the two known representations of the SAME round.
    # Do not infer extended rounds or switch to the latest round.
    labels = [str(round_no), f"Round {round_no}"]

    sources = db.scalars(
        select(AdmissionSource).where(
            AdmissionSource.exam == exam,
            AdmissionSource.year == year,
            AdmissionSource.round.in_(labels),
            AdmissionSource.quota == quota,
            AdmissionSource.status == "published",
            AdmissionSource.is_current.is_(True)
        )
    ).all()

    if len(sources) > 1:
        return "AMBIGUOUS_SOURCE", []

    if sources:

        source = sources[0]

        records = db.scalars(
            select(AdmissionCutoff).where(
                AdmissionCutoff.source_id == source.id,
                AdmissionCutoff.category == category
            )
        ).all()

        rows = [{
            "college": cut.college,
            "college_code": cut.college_code,
            "branch": cut.branch,
            "branch_code": cut.branch_code,
            "category": cut.category,
            "closing_rank": rank_text(cut.closing_rank),
            "year": source.year,
            "round": str(round_no),
            "quota": source.quota,
            "source_id": source.id,
            "source_url": source.official_url,
            "source_sha256": source.document_sha256,
            "source_csv_sha256": source.upload_sha256,
            "source_type": "PUBLISHED DATA - DEMO ENVIRONMENT ONLY",
            "is_demo": True
        } for cut in records]

        return (
            "DEMO_COVERAGE_AVAILABLE" if rows else "CATEGORY_NO_RECORDS",
            rows
        )

    # Synthetic bootstrap records are for local demonstrations only.
    # Exact same year, round, category and GENERAL quota.
    if get_settings().demo and quota == "GENERAL":

        demo = db.scalars(
            select(Cutoff).where(
                Cutoff.exam == exam,
                Cutoff.year == year,
                Cutoff.round.in_(labels),
                Cutoff.category == category,
                Cutoff.is_demo.is_(True)
            )
        ).all()

        if demo:
            return "SYNTHETIC_DEMO_COVERAGE", [{
                "college": cut.college,
                "college_code": cut.college_code,
                "branch": cut.branch,
                "branch_code": cut.branch_code,
                "category": cut.category,
                "closing_rank": rank_text(cut.closing_rank),
                "year": cut.year,
                "round": str(round_no),
                "quota": "GENERAL",
                "source_id": None,
                "source_url": None,
                "source_sha256": None,
                "source_csv_sha256": None,
                "source_type": "SYNTHETIC DEMONSTRATION ONLY",
                "is_demo": True
            } for cut in demo]

    return "SOURCE_UNAVAILABLE", []


def programme_rows(scope, rows):

    prepared = []
    counts = Counter()

    for row in rows:

        identity = internal_programme_identity(
            scope["exam"],
            scope["evidence_year"],
            row["college_code"],
            row["college"],
            row["branch"],
            row.get("branch_code")
        )

        item = {
            **row,
            "internal_programme_id": identity["internal_programme_id"],
            "official_course_code": None,
            "official_identity_approved": False,
            "cross_year_equivalence_approved": False
        }

        counts[item["internal_programme_id"]] += 1
        prepared.append(item)

    return [
        row for row in prepared
        if counts[row["internal_programme_id"]] == 1
    ]


def scoped_coverage(db, prediction):

    scope = scope_of(prediction)

    status, rows = source_rows(db, scope)

    valid = programme_rows(scope, rows)

    if rows and not valid:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    before_location = len(valid)

    try:

        valid, location_info = filter_programmes(
            valid,
            getattr(prediction, "location", "Any")
        )

    except ValueError:

        valid = []
        location_info = {
            "location_status": "INVALID_LOCATION"
        }
        status = "INVALID_LOCATION"

    if before_location and not valid and (
        status != "INVALID_LOCATION"
    ):

        status = "LOCATION_NO_MATCH"

    return {
        "location_filter": location_info,
        "selection": scope,
        "coverage_status": status,
        "matching_programmes": len(valid),
        "can_continue": bool(valid),
        "is_demo": get_settings().demo,
        "production_approved": False
    }


def scoped_result(db, prediction):

    scope = scope_of(prediction)
    status, rows = source_rows(db, scope)

    return rank_scoped_rows(prediction, scope, status, rows)


def rank_scoped_rows(prediction, scope, status, rows):

    rank = validate_student_rank(
        prediction.rank, prediction.exam
    )

    matches = programme_rows(scope, rows)

    if rows and not matches:
        status = "AMBIGUOUS_PROGRAMME_IDENTITY"

    identity_excluded = len(rows) - len(matches)
    before_location = len(matches)

    try:

        matches, location_info = filter_programmes(
            matches,
            getattr(prediction, "location", "Any")
        )

    except ValueError:

        matches = []
        location_info = {
            "location_status": "INVALID_LOCATION"
        }
        status = "INVALID_LOCATION"

    if before_location and not matches and (
        status != "INVALID_LOCATION"
    ):

        status = "LOCATION_NO_MATCH"

    priorities = {
        "historically_within": 0,
        "near_historical_cutoff": 1,
        "historically_above": 2
    }

    for item in matches:

        cutoff = Decimal(item["closing_rank"])

        item["fit"] = (
            "historically_within" if rank <= cutoff
            else "near_historical_cutoff"
            if rank <= cutoff * Decimal("1.15")
            else "historically_above"
        )

        pathway = assess_branch(
            item.get("branch"),
            prediction.interests or []
        )

        item.update({
            **pathway,
            "rank_margin": rank_text(cutoff - rank),
            "admission_probability": None,
            "history": [{
                "year": item["year"],
                "round": item["round"],
                "closing_rank": item["closing_rank"],
                "source_url": item["source_url"],
                "source_id": item["source_id"]
            }]
        })

    matches.sort(key=lambda row: (
        priorities[row["fit"]],
        -row["interest_score"],
        abs(Decimal(row["closing_rank"]) - rank),
        row["internal_programme_id"]
    ))

    return {
        "version": "historical-scoped-v1",
        "is_demo": get_settings().demo,
        "production_approved": False,
        "selection": scope,
        "coverage_status": status,
        "source_years": [scope["evidence_year"]] if matches else [],
        "matching_programmes": len(matches),
        "ambiguous_rows_excluded": identity_excluded,
        "location_filter": location_info,
        "recommendations": matches[:40],
        "admission_probability": None,
        "notice": (
            "Development demonstration only. Historical cutoff "
            "comparison is not a guarantee of admission."
            if matches else
            "No usable records for this exact selection. "
            "No alternate year, category or quota has been substituted."
        ),
        "methodology": (
            "Exact exam, historical year, round, quota and category. "
            "The near-cutoff 15 percent band is descriptive, "
            "not a calibrated probability. "
            "Location is filtered by explicit cutoff source labels; "
            "campus addresses and fees are not independently verified."
        )
    }
