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

# ==================================================
# CROSS-YEAR PROGRAMME IDENTITY INVENTORY
# ==================================================

from collections import Counter

# ==================================================
# CONSERVATIVE IDENTITY NORMALIZATION EXPERIMENT
# ==================================================

import unicodedata

def lexical_key(value):

    value = unicodedata.normalize(
        "NFKC", str(value)
    ).casefold()

    value = value.replace("&", " and ")

    return "".join(
        char for char in value
        if char.isalnum()
    )


def college_parts(value):

    parts = re.split(
        r"[,;\-\u2013\u2014]",
        value,
        maxsplit=1
    )

    core = lexical_key(parts[0])

    suffix = (
        lexical_key(parts[1])
        if len(parts) > 1 else ""
    )

    return core, suffix


college_inventory = defaultdict(
    lambda: defaultdict(set)
)

core_owners = defaultdict(set)

for row in records:

    college_code = row["key"][0]

    college_inventory[college_code][
        row["college"]
    ].add(row["year"])

    core, suffix = college_parts(
        row["college"]
    )

    core_owners[core].add(college_code)


college_aliases = {}
college_review = []

for college_code, names in sorted(
    college_inventory.items()
):

    cores = {
        college_parts(name)[0]
        for name in names
    }

    annual_suffixes = defaultdict(set)

    for name, years in names.items():

        core, suffix = college_parts(name)

        if suffix:

            for year in years:

                annual_suffixes[year].add(
                    suffix
                )

    conflicting_suffixes = any(
        len(values) > 1
        for values in annual_suffixes.values()
    )

    bare_name_exists = any(
        not college_parts(name)[1]
        for name in names
    )

    candidate_core = (
        next(iter(cores))
        if len(cores) == 1 else None
    )

    eligible = (
        candidate_core is not None
        and len(candidate_core) >= 12
        and len(core_owners[candidate_core]) == 1
        and not conflicting_suffixes
        and bare_name_exists
    )

    for name, years in sorted(names.items()):

        canonical = (
            candidate_core
            if eligible
            else lexical_key(name)
        )

        college_aliases[
            (college_code, name)
        ] = canonical

        college_review.append({
            "college_code": college_code,
            "original_name": name,
            "years": sorted(years),
            "candidate_identity": canonical,
            "rule": (
                "SHARED_CORE_ADDRESS_VARIANT"
                if eligible
                else "FULL_NAME_LEXICAL_ONLY"
            ),
            "authoritative_approval": False,
        })


# ==================================================
# BRANCH NORMALIZATION
#
# Normalize punctuation only.
# Preserve all specialization words.
# Never merge different branch codes.
# ==================================================

branch_variants = defaultdict(set)

for row in records:

    branch_variants[
        row["key"][1]
    ].add(row["branch"])

branch_review = []

for branch_code, names in sorted(
    branch_variants.items()
):

    for name in sorted(names):

        branch_review.append({
            "branch_code": branch_code,
            "original_name": name,
            "candidate_identity": lexical_key(name),
            "rule": "FULL_NAME_LEXICAL_ONLY",
            "authoritative_approval": False,
        })


# Preserve original names in memory and produce
# the normalized identities for offline testing.

changed_college_rows = 0
changed_branch_rows = 0
address_variant_rows = 0

for row in records:

    row["original_college"] = row["college"]
    row["original_branch"] = row["branch"]

    college_code = row["key"][0]

    new_college = college_aliases[
        (college_code, row["college"])
    ]

    new_branch = lexical_key(
        row["branch"]
    )

    if new_college != row["college"]:
        changed_college_rows += 1

    if new_branch != row["branch"]:
        changed_branch_rows += 1

    if new_college != lexical_key(
        row["college"]
    ):
        address_variant_rows += 1

    row["college"] = new_college
    row["branch"] = new_branch


crosswalk_path = VERIFY / (
    "comedk-identity-crosswalk-v4-"
    + STAMP + ".json"
)

crosswalk_summary = {
    "college_codes": len(college_inventory),
    "college_name_variants": len(college_review),
    "branch_codes": len(branch_variants),
    "branch_name_variants": len(branch_review),
    "college_rows_normalized": changed_college_rows,
    "branch_rows_normalized": changed_branch_rows,
    "address_variant_rows": address_variant_rows,
    "different_code_merges": 0,
    "approved_aliases": 0,
    "policy": "EXPLORATORY_ONLY",
}

with crosswalk_path.open(
    "x", encoding="utf-8"
) as f:

    json.dump({
        "summary": crosswalk_summary,
        "college_candidates": college_review,
        "branch_candidates": branch_review,
        "final_verdict": "NEEDS_REVIEW"
    }, f, indent=2, ensure_ascii=True)

print("\n========== IDENTITY CROSSWALK V4 ==========")

print(
    "CROSSWALK_SUMMARY:",
    json.dumps(crosswalk_summary)
)

print("CROSSWALK_JSON:", crosswalk_path)
print("CROSSWALK_SHA256:", sha(crosswalk_path))

identity_groups = defaultdict(list)
name_groups = defaultdict(set)
identity_rows = Counter()

for row in records:

    college_code, branch_code, category = row["key"]

    programme = (college_code, branch_code)

    identity_groups[programme].append(row)

    name_groups[
        (row["college"], row["branch"])
    ].add(programme)

    identity_rows[
        (
            row["year"],
            college_code,
            branch_code,
            row["college"],
            row["branch"],
        )
    ] += 1

identity_path = VERIFY / (
    "comedk-programme-identity-v4-" + STAMP + ".csv"
)

conflict_path = VERIFY / (
    "comedk-programme-identity-conflicts-v4-" + STAMP + ".json"
)

with identity_path.open(
    "x", encoding="utf-8-sig", newline=""
) as f:

    writer = csv.writer(f)

    writer.writerow([
        "year",
        "college_code",
        "branch_code",
        "college_name_normalized",
        "branch_name_normalized",
        "records"
    ])

    for key, count in sorted(identity_rows.items()):
        writer.writerow([*key, count])

conflicts = []

for programme, history in sorted(identity_groups.items()):

    variants = defaultdict(
        lambda: {"years": set(), "records": 0}
    )

    for row in history:

        name = (row["college"], row["branch"])

        variants[name]["years"].add(row["year"])
        variants[name]["records"] += 1

    if len(variants) <= 1:
        continue

    conflicts.append({
        "college_code": programme[0],
        "branch_code": programme[1],
        "records": len(history),
        "variants": [
            {
                "college": name[0],
                "branch": name[1],
                "years": sorted(info["years"]),
                "records": info["records"],
            }
            for name, info in sorted(variants.items())
        ],
        "status": "MANUAL_IDENTITY_REVIEW"
    })

different_code_candidates = []

for names, programmes in sorted(name_groups.items()):

    if len(programmes) <= 1:
        continue

    different_code_candidates.append({
        "college_name": names[0],
        "branch_name": names[1],
        "programme_codes": [
            list(key) for key in sorted(programmes)
        ],
        "status": "CANDIDATE_ONLY_NOT_MERGED"
    })

# Identify records whose names differ within the
# same programme and year. Do not silently reconcile.

annual_groups = defaultdict(set)

for row in records:

    annual_groups[
        (row["year"], *row["key"][:2])
    ].add((row["college"], row["branch"]))

annual_conflicts = [
    {
        "year": key[0],
        "college_code": key[1],
        "branch_code": key[2],
        "variants": sorted(names)
    }
    for key, names in sorted(annual_groups.items())
    if len(names) > 1
]

ambiguous_annual_keys = {
    (item["year"], item["college_code"], item["branch_code"])
    for item in annual_conflicts
}

identity_summary = {
    "unique_programme_codes": len(identity_groups),
    "same_code_name_conflicts": len(conflicts),
    "same_name_different_code_candidates": len(
        different_code_candidates
    ),
    "within_year_identity_conflicts": len(annual_conflicts),
    "automatic_merges": 0,
    "identity_inventory_csv": str(identity_path),
    "identity_inventory_sha256": sha(identity_path),
}

with conflict_path.open("x", encoding="utf-8") as f:

    json.dump({
        "summary": identity_summary,
        "same_code_name_conflicts": conflicts,
        "same_name_different_code_candidates":
            different_code_candidates,
        "within_year_identity_conflicts": annual_conflicts,
        "approved_aliases": [],
        "final_verdict": "NEEDS_REVIEW"
    }, f, indent=2)

print("\n========== PROGRAMME IDENTITY AUDIT ==========")

print(
    "IDENTITY_SUMMARY:",
    json.dumps(identity_summary)
)

for conflict in sorted(
    conflicts,
    key=lambda x: -x["records"]
)[:15]:

    print(
        "IDENTITY_CONFLICT_SAMPLE:",
        json.dumps(conflict, ensure_ascii=True)
    )

print("IDENTITY_CONFLICT_REPORT:", conflict_path)
print("IDENTITY_INVENTORY_CSV:", identity_path)

METHODS = [
    "current_latest_any_round",
    "last_same_round",
    "historical_median",
    "recency_weighted",
]

evidence = []

coverage = {}

for test_year in (2023, 2024, 2025):

    training = [
        row for row in records
        if row["year"] < test_year
    ]

    testing = [
        row for row in records
        if row["year"] == test_year
    ]

    index = defaultdict(list)

    for row in training:

        index[row["key"]].append(row)

    covered = 0
    multi_year = 0
    skipped_identity = 0
    skipped_history = 0

    for target in testing:

        previous = index.get(target["key"], [])

        if not previous:

            skipped_history += 1
            continue

        # Retain individually matching historical observations.
        # Do not merge conflicting names or programme codes.

        compatible = [
            row for row in previous
            if row["college"] == target["college"]
            and row["branch"] == target["branch"]
            and (
                row["year"], *row["key"][:2]
            ) not in ambiguous_annual_keys
        ]

        if not compatible or (
            target["year"], *target["key"][:2]
        ) in ambiguous_annual_keys:

            skipped_identity += 1
            continue

        same_round = [
            row for row in compatible
            if row["round"] == target["round"]
        ]

        if not same_round:

            skipped_history += 1
            continue

        estimates = forecast(
            [
                (row["year"], row["rank"])
                for row in same_round
            ],
            test_year
        )

        current = max(
            compatible,
            key=lambda row: (
                row["year"], row["round"]
            )
        )

        actual = target["rank"]

        covered += 1

        if estimates["observation_count"] >= 2:
            multi_year += 1

        predictions = {
            "current_latest_any_round": current["rank"],
            "last_same_round": estimates["last_same_round"],
            "historical_median": estimates["historical_median"],
            "recency_weighted": estimates["recency_weighted"],
        }

        for method, predicted in predictions.items():

            evidence.append({
                "test_year": test_year,
                "round": target["round"],
                "college_code": target["key"][0],
                "branch_code": target["key"][1],
                "category": target["key"][2],
                "method": method,
                "history_years": estimates["observation_count"],
                "actual_rank": actual,
                "forecast_rank": predicted,
                "absolute_error": abs(predicted - actual),
                "absolute_percentage_error": (
                    abs(predicted - actual) / actual * 100
                ),
                "absolute_log_error": abs(
                    math.log(predicted / actual)
                ),
                "optimistic_cutoff": predicted > actual,
            })

    coverage[str(test_year)] = {
        "training_records": len(training),
        "test_records": len(testing),
        "paired_evaluation_records": covered,
        "multi_year_records": multi_year,
        "skipped_identity_conflict": skipped_identity,
        "skipped_missing_history": skipped_history,
        "coverage_percentage": round(
            100 * covered / len(testing), 2
        ),
    }

    print(
        "YEAR_COVERAGE:", test_year,
        json.dumps(coverage[str(test_year)])
    )

# ==================================================
# 4. MEASURE ACCURACY AND OPTIMISM
# ==================================================

def metrics(rows):

    if not rows:
        return None

    return {
        "evaluations": len(rows),
        "mae_rank": round(mean(
            r["absolute_error"] for r in rows
        ), 2),
        "median_absolute_percentage_error": round(
            median(
                r["absolute_percentage_error"]
                for r in rows
            ), 3
        ),
        "mean_absolute_log_error": round(
            mean(
                r["absolute_log_error"]
                for r in rows
            ), 6
        ),
        "optimistic_cutoff_rate": round(
            100 * mean(
                r["optimistic_cutoff"] for r in rows
            ), 2
        ),
    }

overall = {}
multi_year_only = {}
year_results = {}

for method in METHODS:

    selected = [
        row for row in evidence
        if row["method"] == method
    ]

    overall[method] = metrics(selected)

    multi_year_only[method] = metrics([
        row for row in selected
        if row["history_years"] >= 2
    ])

    year_results[method] = {}

    for year in (2023, 2024, 2025):

        year_results[method][str(year)] = metrics([
            row for row in selected
            if row["test_year"] == year
        ])

    print(
        "METHOD:", method,
        "| OVERALL:", json.dumps(overall[method]),
        "| MULTI_YEAR:",
        json.dumps(multi_year_only[method])
    )

# Compare methods on identical held-out records only.

valid = {
    method: result
    for method, result in multi_year_only.items()
    if result is not None
}

best = min(
    valid,
    key=lambda method:
        valid[method]["mean_absolute_log_error"]
) if valid else None

for filename, digest in locks.items():

    if sha(filename) != digest:
        raise RuntimeError(
            "Locked file changed: " + str(filename)
        )

csv_path = VERIFY / (
    "comedk-forecast-backtest-v4-" + STAMP + ".csv"
)

if evidence:

    with csv_path.open(
        "x", encoding="utf-8-sig", newline=""
    ) as f:

        writer = csv.DictWriter(
            f, fieldnames=list(evidence[0])
        )

        writer.writeheader()
        writer.writerows(evidence)

summary = {
    "backtest_version": 4, "crosswalk_summary": crosswalk_summary, "crosswalk_json": str(crosswalk_path), "identity_audit": identity_summary, "identity_conflict_report": str(conflict_path), "engine_version": module["ENGINE_VERSION"],
    "input_records": len(records),
    "coverage": coverage,
    "overall_metrics": overall,
    "multi_year_only": multi_year_only,
    "year_results": year_results,
    "lowest_multi_year_log_error_method": best,
    "unit_tests": "PASS",
    "source_immutability": "PASS",
    "cross_year_identity_review": "PENDING", "identity_policy": "Exploratory same-code lexical and shared-core normalization; no approved aliases; ambiguous annual identities excluded",
    "authoritative_source_approval": "PENDING",
    "admission_probability_calibration": "NOT_PERFORMED",
    "live_prediction_service_modified": False,
    "database_connection": "NONE",
    "database_writes": 0,
    "publication": "NONE",
    "final_verdict": "OFFLINE_EVALUATION_ONLY",
    "evidence_csv": str(csv_path) if evidence else None,
}

summary_path = VERIFY / (
    "comedk-forecast-backtest-v4-" + STAMP + ".json"
)

with summary_path.open("x", encoding="utf-8") as f:
    json.dump(summary, f, indent=2)

print("\n========== FORECAST BACKTEST SUMMARY ==========")

print("INPUT_RECORDS:", len(records))
print("PAIRED_FORECAST_EVALUATIONS:", len(evidence))
print("LOWEST_MULTI_YEAR_LOG_ERROR_METHOD:", best)
print("FORECAST_UNIT_TESTS: PASS")
print("SOURCE_IMMUTABILITY: PASS")
print("LIVE_PREDICTION_SERVICE_MODIFIED: NO")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: OFFLINE_EVALUATION_ONLY")
print("SUMMARY_JSON:", summary_path)

if evidence:
    print("EVIDENCE_CSV:", csv_path)