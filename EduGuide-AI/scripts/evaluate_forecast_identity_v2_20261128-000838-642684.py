import json
import gzip
import hashlib
import sys

from pathlib import Path
from collections import defaultdict, Counter
from decimal import Decimal
from statistics import median

from sqlalchemy import create_engine, insert, select, func
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.core.config import get_settings

from app.core.models import (
    CandidateAdmissionSource,
    CandidateAdmissionRecord
)

from app.features.predictions.dynamic_forecast import (
    load_versions,
    resolve_versions,
    estimate_programme
)

assert get_settings().demo


# ==========================================
# Experimental cross-year identity matcher.
# Existing database identifiers are untouched.
# ==========================================

import unicodedata
import re

import app.features.predictions.dynamic_forecast as dynamic

crosswalk_path = Path(
    "/fixtures/comedk-identity-crosswalk-v4-"
    "20261126-181121-675152.json"
)

raw = crosswalk_path.read_bytes()

assert hashlib.sha256(raw).hexdigest() == (
    "90d0ec202c95599c5dc50d29159c128f"
    "5edaaf57328f9d576793cb9952caf4d0"
)

crosswalk = json.loads(
    raw.decode("utf-8-sig")
)

assert crosswalk["summary"]["approved_aliases"] == 0


def lexical(value):

    value = unicodedata.normalize(
        "NFC", str(value or "")
    ).casefold()

    value = value.replace("&", " and ")

    return "".join(
        ch for ch in value if ch.isalnum()
    )


college_aliases = {}

ambiguous_aliases = set()

for item in crosswalk["college_candidates"]:

    key = (
        item["college_code"].upper(),
        lexical(item["original_name"])
    )

    canonical = lexical(
        item["candidate_identity"]
    )

    if not all(key) or not canonical:
        continue

    if key in college_aliases:

        if college_aliases[key] != canonical:

            ambiguous_aliases.add(key)

    college_aliases[key] = canonical

for key in ambiguous_aliases:

    college_aliases.pop(key, None)


def candidate_identity(row):

    exam = str(
        row["exam"]
    ).upper().strip()

    code = str(
        row["college_code"]
    ).upper().strip()

    college = lexical(row["college"])

    branch = lexical(row["branch"])

    if exam == "COMEDK":

        college = college_aliases.get(
            (code, college),
            college
        )

    # Preserve the full branch name.
    # Do not merge different specializations.
    #
    # Code-format differences are ignored only
    # for this experimental matching key.
    # Official source codes remain unchanged.

    return (
        code,
        college,
        branch,
        ""
    )


original_identity = dynamic.identity

# Count ambiguous collisions while retaining
# the existing fail-closed duplicate policy.

original_insert = dynamic.insert_rank

collisions = Counter()


def checked_insert(records, key, rank):

    if key in records:

        collisions[key] += 1

    return original_insert(
        records, key, rank
    )


dynamic.identity = candidate_identity

dynamic.insert_rank = checked_insert


def sample(exam, code, college, branch, branch_code):

    return {
        "exam": exam,
        "college_code": code,
        "college": college,
        "branch": branch,
        "source_branch_code": branch_code
    }


a = sample(
    "COMEDK", "E001",
    "Acharya Institute of Technology, Bangalore",
    "Aeronautical Engineering",
    "B123456789ABC"
)

b = sample(
    "COMEDK", "E001",
    "Acharya Institute of Technology-Soladevanahalli, Bengaluru",
    "Aeronautical Engineering",
    "AE"
)

assert original_identity(a) != original_identity(b)

assert candidate_identity(a) == candidate_identity(b)

# Different institution codes must not merge.

assert candidate_identity(a) != candidate_identity({
    **a, "college_code": "E002"
})

# Different branch specializations must not merge.

assert candidate_identity(a) != candidate_identity({
    **a, "branch": "Aerospace Engineering"
})

assert candidate_identity({
    **a,
    "branch": "Computer Science and Engineering"
}) != candidate_identity({
    **a,
    "branch": "Computer Science and Engineering (AI and ML)"
})

# Missing or differing code formats must not
# alter exact full-name candidate matching.

assert candidate_identity({
    **a, "source_branch_code": None
}) == candidate_identity(a)

# Ambiguous matching must fail closed.

example = {}

key = candidate_identity(a)

checked_insert(
    example, key, Decimal("10000")
)

try:

    checked_insert(
        example, key, Decimal("20000")
    )

except ValueError:

    pass

else:

    raise AssertionError(
        "Duplicate programme was silently accepted"
    )

collisions.clear()

print("EXACT_LABEL_MATCHING_TESTS: PASS")
print("DIFFERENT_COLLEGE_CODE_ISOLATION: PASS")
print("DIFFERENT_SPECIALIZATION_ISOLATION: PASS")
print("AMBIGUOUS_PROGRAMME_REJECTION: PASS")

print("CANDIDATE_COLLEGE_ALIASES:", len(college_aliases))



# ==========================================
# 1. Reuse the previously tested fixture loader
# ==========================================

old = Path("/tmp/previous_test.py").read_text(
    encoding="utf-8-sig"
).replace("\r\n", "\n")

start = old.index('root = Path("/fixtures")')
end = old.index("\ncases = [", start)

loader = old[start:end]

old_filter = (
    '            if ref["category"] not in '
    '{"GM", "GMH", "KKR"}:\n'
    '                continue\n'
)

assert loader.count(old_filter) == 1

# This time include every available category.

loader = loader.replace(old_filter, "")

exec(compile(
    loader,
    "previous_verified_fixture_loader",
    "exec"
), globals())

assert real_count == 261778, real_count

print("HISTORICAL_RECORDS_LOADED:", real_count)
print("HISTORICAL_SOURCES_LOADED:", len(datasets))

# ==========================================
# 2. Forecast methods
# ==========================================

METHODS = (
    "LATEST_HISTORICAL",
    "HISTORICAL_MEDIAN",
    "RECENCY_WEIGHTED",
    "CURRENT_ROUND_ADJUSTED",
    "HYBRID"
)


def bounded(value):

    if value is None:
        return None

    return max(
        Decimal(1),
        min(Decimal(5000000), value)
    )


def forecasts(key, resolved, year, rnd, as_of):

    # Only previous years and explicitly available
    # earlier current-year rounds can be features.

    safe = {
        period: item
        for period, item in resolved.items()
        if (
            period[0] < year
            or (
                period[0] == year
                and period[1] <= as_of
            )
        )
    }

    assert all(
        yr < year or rr <= as_of
        for yr, rr in safe
    )

    history = [
        (yr, item["records"][key])
        for (yr, rr), item in sorted(safe.items())
        if (
            yr < year
            and rr == rnd
            and key in item["records"]
        )
    ]

    current = [
        (rr, item["records"][key])
        for (yr, rr), item in sorted(safe.items())
        if (
            yr == year
            and rr <= as_of
            and key in item["records"]
        )
    ]

    result = {
        method: None
        for method in METHODS
    }

    if history:

        result["LATEST_HISTORICAL"] = history[-1][1]

    if len(history) >= 2:

        result["HISTORICAL_MEDIAN"] = median([
            value for _, value in history
        ])

        weights = [
            Decimal("0.75") ** (year-1-yr)
            for yr, _ in history
        ]

        result["RECENCY_WEIGHTED"] = (
            sum(
                value * weight
                for (_, value), weight
                in zip(history, weights)
            )
            / sum(weights)
        )

    if current:

        earlier_round, current_rank = current[-1]

        ratios = []

        for yr, target_rank in history:

            earlier = safe.get((yr, earlier_round))

            if earlier and key in earlier["records"]:

                prior = earlier["records"][key]

                if prior > 0:

                    ratios.append(
                        target_rank / prior
                    )

        if len(ratios) >= 2:

            adjusted = (
                current_rank * median(ratios)
            )

            result["CURRENT_ROUND_ADJUSTED"] = adjusted

            baseline = result["RECENCY_WEIGHTED"]

            if baseline is not None:

                result["HYBRID"] = (
                    adjusted + baseline
                ) / Decimal(2)

    # Evaluate the actual currently installed engine
    # separately from the candidate methods.

    installed = estimate_programme(
        key, safe, year, rnd, as_of
    )

    value = installed["experimental_estimate"]

    result["INSTALLED_ENGINE_V1"] = (
        Decimal(value)
        if value is not None else None
    )

    return {
        method: bounded(value)
        for method, value in result.items()
    }


# ==========================================
# 3. Error metrics
# ==========================================

def metrics(pairs, denominator):

    n = len(pairs)

    if not n:

        return {
            "evaluated": 0,
            "coverage_pct": 0.0,
            "mae": None,
            "median_ape_pct": None,
            "mean_ape_pct": None,
            "optimistic_pct": None
        }

    errors = [
        abs(predicted-actual)
        for predicted, actual in pairs
    ]

    percentages = [
        float(
            abs(predicted-actual) / actual
            * Decimal(100)
        )
        for predicted, actual in pairs
    ]

    optimistic = sum(
        predicted > actual
        for predicted, actual in pairs
    )

    return {
        "evaluated": n,
        "coverage_pct": round(
            n / denominator * 100, 4
        ) if denominator else 0.0,
        "mae": round(
            float(sum(errors) / n), 2
        ),
        "median_ape_pct": round(
            median(percentages), 4
        ),
        "mean_ape_pct": round(
            sum(percentages) / n, 4
        ),
        "optimistic_pct": round(
            optimistic / n * 100, 4
        )
    }


def stage_label(sources):

    stages = [
        str(
            x.get("document_stage", "")
        ).upper()
        for x in sources
    ]

    if any("PROVISIONAL" in x for x in stages):
        return "PROVISIONAL"

    if any("MOCK" in x for x in stages):
        return "MOCK"

    # The registry is still candidate data.
    # Do not assume production source approval.

    return "NON_PROVISIONAL_CANDIDATE"


# ==========================================
# 4. Time-separated historical evaluation
# ==========================================

groups = defaultdict(list)

raw_counts = Counter()
eligible_counts = Counter()

conflicts = []

with RealSession() as db:

    raw = db.execute(
        select(
            CandidateAdmissionSource.exam,
            CandidateAdmissionSource.year,
            CandidateAdmissionSource.round_no,
            CandidateAdmissionSource.quota,
            CandidateAdmissionRecord.category,
            func.count()
        )
        .join(
            CandidateAdmissionRecord,
            CandidateAdmissionRecord.slot
                == CandidateAdmissionSource.slot
        )
        .where(
            CandidateAdmissionSource.year.in_(
                [2025, 2026]
            )
        )
        .group_by(
            CandidateAdmissionSource.exam,
            CandidateAdmissionSource.year,
            CandidateAdmissionSource.round_no,
            CandidateAdmissionSource.quota,
            CandidateAdmissionRecord.category
        )
    ).all()

    scopes = defaultdict(set)

    for exam, year, rnd, quota, category, count in raw:

        scopes[(exam, year, quota)].add(category)

        raw_counts[
            (exam, year, rnd, quota, category)
        ] = count

    for (exam, year, quota), categories in sorted(
        scopes.items()
    ):

        max_round = 4 if exam == "COMEDK" else 3

        print(
            "EVALUATING:",
            exam, year, quota,
            "CATEGORIES:", len(categories),
            flush=True
        )

        for category in sorted(categories):

            versions, excluded = load_versions(
                db, exam, year,
                max_round, quota, category
            )

            resolved, version_conflicts = resolve_versions(
                versions
            )

            for item in version_conflicts:

                conflicts.append({
                    "exam": exam,
                    "evaluation_year": year,
                    "quota": quota,
                    "category": category,
                    **item
                })

            for rnd in range(1, max_round+1):

                actual_period = resolved.get(
                    (year, rnd)
                )

                if not actual_period:
                    continue

                stage = stage_label(
                    actual_period["sources"]
                )

                if stage == "MOCK":
                    continue

                actual_records = actual_period["records"]

                eligible_counts[
                    (exam, year, rnd, quota, category)
                ] = len(actual_records)

                modes = [
                    ("PRE_COUNSELLING", 0)
                ]

                if rnd > 1:

                    modes.append((
                        "EARLIER_ROUNDS_AVAILABLE",
                        rnd-1
                    ))

                for mode, as_of in modes:

                    group = (
                        year,
                        exam,
                        quota,
                        rnd,
                        mode,
                        stage
                    )

                    for key, actual in actual_records.items():

                        predictions = forecasts(
                            key, resolved,
                            year, rnd, as_of
                        )

                        groups[group].append({
                            "actual": actual,
                            "predictions": predictions
                        })

assert groups

# ==========================================
# 5. Compare methods on identical programmes
# ==========================================

reports = []

selected = {}


def comparable_methods(mode):

    if mode == "PRE_COUNSELLING":

        return METHODS[:3]

    return METHODS


def comparison(rows, methods):

    common = [
        row for row in rows
        if all(
            row["predictions"][method] is not None
            for method in methods
        )
    ]

    output = {}

    for method in methods:

        output[method] = metrics(
            [
                (
                    row["predictions"][method],
                    row["actual"]
                )
                for row in common
            ],
            len(rows)
        )

    return len(common), output


# Select only using 2025 development data.
# 2026 results do not influence selection.

for group, rows in sorted(groups.items()):

    year, exam, quota, rnd, mode, stage = group

    if year != 2025:
        continue

    if stage != "NON_PROVISIONAL_CANDIDATE":
        continue

    common_count, comparable = comparison(
        rows,
        comparable_methods(mode)
    )

    selection_key = (
        exam, quota, rnd, mode
    )

    if common_count >= 30:

        winner = min(
            comparable,
            key=lambda method: (
                comparable[method]["median_ape_pct"],
                comparable[method]["mae"],
                method
            )
        )

        selected[selection_key] = {
            "method": winner,
            "development_common_samples": common_count,
            "selection_basis": (
                "2025_COMMON_SAMPLE_MEDIAN_APE"
            )
        }


# ==========================================
# 6. Held-out evaluation and coverage
# ==========================================

for group, rows in sorted(groups.items()):

    year, exam, quota, rnd, mode, stage = group

    methods = comparable_methods(mode)

    common_count, comparable = comparison(
        rows, methods
    )

    availability = {}

    for method in (
        *METHODS, "INSTALLED_ENGINE_V1"
    ):

        pairs = [
            (
                row["predictions"][method],
                row["actual"]
            )
            for row in rows
            if row["predictions"][method] is not None
        ]

        availability[method] = metrics(
            pairs, len(rows)
        )

    selection_key = (
        exam, quota, rnd, mode
    )

    policy = selected.get(
        selection_key,
        {
            "method": "LATEST_HISTORICAL",
            "development_common_samples": 0,
            "selection_basis": (
                "DEFAULT_INSUFFICIENT_DEVELOPMENT_DATA"
            )
        }
    )

    policy_pairs = []

    fallback_count = 0

    # Fixed policy derived from development data.
    # No selecting winners based on holdout errors.

    for row in rows:

        value = row["predictions"][policy["method"]]

        if value is None:

            value = row["predictions"][
                "LATEST_HISTORICAL"
            ]

            if value is not None:
                fallback_count += 1

        if value is not None:

            policy_pairs.append((
                value, row["actual"]
            ))

    report = {
        "year": year,
        "exam": exam,
        "quota": quota,
        "round": rnd,
        "mode": mode,
        "document_stage": stage,
        "eligible_observations": len(rows),
        "common_comparison_samples": common_count,
        "same_sample_comparison": comparable,
        "all_available_estimates": availability,
        "selected_policy": policy,
        "policy_fallback_count": fallback_count,
        "policy_metrics": metrics(
            policy_pairs, len(rows)
        )
    }

    reports.append(report)

    result = report["policy_metrics"]

    print(
        "FORECAST_RESULT:",
        year, exam, quota,
        "ROUND", rnd,
        mode, stage,
        "METHOD", policy["method"],
        "COVERAGE", result["coverage_pct"],
        "MEDIAN_APE", result["median_ape_pct"],
        "OPTIMISTIC", result["optimistic_pct"],
        flush=True
    )


# ==========================================
# 7. Explicit leakage regression
# ==========================================

key = (
    "TEST",
    "SYNTHETIC COLLEGE",
    "COMPUTER SCIENCE",
    "CS"
)

def period(rank):

    return {
        "records": {
            key: Decimal(rank)
        },
        "sources": []
    }


fixture = {
    (2024, 1): period(10000),
    (2024, 2): period(11000),
    (2025, 1): period(10000),
    (2025, 2): period(13000),
    (2026, 1): period(15000)
}

before = forecasts(
    key, fixture, 2026, 2, 1
)

fixture[(2026, 2)] = period(999999)
fixture[(2026, 3)] = period(888888)
fixture[(2027, 1)] = period(777777)

after = forecasts(
    key, fixture, 2026, 2, 1
)

assert before == after

assert after["CURRENT_ROUND_ADJUSTED"] == Decimal(18000)

print("FUTURE_DATA_LEAKAGE_REGRESSION: PASS")

# ==========================================
# 8. Save complete evaluation evidence
# ==========================================

holdout = [
    row for row in reports
    if row["year"] == 2026
]

assert holdout

result = {
    "historical_records_loaded": real_count,
    "source_count": len(datasets),
    "development_year": 2025,
    "holdout_year": 2026,
    "raw_target_observations": [
        {
            "exam": key[0],
            "year": key[1],
            "round": key[2],
            "quota": key[3],
            "category": key[4],
            "raw_records": count,
            "eligible_records": eligible_counts[key]
        }
        for key, count in sorted(raw_counts.items())
    ],
    "evaluation_groups": reports,
    "version_conflicts": conflicts,
    "development_selected_policy_count": len(selected),
    "holdout_groups": len(holdout),
    "future_data_leakage_regression": "PASS",
    "production_approved": False,
    "cross_year_identity_approved": False,
    "admission_probability_calibrated": False,
    "source_authenticity_verified": False,
    "production_model_changed": False,
    "new_dashboard_created": False
}


result["identity_policy"] = (
    "EXPERIMENTAL_FULL_LABEL_AND_EXISTING_COLLEGE_ALIAS"
)

result["ambiguous_programme_collision_events"] = sum(
    collisions.values()
)

result["candidate_aliases"] = len(college_aliases)

result["source_identity_records_modified"] = False

result["cross_year_identity_approved"] = False

print(
    "AMBIGUOUS_COLLISION_EVENTS:",
    sum(collisions.values())
)

print("EVALUATION_JSON_BEGIN")
print(json.dumps(result, separators=(",", ":")))
print("EVALUATION_JSON_END")

real_engine.dispose()

print("FORECAST_IDENTITY_TRIAL_V2: PASS")
