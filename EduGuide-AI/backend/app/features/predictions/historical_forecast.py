"""Offline historical cutoff forecasting. No external AI or DB dependency."""

from statistics import median
from math import isfinite

ENGINE_VERSION = "historical-forecast-v3-preview"

def forecast(history, target_year):
    """
    history: iterable of (year, closing_rank).
    Only one observation per year for a specific programme,
    exam, category and counselling round is allowed.
    """
    observations = {}

    for year, rank in history:
        year = int(year)
        rank = float(rank)

        if year >= target_year:
            raise ValueError("Future or test-year leakage")

        if not isfinite(rank) or rank <= 0:
            raise ValueError("Invalid closing rank")

        if year in observations:
            raise ValueError("Duplicate year observation")

        observations[year] = rank

    if not observations:
        return None

    ordered = sorted(observations.items())
    values = [rank for _, rank in ordered]

    weights = [
        0.65 ** (target_year - year - 1)
        for year, _ in ordered
    ]

    weighted = sum(
        rank * weight
        for rank, weight in zip(values, weights)
    ) / sum(weights)

    middle = median(values)

    return {
        "version": ENGINE_VERSION,
        "target_year": target_year,
        "observation_count": len(values),
        "source_years": sorted(observations),
        "last_same_round": values[-1],
        "historical_median": middle,
        "recency_weighted": weighted,
        "observed_min": min(values),
        "observed_max": max(values),
        "historical_variation": (
            (max(values) - min(values)) / middle
        ),
        "evidence_level": (
            "limited"
            if len(values) == 1
            else "multi_year"
        ),
        "is_calibrated_probability": False,
    }


def classify_historical_fit(student_rank, closing_rank):
    student_rank = float(student_rank)
    closing_rank = float(closing_rank)

    if (
        not isfinite(student_rank)
        or not isfinite(closing_rank)
        or student_rank <= 0
        or closing_rank <= 0
    ):
        raise ValueError("Invalid rank")

    ratio = student_rank / closing_rank

    if ratio <= 1:
        return "historically_within"

    if ratio <= 1.15:
        return "near_historical_cutoff"

    return "historically_above"