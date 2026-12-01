import sys
import re
import csv
import json
import math
import hashlib
import statistics

from pathlib import Path
from decimal import Decimal
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data/verification"

SOURCE = VERIFY / "kcet-numeric-final-v1-20261126-190457-752199"

CROSSWALK = VERIFY / (
    "kcet-seat-crosswalk-v2-20261126-191038-914814"
)

REGISTRY = VERIFY / (
    "kcet-course-registry-v1-20261126-190654-454978"
)

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = VERIFY / ("kcet-forecast-backtest-v1-" + STAMP)
OUT.mkdir()

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save(name, data):
    with (OUT / name).open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def normalize(value):

    value = value.casefold().replace("&", " and ")

    value = re.sub(
        r"\bengg\b", "engineering", value
    )

    return re.sub(r"[^a-z0-9]", "", value)

def position(slot, row):

    return (
        slot,
        str(row["source_page"]),
        str(row["table_index"]),
        str(row["row_index"]),
        str(row["column_index"])
    )

def identity(row):

    return (
        normalize(row["college"]),
        normalize(row["branch"])
    )

def logical_key(row):

    return (
        row["college_code"],
        row["branch_code"],
        row["quota"],
        row["category"],
        int(row["round"])
    )

def scope_allowed(row):

    if row["scope"] != "ENGINEERING_CANDIDATE":
        return False

    label = normalize(row["branch"])

    excluded = {
        "bplan",
        "planning",
        "design",
        "fashiondesign",
        "industrialdesign",
        "communicationdesign",
        "lifestyleandaccessorydesign",
        "bachelorofdesigninteriordesign"
    }

    return label not in excluded

manifest = load(SOURCE / "candidate-manifest.json")
source_summary = load(SOURCE / "summary.json")

assert source_summary["saved_table_numeric_audit"] == "PASS"
assert source_summary["total_candidate_records"] == 206216
assert len(manifest) == 24

locks = {}

for slot, item in manifest.items():

    path = Path(item["csv"])

    assert sha(path) == item["sha256"]
    locks[path] = item["sha256"]

print("SOURCE_MANIFEST: PASS")
print("DATASETS:", len(manifest))

year_records = defaultdict(list)
excluded = Counter()

def read_year(year):

    results = []

    for slot, item in sorted(manifest.items()):

        if not slot.startswith(str(year) + "-"):
            continue

        path = Path(item["csv"])
        count = 0

        with path.open(
            encoding="utf-8-sig", newline=""
        ) as f:

            for row in csv.DictReader(f):

                count += 1

                rank = Decimal(row["closing_rank"])

                assert rank.is_finite()
                assert Decimal(1) <= rank <= Decimal(5000000)

                assert row["source_sha256"] == (
                    item["source_sha256"]
                )

                row["_slot"] = slot
                row["_rank"] = rank

                results.append(row)

        assert count == item["records"]

    return results

# Load 2022-2024 only for development and selection.

for year in (2022, 2023, 2024):

    rows = read_year(year)

    for row in rows:

        if not scope_allowed(row):

            excluded["OUT_OF_SCOPE_CANDIDATE"] += 1
            continue

        # The initial experiment is General only.
        # HK remains isolated until its evidence
        # and counselling eligibility are resolved.

        if row["quota"] != "GENERAL":

            excluded["HK_NOT_IN_INITIAL_EXPERIMENT"] += 1
            continue

        if not row["branch_code"]:

            excluded["MISSING_HISTORICAL_CODE"] += 1
            continue

        year_records[year].append(row)

    print(
        "YEAR:", year,
        "| SOURCE_ROWS:", len(rows),
        "| GENERAL_ENGINEERING_CANDIDATES:",
        len(year_records[year])
    )

METHODS = (
    "latest_same_round",
    "median_same_round",
    "weighted_same_round"
)

def forecasts(history, target_year):

    history = sorted(history)

    assert history

    years = [year for year, _ in history]

    assert len(years) == len(set(years))
    assert max(years) < target_year

    values = [value for _, value in history]

    weights = [
        Decimal("0.65") ** (target_year - year - 1)
        for year, _ in history
    ]

    weighted = (
        sum(
            value * weight
            for value, weight in zip(values, weights)
        ) / sum(weights)
    )

    return {
        "latest_same_round": values[-1],
        "median_same_round": statistics.median(values),
        "weighted_same_round": weighted
    }

def build_catalogue(target_year):

    training = defaultdict(
        lambda: defaultdict(list)
    )

    identity_conflicts = 0
    duplicate_year_keys = 0

    for year, rows in year_records.items():

        if year >= target_year:
            continue

        for row in rows:

            training[logical_key(row)][year].append(row)

    catalogue = {}

    for key, years in training.items():

        if any(
            len(rows) != 1 for rows in years.values()
        ):

            duplicate_year_keys += 1
            continue

        observations = [
            (year, rows[0])
            for year, rows in sorted(years.items())
        ]

        identities = {
            identity(row)
            for _, row in observations
        }

        # Conservative identity guard:
        # same code is not sufficient when the
        # institution or branch name has changed.

        if len(identities) != 1:

            identity_conflicts += 1
            continue

        history = [
            (year, row["_rank"])
            for year, row in observations
        ]

        estimates = forecasts(history, target_year)

        latest_year, latest_row = observations[-1]

        catalogue[key] = {
            "identity": list(identities)[0],
            "college": latest_row["college"],
            "branch": latest_row["branch"],
            "history": [
                {
                    "year": year,
                    "rank": str(value)
                }
                for year, value in history
            ],
            "estimates": {
                method: str(value)
                for method, value in estimates.items()
            },
            "latest_source_year": latest_year
        }

    return catalogue, {
        "training_identity_conflicts": identity_conflicts,
        "duplicate_training_year_keys": duplicate_year_keys,
        "forecastable_keys": len(catalogue)
    }

def freeze_catalogue(catalogue, target_year):

    rows = []

    for key, payload in sorted(catalogue.items()):

        college, branch, quota, category, rnd = key

        rows.append({
            "target_year": target_year,
            "college_code": college,
            "branch_code": branch,
            "quota": quota,
            "category": category,
            "round": rnd,
            **payload,
            "production_approved": False,
            "admission_probability": None
        })

    path = OUT / (
        "frozen-catalogue-" + str(target_year) + ".json"
    )

    save(path.name, rows)

    digest = sha(path)

    print(
        "FROZEN_CATALOGUE:", target_year,
        "| KEYS:", len(rows),
        "| SHA256:", digest
    )

    return digest

def metrics(rows, method):

    if not rows:
        return None

    errors = []
    percentages = []
    log_errors = []
    optimistic = 0

    for row in rows:

        actual = Decimal(row["actual"])
        predicted = Decimal(row["predictions"][method])

        errors.append(float(abs(predicted - actual)))

        percentages.append(
            float(abs(predicted - actual) / actual) * 100
        )

        log_errors.append(
            abs(math.log(float(predicted / actual)))
        )

        # Larger cutoff prediction can overstate
        # feasibility for higher-ranked students.

        optimistic += int(predicted > actual)

    return {
        "evaluated": len(rows),
        "mae": round(statistics.mean(errors), 6),
        "median_absolute_percentage_error": round(
            statistics.median(percentages), 6
        ),
        "mean_absolute_log_error": round(
            statistics.mean(log_errors), 9
        ),
        "optimistic_forecast_pct": round(
            optimistic / len(rows) * 100, 4
        )
    }

def evaluate(catalogue, rows, year):

    tested = defaultdict(list)

    for row in rows:
        tested[logical_key(row)].append(row)

    results = []
    skipped = Counter()

    for key, group in tested.items():

        if len(group) != 1:

            skipped["DUPLICATE_TEST_KEY"] += len(group)
            continue

        row = group[0]
        candidate = catalogue.get(key)

        if candidate is None:

            skipped["NO_SAFE_PRIOR_HISTORY"] += 1
            continue

        if tuple(candidate["identity"]) != identity(row):

            skipped["CROSS_YEAR_IDENTITY_MISMATCH"] += 1
            continue

        assert candidate["latest_source_year"] < year

        results.append({
            "test_year": year,
            "college_code": key[0],
            "branch_code": key[1],
            "quota": key[2],
            "category": key[3],
            "round": key[4],
            "actual": str(row["_rank"]),
            "predictions": candidate["estimates"],
            "history_years": len(candidate["history"])
        })

    assert len(results) + sum(skipped.values()) == len(rows)

    return results, dict(skipped)

development_results = []
fold_reports = []

print("\n========== DEVELOPMENT BACKTEST ==========")

for target_year in (2023, 2024):

    catalogue, diagnostics = build_catalogue(target_year)

    digest = freeze_catalogue(
        catalogue, target_year
    )

    results, skipped = evaluate(
        catalogue,
        year_records[target_year],
        target_year
    )

    report = {
        "test_year": target_year,
        "test_records": len(year_records[target_year]),
        "evaluated_records": len(results),
        "coverage_pct": round(
            len(results)
            / max(1, len(year_records[target_year]))
            * 100, 4
        ),
        "multi_year_records": sum(
            r["history_years"] > 1 for r in results
        ),
        "skipped": skipped,
        "catalogue_sha256": digest,
        "diagnostics": diagnostics,
        "methods": {
            method: metrics(results, method)
            for method in METHODS
        }
    }

    development_results.extend(results)
    fold_reports.append(report)

    print("FOLD:", json.dumps(report), flush=True)

# Select the forecasting method without reading
# the 2025 outcomes or crosswalk.

development_metrics = {
    method: metrics(development_results, method)
    for method in METHODS
}

if development_results:

    selected = min(
        METHODS,
        key=lambda method: (
            development_metrics[method][
                "mean_absolute_log_error"
            ],
            METHODS.index(method)
        )
    )

else:

    selected = None

save("development-selection.json", {
    "selected_method": selected,
    "selection_metric": "mean_absolute_log_error",
    "selection_years": [2023, 2024],
    "metrics": development_metrics,
    "2025_used_for_selection": False
})

print("SELECTED_METHOD:", selected)

# Freeze 2025 forecasts before loading any
# 2025 cutoff ranks or programme mappings.

catalogue_2025, diagnostics_2025 = build_catalogue(2025)

frozen_hash = freeze_catalogue(
    catalogue_2025, 2025
)

print("\n========== HELD-OUT 2025 EVALUATION ==========")

crosswalk_path = CROSSWALK / "2025-programme-crosswalk.json"

identity_path = REGISTRY / "2025-record-identity-map.jsonl"

for path in (crosswalk_path, identity_path):

    locks[path] = sha(path)

crosswalk = load(crosswalk_path)

assert len(crosswalk) == 1587

assert sum(
    r["records"] for r in crosswalk
) == 55940

proposed = {
    row["programme_id"]: row
    for row in crosswalk
    if row["crosswalk_status"]
        == "EXACT_REFERENCE_MATRIX_CANDIDATE"
    and row["proposed_kea_code"]
    and not row["approved"]
}

assert len(proposed) == 1027

assert sum(
    row["records"] for row in proposed.values()
) == 30618

mapping = {}

with identity_path.open(encoding="utf-8") as f:

    for line in f:

        item = json.loads(line)

        pos = (
            item["slot"],
            str(item["page"]),
            str(item["table"]),
            str(item["row"]),
            str(item["column"])
        )

        assert pos not in mapping

        mapping[pos] = item

assert len(mapping) == 55940

all_2025 = read_year(2025)

assert len(all_2025) == 55940

eligible_2025 = []
heldout_excluded = Counter()

general_count = 0
general_scope_count = 0

for row in all_2025:

    if row["quota"] != "GENERAL":

        heldout_excluded["HK_EXCLUDED"] += 1
        continue

    general_count += 1

    if not scope_allowed(row):

        heldout_excluded["OUT_OF_SCOPE_CANDIDATE"] += 1
        continue

    general_scope_count += 1

    link = mapping.get(
        position(row["_slot"], row)
    )

    assert link is not None

    assert link["source_sha256"] == row["source_sha256"]
    assert link["category"] == row["category"]

    assert Decimal(
        link["closing_rank"]
    ) == row["_rank"]

    programme = proposed.get(
        link["programme_id"]
    )

    if programme is None:

        heldout_excluded["UNRESOLVED_COURSE_CODE"] += 1
        continue

    assert programme["college_code"] == row["college_code"]

    row = dict(row)

    row["branch_code"] = programme["proposed_kea_code"]

    row["_identity_status"] = "UNAPPROVED_MAPPING_CANDIDATE"

    eligible_2025.append(row)

heldout_results, heldout_skipped = evaluate(
    catalogue_2025, eligible_2025, 2025
)

heldout_metrics = {
    method: metrics(heldout_results, method)
    for method in METHODS
}

heldout_report = {
    "test_year": 2025,
    "all_records": len(all_2025),
    "general_records": general_count,
    "general_scope_candidates": general_scope_count,
    "mapping_supported_records": len(eligible_2025),
    "evaluated_records": len(heldout_results),
    "coverage_all_general_pct": round(
        len(heldout_results)
        / max(1, general_count) * 100, 4
    ),
    "coverage_mapping_supported_pct": round(
        len(heldout_results)
        / max(1, len(eligible_2025)) * 100, 4
    ),
    "multi_year_records": sum(
        row["history_years"] > 1
        for row in heldout_results
    ),
    "excluded": dict(heldout_excluded),
    "skipped": heldout_skipped,
    "selected_method": selected,
    "selected_method_metrics": (
        heldout_metrics[selected]
        if selected else None
    ),
    "all_methods": heldout_metrics,
    "training_diagnostics": diagnostics_2025,
    "frozen_catalogue_sha256": frozen_hash
}

save("2025-heldout-evaluation.json", heldout_report)

save("development-folds.json", fold_reports)

with (OUT / "backtest-observations.jsonl").open(
    "x", encoding="utf-8"
) as f:

    for row in development_results + heldout_results:

        f.write(json.dumps(row) + "\n")

assert sha(
    OUT / "frozen-catalogue-2025.json"
) == frozen_hash

unchanged = all(
    sha(path) == digest
    for path, digest in locks.items()
)

assert unchanged

final = {
    "historical_candidate_inventory": 206216,
    "experiment_scope": "GENERAL_ONLY",
    "development_evaluated": len(development_results),
    "selected_method": selected,
    "development_metrics": development_metrics,
    "heldout_2025": heldout_report,
    "historical_exclusions": dict(excluded),
    "future_rank_leakage": False,
    "2025_used_for_selection": False,
    "admission_probability_calibrated": False,
    "source_approval": "PENDING",
    "production_approved": False,
    "original_files_unchanged": unchanged,
    "database_writes": 0,
    "publication": "NONE"
}

save("summary.json", final)

print("\n========== KCET FORECAST BACKTEST SUMMARY ==========")

for key, value in final.items():

    print(
        key.upper() + ":",
        json.dumps(value)
    )

print("REPORT_DIRECTORY:", OUT)

if not selected or not heldout_results:

    print("BACKTEST_VERDICT: INSUFFICIENT_EVIDENCE")

    sys.exit(2)

print("BACKTEST_VERDICT: OFFLINE_EXPERIMENT_COMPLETE")