
"""Real-data student intelligence with separate release controls."""

import json
import hashlib

from datetime import datetime, timezone
from decimal import Decimal

from app.core.config import get_settings

from .dynamic_forecast import preview, normalize

from .automatic_scope import (
    selected_branch,
    selected_branches,
    INPUT_VERSION
)

from .college_intelligence import (
    current_enricher,
    make_enricher
)

from .scoped_engine import (
    has_explicit_scope,
    scoped_coverage
)

VERSION = "unified-student-demo-v2"


def enabled():

    return (
        get_settings().real_staging
        or (
            get_settings().demo
            and get_settings().student_predictions_enabled
        )
    )


from .branch_normalization import (
    VERSION as BRANCH_CATALOGUE_VERSION,
    canonical_branch,
    branch_label,
    matches_branch as exact_matches_branch
)


# EG_GROUP_MATCHING_V619
from .branch_families import (
    family_for,
    is_family,
    VERSION as FAMILY_VERSION
)


def balanced_selection(rows, order, limit=60, reach=15):
    """The options closest to the student's rank, on both sides.

    Colleges the rank is expected to reach are kept nearest-first, so a
    near-miss Target (the choices that matter most) is never dropped in
    favour of a college that closes 80,000 ranks later. The nearest Reach
    options are kept for the top of a counselling priority list.
    """
    closeness = lambda row: order(row)[4]
    within = sorted((row for row in rows if order(row)[0] == 0), key=closeness)
    above = sorted((row for row in rows if order(row)[0] == 1), key=closeness)
    take_above = above[:min(reach, len(above))]
    take_within = within[:limit - len(take_above)]
    take_above = above[:limit - len(take_within)]
    return sorted(take_within + take_above, key=order)


def matches_branch(prediction, raw_branch, selected):

    if is_family(selected):

        return (
            family_for(canonical_branch(raw_branch))
            == selected
        )

    return exact_matches_branch(
        prediction, raw_branch, selected
    )


def calculate(db, prediction, *, include_career):

    if not enabled():

        raise ValueError("Unified student demo disabled")

    if not has_explicit_scope(prediction):

        raise ValueError("Explicit admission scope required")

    branch = selected_branch(prediction)

    branches = selected_branches(prediction)

    def preference(row):
        """0 for the first choice, 1 for the second, None for any other branch."""
        return next(
            (
                index for index, chosen in enumerate(branches)
                if matches_branch(prediction, row["branch"], chosen)
            ),
            None
        )

    if get_settings().real_staging and branch is None:
        raise ValueError(
            "Exact four-field admission selection required"
        )

    reference_year = int(prediction.evidence_year)

    metadata = getattr(prediction, "result", None) or {}

    target_year = int(
        metadata.get(
            "forecast_target_year",
            reference_year + 1
        )
    )

    if target_year <= reference_year:
        raise ValueError("Invalid forecast target year")

    target_round = int(prediction.round_no)

    enricher = (
        current_enricher()
        if (
            include_career
            and reference_year == datetime.now(timezone.utc).year
        )
        else make_enricher()
    )

    student_rank = Decimal(str(prediction.rank))

    # EG_COMPLETE_STUDENT_V611
    full_results = get_settings().real_staging

    def student_order(item):

        latest = max(
            item["historical_observations"],
            key=lambda row: (row["year"], row["round"])
        )

        observed = Decimal(latest["closing_rank"])

        estimate = item["experimental_estimate"]

        # This value is only an ordering reference.
        # Historical ranks are never returned as
        # experimental forecasts.

        comparison = (
            Decimal(estimate)
            if estimate is not None
            else observed
        )

        return (
            0 if student_rank <= comparison else 1,
            -item["interest_score"],
            estimate is None,
            -item["historical_year_count"],
            abs(comparison - student_rank),
            item["college"],
            item["branch"],
            item["source_branch_code"] or ""
        )

    def student_enricher(items, exam, year, interests):

        eligible = [
            row for row in items
            if (
                branch is None
                or preference(row) is not None
            )
            and any(
                observation["year"] == reference_year
                and observation["round"] == target_round
                for observation in row["historical_observations"]
            )
        ]

        enriched, metadata = enricher(
            eligible,
            exam,
            year,
            interests
        )

        for row in enriched:
            for key in (
                "fee_evidence",
                "fee_status",
                "budget_status"
            ):
                row.pop(key, None)

        metadata = {
            key: value
            for key, value in metadata.items()
            if "fee" not in key and "budget" not in key
        }

        metadata = {
            **metadata,
            "reference_year_programmes": len(eligible),
            "excluded_older_only_programmes":
                len(items) - len(eligible),
            "eligible_student_programmes": len(enriched),
            "student_selection_policy":
                "REFERENCE_YEAR_ROUND_EVIDENCE_REQUIRED"
        }

        # Select the best student-specific candidates
        # before the shared engine's result limit.

        if (
            (prediction.result or {}).get(
                "admission_scope_policy"
            ) == "HISTORICAL_CATEGORY_ONLY"
        ):

            for row in enriched:

                row["experimental_estimate"] = None
                row["historical_baseline"] = None
                row["forecast_fit"] = None
                row["forecast_rank_margin"] = None
                row["admission_probability"] = None
                row["method"] = "HISTORICAL_CATEGORY_ONLY"

        enriched.sort(key=student_order)

        if full_results or len(branches) < 2:
            return (
                enriched if full_results
                else balanced_selection(enriched, student_order)
            ), metadata

        # Two branches: each gets its own full selection, so the more
        # popular one can't crowd out the other.
        chosen = []

        for index in range(len(branches)):
            chosen += balanced_selection(
                [row for row in enriched if preference(row) == index],
                student_order
            )

        return sorted(chosen, key=student_order), metadata

    result = preview(
        db,
        prediction.exam,
        target_year,
        target_round,
        # Earlier rounds of the season being forecast count as soon as they are published.
        target_round - 1,
        prediction.quota,
        prediction.category,
        None if full_results else 60 * max(1, len(branches)),
        location=prediction.location,
        rank=str(prediction.rank),
        interests=prediction.interests or [],
        intelligence_enricher=student_enricher
    )

    # Restore student-specific ordering after
    # the shared forecast engine sorts its output.

    result["results"].sort(key=student_order)

    if full_results:
        if len(result["results"]) != result[
            "eligible_student_programmes"
        ]:
            raise RuntimeError(
                "Student recommendation truncation detected"
            )

    if branch is not None:

        assert all(
            preference(row) is not None
            for row in result["results"]
        )

    if len(branches) > 1:
        for row in result["results"]:
            row["preference"] = preference(row) + 1

    assert result["production_approved"] is False

    assert result["payment_allowed"] is False

    return result


def student_coverage(db, prediction):

    if selected_branch(prediction) is not None and not enabled():

        return {
            "coverage_status": "PRODUCTION_RELEASE_BLOCKED",
            "matching_programmes": 0,
            "can_continue": False,
            "production_approved": False,
            "payment_allowed": False
        }

    if not enabled() or not has_explicit_scope(prediction):

        return scoped_coverage(db,prediction)

    try:

        forecast = calculate(
            db,prediction,
            include_career=False
        )

    except ValueError as exc:

        return {
            "coverage_status":"INVALID_DEMO_SELECTION",
            "can_continue":False,
            "matching_programmes":0,
            "is_demo":not get_settings().real_staging,
        "runtime_mode":(
            "REAL_STAGING"
            if get_settings().real_staging
            else "LEGACY_PREVIEW"
        ),
            "production_approved":False,
            "payment_allowed":False,
            "notice":str(exc)
        }

    usable = [
        row
        for row in forecast["results"]
        if row["historical_observations"]
    ]

    return {
        "coverage_status":(
            "EXPERIMENTAL_CANDIDATE_AVAILABLE"
            if usable
            else "NO_MATCHING_CANDIDATE_EVIDENCE"
        ),
        "matching_programmes":len(usable),
        "by_branch":[
            {
                "branch":value,
                "label":branch_label(value),
                "count":sum(
                    matches_branch(prediction,row["branch"],value)
                    for row in usable
                )
            }
            for value in selected_branches(prediction)
        ],
        "can_continue":bool(usable),
        "is_demo":not get_settings().real_staging,
        "runtime_mode":(
            "REAL_STAGING"
            if get_settings().real_staging
            else "LEGACY_PREVIEW"
        ),
        "production_approved":False,
        "payment_allowed":False,
        "simulated_checkout_only":True,
        "target_year":forecast["target_year"],
        "target_round":forecast["target_round"],
        "location_filter":forecast["location_filter"]
    }


def build_student_report(db, prediction):

    forecast = calculate(
        db,prediction,
        include_career=True
    )

    rank = Decimal(str(prediction.rank))

    recommendations = []

    for item in forecast["results"]:

        history = sorted(
            item["historical_observations"],
            key=lambda x:(x["year"],x["round"]),
            reverse=True
        )

        if not history:

            continue

        recent = history[0]

        closing_rank = Decimal(
            recent["closing_rank"]
        )

        fit = (
            "historically_within"
            if rank <= closing_rank
            else "near_historical_cutoff"
            if rank <= closing_rank*Decimal("1.15")
            else "historically_above"
        )

        # Never substitute an estimated rank for
        # an observed historical closing rank.

        display_rank = (
            int(closing_rank)
            if closing_rank == int(closing_rank)
            else float(closing_rank)
        )

        identity = [
            prediction.exam,
            prediction.quota,
            item["college_code"],
            item["college"],
            item["branch"],
            item["source_branch_code"]
        ]

        programme_id = hashlib.sha256(
            json.dumps(
                identity,
                ensure_ascii=False,
                separators=(",",":")
            ).encode("utf-8")
        ).hexdigest()

        recommendations.append({
            **item,
            "internal_programme_id":programme_id,
            "category":prediction.category,
            "quota":prediction.quota,
            "branch_code":item["source_branch_code"],
            "closing_rank":display_rank,
            "closing_rank_exact":recent["closing_rank"],
            "year":recent["year"],
            "round":"Round "+str(recent["round"]),
            "fit":fit,
            "source_type":"EXPERIMENTAL_HISTORICAL_CANDIDATE",
            "source_url":None,
            "source_id":recent["sources"][0]["source"],
            "historical_source_references":recent["sources"],
            "history":[
                {
                    "year":row["year"],
                    "round":"Round "+str(row["round"]),
                    "closing_rank":row["closing_rank"],
                    "source_url":None,
                    "sources":row["sources"]
                }
                for row in history
            ],
            "forecast_target_year":forecast["target_year"],
            "forecast_target_round":forecast["target_round"],
            "admission_probability":None
        })

    identifiers = [
        row["internal_programme_id"]
        for row in recommendations
    ]

    assert len(identifiers) == len(set(identifiers))

    report = {
        "version":VERSION,
        **(
            {
                "admission_input_version": INPUT_VERSION,
                "selected_branch": selected_branch(prediction),
                "selected_branches": selected_branches(prediction),
                "selected_branch_labels": [
                    branch_label(value)
                    for value in selected_branches(prediction)
                ],
                "admission_scope_policy": (
                    (prediction.result or {}).get(
                        "admission_scope_policy",
                        "LATEST_USABLE_EXACT_BRANCH_ROUND"
                    )
                )
            }
            if selected_branch(prediction) is not None
            else {}
        ),
        "is_demo":not get_settings().real_staging,
        "runtime_mode":(
            "REAL_STAGING"
            if get_settings().real_staging
            else "LEGACY_PREVIEW"
        ),
        "candidate_data":True,
        "preview_only":True,
        "simulated_checkout_only":True,
        "production_approved":False,
        "payment_allowed":False,
        "generated_at":datetime.now(
            timezone.utc
        ).isoformat(),
        "reference_year":int(prediction.evidence_year),
        "student_selection_policy":
            forecast["student_selection_policy"],
        "reference_year_programmes":
            forecast["reference_year_programmes"],
        "excluded_older_only_programmes":
            forecast["excluded_older_only_programmes"],
        "eligible_student_programmes":
            forecast["eligible_student_programmes"],
        "target_year":forecast["target_year"],
        "target_round":forecast["target_round"],
        "as_of_round":forecast.get("as_of_round", 0),
        "exam":prediction.exam,
        "category":prediction.category,
        "quota":prediction.quota,
        "coverage_status":(
            "EXPERIMENTAL_CANDIDATE_AVAILABLE"
            if recommendations else "NO_DATA"
        ),
        "source_years":sorted({
            row["year"]
            for item in recommendations
            for row in item["history"]
        },reverse=True),
        "location_filter":forecast["location_filter"],
        "career_evidence_status":
            forecast["career_evidence_status"],
        "conflicting_versions":
            forecast["conflicting_versions"],
        "excluded_sources":
            forecast["excluded_sources"],
        "recommendations":recommendations,
        "recommendation_count":len(recommendations),
        "recommendations_complete":(
            get_settings().real_staging
            and len(recommendations)
            == forecast["eligible_student_programmes"]
        ),
        "notice":(
            (
                "Calculated on demand from real historical "
                "admission evidence. Public release approval "
                "is pending. Forecasts are estimates, not "
                "guarantees of admission."
            )
            if get_settings().real_staging
            else (
                "DEVELOPMENT ONLY. Historical candidate data "
                "and experimental estimates are not approved "
                "for real admission decisions. No real payment "
                "is permitted. Admission is not guaranteed."
            )
        ),
        "methodology":(
            "Forecast target is the following admission year "
            "for the selected round. Recommendations require "
            "evidence from the selected reference year and round. "
            "Where comparable forecast history is insufficient, "
            "observed closing ranks are used only for historical "
            "comparison. Historical observations "
            "are kept separate from estimates. No target-year "
            "rounds are assumed available. Location uses "
            "cutoff source labels, not verified addresses. "
            "Placement and current vacancy "
            "figures remain unknown. Career evidence is "
            "source metadata available at report generation, "
            "not evidence of future employment outcomes."
        )
    }

    if (
        (prediction.result or {}).get(
            "admission_scope_policy"
        ) == "HISTORICAL_CATEGORY_ONLY"
    ):

        report["historical_only"] = True

        report["notice"] = (
            "Historical category guidance only. "
            "Current-cycle admission feasibility cannot be "
            "established under this historical category. "
            "No alternative reservation category has "
            "been substituted."
        )

        report["methodology"] = (
            "Colleges are compared against actual historical "
            "closing ranks for the exact examination, "
            "reservation category, engineering branch "
            "and selected counselling round. "
            "No current-cycle cutoff forecast or admission "
            "probability is provided."
        )

        for row in report["recommendations"]:
            row["forecast_target_year"] = None

    metadata = prediction.result or {}

    if (
        metadata.get("branch_catalogue_version")
        == BRANCH_CATALOGUE_VERSION
    ):

        report["branch_catalogue_version"] = (
            BRANCH_CATALOGUE_VERSION
        )

        chosen = selected_branches(prediction)

        report["selected_branch_label"] = " and ".join(
            branch_label(value) for value in chosen
        )

        for row in report["recommendations"]:

            canonical = canonical_branch(row["branch"])

            row["canonical_branch"] = canonical
            row["canonical_branch_label"] = branch_label(
                canonical
            )

            own_branch = next(
                value for value in chosen
                if matches_branch(prediction, row["branch"], value)
            )

            if is_family(own_branch):

                row["branch_group"] = own_branch

                # Existing report UI displays this field.
                # Use the original college programme title.
                row["canonical_branch_label"] = row["branch"]

                report["branch_selection_mode"] = "GROUP"
                report["branch_family_version"] = FAMILY_VERSION

    return report
