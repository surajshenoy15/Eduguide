
"""Resolve admission evidence without student-selected history."""

from collections import Counter
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import select, func

from app.core.admission_scope import allowed_categories
from app.core.models import CandidateAdmissionSource

from .dynamic_forecast import (
    normalize,
    load_versions,
    resolve_versions
)

from .branch_normalization import (
    VERSION as BRANCH_CATALOGUE_VERSION,
    branch_label,
    canonical_branch
)

from .branch_families import (
    group_catalogue,
    is_family
)

INPUT_VERSION = "simple-admission-v3"


def selected_branch(prediction):

    metadata = getattr(prediction, "result", None) or {}

    if metadata.get("admission_input_version") != INPUT_VERSION:
        return None

    branch = metadata.get("selected_branch")

    if not isinstance(branch, str) or not branch.strip():
        raise ValueError("Missing persisted branch selection")

    return normalize(branch)


def selected_branches(prediction):
    """One or two branches, the student's first choice first."""
    first = selected_branch(prediction)

    if first is None:
        return []

    chosen = (getattr(prediction, "result", None) or {}).get("selected_branches") or [first]

    return list(dict.fromkeys(normalize(branch) for branch in chosen))


def latest_candidate_year(db, exam, quota):
    from .data_cache import memo
    return memo(("latest_year", exam, quota), lambda: _latest_candidate_year(db, exam, quota))


def _latest_candidate_year(db, exam, quota):

    current_year = datetime.now(timezone.utc).year

    year = db.scalar(
        select(func.max(CandidateAdmissionSource.year))
        .where(
            CandidateAdmissionSource.exam == exam,
            CandidateAdmissionSource.quota == quota,
            CandidateAdmissionSource.year <= current_year
        )
    )

    if year is None:
        return None

    # The existing category taxonomy has been independently
    # prepared through the 2026 admission cycle.
    if year > 2026:
        raise ValueError(
            "New admission-year category taxonomy requires verification"
        )

    return int(year)


def category_scopes(db, exam):

    if exam not in {"KCET", "COMEDK"}:
        raise ValueError("Unsupported examination")

    quotas = (
        ["GENERAL", "HK"]
        if exam == "KCET" else ["GENERAL"]
    )

    scopes = {}

    for quota in quotas:

        year = latest_candidate_year(db, exam, quota)

        if year is None:
            continue

        for category in allowed_categories(exam, year, quota):

            if category in scopes:
                raise ValueError("Ambiguous category quota")

            scopes[category] = (year, quota)

    return scopes



def historical_category_codes(db, exam):

    if exam != "KCET":
        return []

    old = set()

    for quota in ("GENERAL", "HK"):
        old.update(
            allowed_categories("KCET", 2025, quota)
        )

    current = set(category_scopes(db, exam))

    return sorted(old - current)


def category_notice(db, exam, category):

    if normalize(category) in historical_category_codes(
        db, exam
    ):
        return (
            "Historical cutoff comparison is available "
            "for this exact category. Current-cycle forecasts "
            "are unavailable until the applicable category "
            "is officially established. No S1-S4 substitution."
        )

    return None


def exact_branch_catalogue(db, exam, category, round_no):

    category = normalize(category)

    if round_no not in (1, 2, 3):
        raise ValueError("Select Round 1, 2 or 3")

    historical_only = bool(
        category_notice(db, exam, category)
    )

    scopes = category_scopes(db, exam)

    if historical_only:

        matching_quotas = [
            quota
            for quota in ("GENERAL", "HK")
            if category in allowed_categories(
                exam, 2025, quota
            )
        ]

        if len(matching_quotas) != 1:
            raise ValueError("Unresolved historical quota")

        historical_quota = matching_quotas[0]

        latest = latest_candidate_year(
            db, exam, historical_quota
        )

        if latest is None:
            return {}

        scopes[category] = (
            latest, historical_quota
        )

    if category not in scopes:
        raise ValueError(
            "Unsupported category for this examination"
        )

    latest_year, quota = scopes[category]

    target_year = latest_year + 1

    versions, excluded = load_versions(
        db,
        exam,
        target_year,
        0,
        quota,
        category
    )

    resolved, conflicts = resolve_versions(versions)

    # Select only the requested round.
    # Never substitute a different round.

    eligible_years = sorted(
        {
            year
            for (year, rnd) in resolved
            if rnd == round_no
            and year <= latest_year
            and resolved[(year, rnd)]["records"]
            and category in allowed_categories(
                exam, year, quota
            )
        },
        reverse=True
    )

    if not eligible_years:
        return {}

    reference_year = eligible_years[0]

    # Do not fall back behind a conflicting
    # newer version of the requested round.

    if any(
        item["round"] == round_no
        and item["year"] >= reference_year
        for item in conflicts
    ):
        return {}

    evidence = resolved[(reference_year, round_no)]

    counts = Counter(
        canonical_branch(key[2])
        for key in evidence["records"]
    )

    return {
        branch: {
            "branch": branch,
            "reference_year": reference_year,
            "latest_candidate_year": latest_year,
            "forecast_target_year": target_year,
            "round_no": round_no,
            "quota": quota,
            "programme_count": count,
            "historical_only": historical_only
        }
        for branch, count in sorted(counts.items())
    }


# EG_GROUPED_CATALOGUE_V619
def branch_catalogue(db, exam, category, round_no):

    exact = exact_branch_catalogue(
        db, exam, category, round_no
    )

    return group_catalogue(exact)


def resolve_student(db, body):

    second = getattr(body, "second_branch", None)

    branches = list(dict.fromkeys(
        normalize(value) for value in (body.branch, second) if value
    ))

    # Read the evidence once; both catalogues come from it.
    exact = exact_branch_catalogue(
        db,
        body.exam,
        body.category,
        body.round_no
    )

    grouped = group_catalogue(exact)

    scopes = []

    for branch in branches:

        options = grouped if is_family(branch) else exact

        if branch not in options:
            raise ValueError(
                f"No published closing ranks for {branch_label(branch)} "
                "in this category and round. Remove it or try another round."
            )

        scopes.append(options[branch])

    branch, scope = branches[0], scopes[0]

    if any(
        other[field] != scope[field]
        for other in scopes
        for field in ("reference_year", "quota", "forecast_target_year")
    ):
        raise ValueError(
            "These two branches can't share one report. Choose one of them."
        )

    return SimpleNamespace(
        exam=body.exam,
        rank=body.rank,
        category=normalize(body.category),
        evidence_year=scope["reference_year"],
        round_no=body.round_no,
        quota=scope["quota"],
        location=getattr(body, "location", "Any") or "Any",
        budget="Any",
        interests=[],
        result={
            "admission_input_version": INPUT_VERSION,
            "selected_branch": branch,
            "selected_branches": branches,
            "branch_catalogue_version":
                BRANCH_CATALOGUE_VERSION,
            "forecast_target_year":
                scope["forecast_target_year"],
            "latest_candidate_year":
                scope["latest_candidate_year"],
            "admission_scope_policy": (
                "HISTORICAL_CATEGORY_ONLY"
                if scope["historical_only"]
                else "STUDENT_SELECTED_EXACT_ROUND"
            )
        }
    )
