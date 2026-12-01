import csv
import re
import sys
import json
import math
import runpy
import hashlib

from pathlib import Path
from statistics import mean, median
from collections import defaultdict
from datetime import datetime, timezone

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data" / "verification"

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def norm(value):
    return " ".join(
        str(value or "").strip().split()
    ).casefold()

inventory_path = VERIFY / (
    "comedk-consolidated-evidence-audit-v1-"
    "20261126-173322-941926.json"
)

database_path = VERIFY / (
    "comedk-consolidated-supabase-v1-"
    "20261126-230533-362646.json"
)

expected_inventory = (
    "de7d994ca6f0ce3ececcdd1254abf5089"
    "876adf28fd88d85e6ff2e59aa6a70e2"
)

expected_database = (
    "a49920072edc5eaecd4c34057f3cf86da"
    "067facf9f777c665b02d5d7e304811d"
)

if sha(inventory_path) != expected_inventory:
    raise RuntimeError("COMEDK inventory checksum changed")

if sha(database_path) != expected_database:
    raise RuntimeError("COMEDK database evidence changed")

inventory = json.loads(
    inventory_path.read_text(encoding="utf-8-sig")
)

database = json.loads(
    database_path.read_text(encoding="utf-8-sig")
)

assert database["database_equivalence"] == "PASS"
assert database["verified_records"] == 7437
assert database["verified_datasets"] == 12

service_path = ROOT / (
    "backend/app/features/predictions/service.py"
)

expected_service = (
    "987e1c303658d262d872e0588f9f27e2"
    "b7073faa5d77e9b4cbddd6f8fa66b669"
)

if sha(service_path) != expected_service:
    raise RuntimeError("Existing prediction service changed")

module_path = ROOT / (
    "backend/app/features/predictions/historical_forecast.py"
)

module = runpy.run_path(str(module_path))
forecast = module["forecast"]
classify = module["classify_historical_fit"]

# ==================================================
# 1. FORECAST MODULE UNIT TESTS
# ==================================================

assert forecast([], 2025) is None

sample = forecast(
    [(2022, 10000), (2023, 12000), (2024, 14000)],
    2025
)

assert sample["last_same_round"] == 14000
assert sample["historical_median"] == 12000
assert 12000 < sample["recency_weighted"] < 14000

assert classify(10000, 10000) == "historically_within"
assert classify(11000, 10000) == "near_historical_cutoff"
assert classify(12000, 10000) == "historically_above"

for bad in [
    [(2025, 10000)],
    [(2022, -1)],
    [(2022, float("nan"))],
    [(2022, 10000), (2022, 11000)],
]:
    try:
        forecast(bad, 2025)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid history accepted")

print("FORECAST_UNIT_TESTS: PASS")
print("PRIOR_EVIDENCE_LOCKS: PASS")

# ==================================================
# 2. LOAD ONLY CHECKSUM-LINKED COMEDK CANDIDATES
# ==================================================

locks = {
    inventory_path: sha(inventory_path),
    database_path: sha(database_path),
    module_path: sha(module_path),
    service_path: sha(service_path),
}

records = []
loaded = set()

for dataset in inventory["dataset_summaries"]:

    candidates = [
        item for item in dataset["csv_candidates"]
        if item["inventory_eligible"]
        and item["checksum_linked_evidence"]
    ]

    hashes = {item["sha256"] for item in candidates}

    if len(hashes) != 1:
        raise RuntimeError(
            "Ambiguous candidate: " + str(dataset["dataset"])
        )

    item = sorted(
        candidates,
        key=lambda x: x["path"]
    )[0]

    path = ROOT / item["path"]

    if sha(path) != item["sha256"]:
        raise RuntimeError("Source checksum mismatch")

    locks[path] = item["sha256"]

    if "2024" in dataset["dataset"] and (
        re.search(r"round\s*3", dataset["dataset"], re.I)
    ):
        assert item["records"] == 339

    with path.open(
        encoding="utf-8-sig", newline=""
    ) as f:

        rows = list(csv.DictReader(f))

    assert len(rows) == item["records"]

    for row in rows:

        assert row["exam"].strip().upper() == "COMEDK"

        year = int(row["year"])
        rnd = int(re.search(
            r"\d+", row["round"]
        ).group())

        category = row["category"].strip().upper()

        # Dataset-specific codes and conservative name
        # matching: never merge different identities blindly.

        college_code = row["college_code"].strip().upper()
        branch_code = row["branch_code"].strip().upper()

        college = norm(row["college"])
        branch = norm(row["branch"])

        rank = float(row["closing_rank"])

        assert category in {"GM", "KKR"}
        assert year in range(2022, 2026)
        assert rnd in (1, 2, 3)
        assert math.isfinite(rank) and rank > 0

        key = (
            college_code, branch_code, category
        )

        identity = (
            year, rnd, *key
        )

        if identity in loaded:
            raise RuntimeError(
                "Duplicate record: " + str(identity)
            )

        loaded.add(identity)

        records.append({
            "year": year,
            "round": rnd,
            "key": key,
            "college": college,
            "branch": branch,
            "rank": rank,
        })

    print(
        "LOADED:", dataset["dataset"],
        "| RECORDS:", len(rows),
        "| SHA256:", item["sha256"]
    )

assert len(records) == 7437

print("COMEDK_CANDIDATE_RECORDS:", len(records))

# ==================================================
# 3. CHRONOLOGICAL BACKTEST
# ==================================================



import unicodedata
from collections import Counter

METHODS = [
    "current_latest_any_round",
    "last_same_round",
    "historical_median",
    "recency_weighted",
]

def lexical(value):
    text = unicodedata.normalize(
        "NFKC", str(value)
    ).casefold().replace("&", " and ")

    return "".join(
        c for c in text if c.isalnum()
    )

def college_core(value):
    return lexical(re.split(
        r"[,;\-\u2013\u2014]",
        value,
        maxsplit=1
    )[0])

def build_identity_policy(training):

    names = defaultdict(set)
    annual = defaultdict(set)
    owners = defaultdict(set)

    for row in training:

        code = row["key"][0]
        name = row["college"]

        names[code].add(name)
        annual[(code, row["year"])].add(
            lexical(name)
        )
        owners[college_core(name)].add(code)

    approved_candidates = {}

    for code, variants in names.items():

        cores = {
            college_core(n) for n in variants
        }

        if len(cores) != 1:
            continue

        core = next(iter(cores))

        if len(core) < 12:
            continue

        if len(owners[core]) != 1:
            continue

        if any(
            len(values) > 1
            for (c, y), values in annual.items()
            if c == code
        ):
            continue

        approved_candidates[code] = core

    return approved_candidates


def identity(row, policy):

    code = row["key"][0]
    core = college_core(row["college"])

    college = (
        ("core", core)
        if policy.get(code) == core
        else ("full", lexical(row["college"]))
    )

    return (
        college,
        lexical(row["branch"])
    )


def programme_key(row):
    return (*row["key"], row["round"])


def quantile(values, fraction):

    ordered = sorted(values)

    position = (len(ordered) - 1) * fraction

    lower = math.floor(position)
    upper = math.ceil(position)

    return (
        ordered[lower]
        + (ordered[upper] - ordered[lower])
        * (position - lower)
    )


def metrics(rows, method):

    selected = [
        r for r in rows if r["method"] == method
    ]

    if not selected:
        return None

    return {
        "records": len(selected),
        "mae": round(mean(
            r["absolute_error"] for r in selected
        ), 2),
        "median_percentage_error": round(median(
            r["percentage_error"] for r in selected
        ), 3),
        "mean_log_error": round(mean(
            r["log_error"] for r in selected
        ), 6),
        "optimistic_rate": round(100 * mean(
            r["forecast_rank"] > r["actual_rank"]
            for r in selected
        ), 2),
    }


evidence = []
forecast_inventory = []
folds = {}
past_residuals = []

for test_year in (2023, 2024, 2025):

    print(
        "\n========== TEST YEAR",
        test_year,
        "=========="
    )

    training = [
        r for r in records
        if r["year"] < test_year
    ]

    assert all(
        r["year"] < test_year for r in training
    )

    # Identity policy learned exclusively from prior years.

    policy = build_identity_policy(training)

    annual_identities = defaultdict(set)

    for row in training:

        annual_identities[
            (row["year"], *row["key"][:2])
        ].add(identity(row, policy))

    train_by_programme = defaultdict(list)

    for row in training:

        annual_key = (
            row["year"], *row["key"][:2]
        )

        if len(annual_identities[annual_key]) != 1:
            continue

        train_by_programme[row["key"]].append(row)

    forecasts = {}
    ambiguous = 0

    # Generate ALL forecasts before selecting test rows.

    for key, history in train_by_programme.items():

        for rnd in (1, 2, 3):

            same_round = [
                r for r in history
                if r["round"] == rnd
            ]

            if not same_round:
                continue

            identities = {
                identity(r, policy)
                for r in same_round
            }

            if len(identities) != 1:
                ambiguous += 1
                continue

            programme_identity = next(
                iter(identities)
            )

            compatible = [
                r for r in history
                if identity(r, policy)
                == programme_identity
            ]

            result = forecast(
                [
                    (r["year"], r["rank"])
                    for r in same_round
                ],
                test_year
            )

            current = max(
                compatible,
                key=lambda r: (
                    r["year"], r["round"]
                )
            )

            predictions = {
                "current_latest_any_round": current["rank"],
                "last_same_round": result["last_same_round"],
                "historical_median": result["historical_median"],
                "recency_weighted": result["recency_weighted"],
            }

            # Empirical error range, using earlier folds only.

            residuals = [
                r["ratio"]
                for r in past_residuals
                if r["category"] == key[2]
                and r["round"] == rnd
            ]

            interval = None

            if len(residuals) >= 50:

                estimate = predictions[
                    "last_same_round"
                ]

                interval = (
                    max(1, estimate * quantile(
                        residuals, 0.10
                    )),
                    estimate * quantile(
                        residuals, 0.90
                    )
                )

            forecasts[(*key, rnd)] = {
                "identity": programme_identity,
                "predictions": predictions,
                "history_years": result["observation_count"],
                "source_years": result["source_years"],
                "interval": interval,
                "interval_sample_size": len(residuals),
            }

    # Forecast catalogue is frozen before evaluation.

    catalogue_sha = hashlib.sha256(
        json.dumps(
            [
                [list(k), v]
                for k, v in sorted(forecasts.items())
            ],
            sort_keys=True
        ).encode("utf-8")
    ).hexdigest()

    for key, result in sorted(forecasts.items()):

        forecast_inventory.append({
            "test_year": test_year,
            "college_code": key[0],
            "branch_code": key[1],
            "category": key[2],
            "round": key[3],
            **result,
        })

    print("FORECAST_CATALOGUE_SHA256:", catalogue_sha)
    print("FORECASTS_GENERATED:", len(forecasts))

    testing = [
        r for r in records
        if r["year"] == test_year
    ]

    target_identities = defaultdict(set)

    for target in testing:

        target_identities[
            target["key"][:2]
        ].add(identity(target, policy))

    counts = Counter()
    fold_evidence = []
    new_residuals = []
    interval_hits = []

    for target in testing:

        key = programme_key(target)

        candidate = forecasts.get(key)

        if candidate is None:
            counts["no_forecast"] += 1
            continue

        if (
            len(target_identities[
                target["key"][:2]
            ]) != 1
            or identity(target, policy)
            != candidate["identity"]
        ):
            counts["identity_review"] += 1
            continue

        actual = target["rank"]

        counts["evaluated"] += 1

        if candidate["history_years"] >= 2:
            counts["multi_year"] += 1

        interval = candidate["interval"]

        if interval is not None:

            interval_hits.append(
                interval[0] <= actual <= interval[1]
            )

        for method, estimate in (
            candidate["predictions"].items()
        ):

            fold_evidence.append({
                "test_year": test_year,
                "college_code": key[0],
                "branch_code": key[1],
                "category": key[2],
                "round": key[3],
                "method": method,
                "history_years": candidate["history_years"],
                "actual_rank": actual,
                "forecast_rank": estimate,
                "absolute_error": abs(estimate - actual),
                "percentage_error": (
                    100 * abs(estimate - actual) / actual
                ),
                "log_error": abs(
                    math.log(estimate / actual)
                ),
                "range_lower": (
                    interval[0] if interval
                    and method == "last_same_round"
                    else None
                ),
                "range_upper": (
                    interval[1] if interval
                    and method == "last_same_round"
                    else None
                ),
            })

        new_residuals.append({
            "year": test_year,
            "category": key[2],
            "round": key[3],
            "ratio": actual / candidate[
                "predictions"
            ]["last_same_round"],
        })

    # Only after evaluation can these errors be used
    # to estimate ranges for a subsequent test year.

    past_residuals.extend(new_residuals)
    evidence.extend(fold_evidence)

    assert (
        counts["evaluated"]
        + counts["no_forecast"]
        + counts["identity_review"]
        == len(testing)
    )

    result = {
        "training_records": len(training),
        "test_records": len(testing),
        "training_only_college_core_candidates": len(policy),
        "forecast_catalogue_sha256": catalogue_sha,
        "forecasts_generated": len(forecasts),
        "ambiguous_training_programmes": ambiguous,
        "evaluated": counts["evaluated"],
        "multi_year": counts["multi_year"],
        "no_forecast": counts["no_forecast"],
        "identity_review": counts["identity_review"],
        "coverage_percentage": round(
            100 * counts["evaluated"] / len(testing), 2
        ),
        "empirical_range_evaluations": len(interval_hits),
        "empirical_range_coverage": (
            round(100 * mean(interval_hits), 2)
            if interval_hits else None
        ),
        "metrics": {
            method: metrics(fold_evidence, method)
            for method in METHODS
        },
    }

    folds[str(test_year)] = result

    print(
        "FOLD_RESULT:",
        json.dumps(result)
    )

overall = {
    method: metrics(evidence, method)
    for method in METHODS
}

multi_year_only = {
    method: metrics(
        [
            row for row in evidence
            if row["history_years"] >= 2
        ],
        method
    )
    for method in METHODS
}

for path, digest in locks.items():

    if sha(path) != digest:
        raise RuntimeError(
            "Locked source changed: " + str(path)
        )

base = VERIFY / (
    "comedk-forecast-backtest-v5-" + STAMP
)

evidence_path = base.with_suffix(".csv")

if evidence:

    with evidence_path.open(
        "x", encoding="utf-8-sig", newline=""
    ) as f:

        writer = csv.DictWriter(
            f, fieldnames=list(evidence[0])
        )
        writer.writeheader()
        writer.writerows(evidence)

catalogue_path = VERIFY / (
    "comedk-forecast-catalogue-v5-" + STAMP + ".json"
)

with catalogue_path.open(
    "x", encoding="utf-8"
) as f:

    json.dump(forecast_inventory, f, indent=2)

summary = {
    "backtest_version": 5,
    "input_records": len(records),
    "folds": folds,
    "overall": overall,
    "multi_year_only": multi_year_only,
    "provisional_method": "last_same_round",
    "identity_policy": "TRAINING_ONLY_EXPERIMENTAL",
    "identity_alias_approval": "PENDING",
    "fresh_unseen_year_validation": "PENDING",
    "probability_calibration": "NOT_PERFORMED",
    "forecast_evidence_csv": (
        str(evidence_path) if evidence else None
    ),
    "forecast_catalogue": str(catalogue_path),
    "source_immutability": "PASS",
    "live_service_modified": False,
    "database_connection": "NONE",
    "database_writes": 0,
    "publication": "NONE",
    "final_verdict": "OFFLINE_EVALUATION_ONLY",
}

summary_path = base.with_suffix(".json")

with summary_path.open(
    "x", encoding="utf-8"
) as f:

    json.dump(summary, f, indent=2)

print("\n========== V5 FINAL SUMMARY ==========")

for method in METHODS:

    print(
        "METHOD:", method,
        "| OVERALL:", json.dumps(overall[method]),
        "| MULTI_YEAR:",
        json.dumps(multi_year_only[method])
    )

print("TRAINING_ONLY_IDENTITY_POLICY: APPLIED")
print("FORECAST_BEFORE_TARGET_EVALUATION: YES")
print("PRIOR_FOLD_RESIDUALS_ONLY: YES")
print("UNSEEN_YEAR_VALIDATION: PENDING")
print("SOURCE_IMMUTABILITY: PASS")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("SUMMARY_JSON:", summary_path)
print("FORECAST_CATALOGUE:", catalogue_path)
