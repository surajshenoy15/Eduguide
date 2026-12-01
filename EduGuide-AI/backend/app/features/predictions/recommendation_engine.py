"""Experimental COMEDK recommendation engine.

No database, network, LLM or payment dependencies.
Consumes historical forecast catalogues only.
"""

import math
from collections import Counter

VERSION = "recommendation-engine-v1-preview"

DISCLAIMER = (
    "Experimental historical cutoff comparison. "
    "Not an admission probability, eligibility decision "
    "or guarantee of seat allotment."
)

ORDER = {
    "within_lower_estimate": 0,
    "within_estimated_range": 1,
    "above_estimated_range": 2,
    "limited_evidence": 3,
}


def positive(value):

    if isinstance(value, bool):
        raise ValueError("Invalid rank")

    number = float(value)

    if not math.isfinite(number) or number <= 0:
        raise ValueError("Invalid rank")

    return number


def classify(student_rank, interval):

    rank = positive(student_rank)

    if interval is None:
        return "limited_evidence"

    lower, upper = map(positive, interval)

    if lower > upper:
        raise ValueError("Invalid forecast range")

    if rank <= lower:
        return "within_lower_estimate"

    if rank <= upper:
        return "within_estimated_range"

    return "above_estimated_range"


def recommend(
    catalogue,
    *,
    rank,
    category,
    target_year,
    target_round,
    preferred_branches=None,
    limit=40,
):

    rank = positive(rank)

    if not rank.is_integer():
        raise ValueError("COMEDK rank must be an integer")

    if rank > 5000000:
        raise ValueError("Rank exceeds supported range")

    category = str(category).strip().upper()

    if category not in {"GM", "KKR"}:
        raise ValueError("Unsupported COMEDK category")

    if target_round not in (1, 2, 3):
        raise ValueError("Invalid counselling round")

    if not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Invalid recommendation limit")

    branches = {
        str(b).strip().upper()
        for b in (preferred_branches or [])
        if str(b).strip()
    }

    items = []
    seen = set()

    for row in catalogue:

        if (
            row["test_year"] != target_year
            or row["category"] != category
            or row["round"] != target_round
        ):
            continue

        college = row["college_code"]
        branch = row["branch_code"]

        if branches and branch not in branches:
            continue

        key = (college, branch, category, target_round)

        if key in seen:
            raise ValueError("Duplicate forecast programme")

        seen.add(key)

        years = sorted(row["source_years"])

        if (
            not years
            or len(years) != len(set(years))
            or len(years) != row["history_years"]
            or max(years) >= target_year
        ):
            raise ValueError("Invalid historical evidence")

        point = positive(
            row["predictions"]["last_same_round"]
        )

        interval = row["interval"]
        sample_size = int(row["interval_sample_size"])

        if sample_size < 0:
            raise ValueError("Invalid uncertainty evidence")

        if interval is not None:

            if sample_size < 50:
                raise ValueError("Insufficient range evidence")

            lower, upper = map(positive, interval)

            if lower > upper:
                raise ValueError("Invalid range")

            interval = [lower, upper]

        status = classify(rank, interval)

        distance = abs(math.log(rank / point))

        age = target_year - max(years)

        items.append({
            "exam": "COMEDK",
            "college_code": college,
            "branch_code": branch,
            "category": category,
            "round": target_round,
            "target_year": target_year,
            "student_rank": int(rank),
            "forecast_cutoff": point,
            "forecast_method": "last_same_round",
            "empirical_cutoff_range": interval,
            "range_sample_size": sample_size,
            "classification": status,
            "historical_observations": len(years),
            "source_years": years,
            "latest_source_year": max(years),
            "years_since_latest_source": age,
            "older_history_warning": age > 1,
            "single_year_warning": len(years) == 1,
            "distance": distance,
            "admission_probability": None,
            "eligibility_verified": False,
            "current_seat_availability_verified": False,
            "production_approved": False,
        })

    items.sort(
        key=lambda item: (
            ORDER[item["classification"]],
            item["years_since_latest_source"],
            item["distance"],
            -item["historical_observations"],
            item["college_code"],
            item["branch_code"],
        )
    )

    counts = Counter(
        item["classification"]
        for item in items
    )

    return {
        "version": VERSION,
        "exam": "COMEDK",
        "target_year": target_year,
        "target_round": target_round,
        "category": category,
        "total_candidates": len(items),
        "classification_counts": dict(counts),
        "recommendations": items[:limit],
        "disclaimer": DISCLAIMER,
        "probability_calibrated": False,
        "production_approved": False,
    }