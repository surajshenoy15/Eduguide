import sys
import csv
import re
import json
import gzip
import math
import runpy
import hashlib
import statistics
import unicodedata

from pathlib import Path
from decimal import Decimal
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
VERIFY = ROOT / "data/verification"

KCET_DIR = VERIFY / (
    "kcet-numeric-final-v1-20261126-190457-752199"
)

COMEDK_INVENTORY = VERIFY / (
    "comedk-consolidated-evidence-audit-v1-"
    "20261126-173322-941926.json"
)

COMEDK_DB_EVIDENCE = VERIFY / (
    "comedk-consolidated-supabase-v1-"
    "20261126-230533-362646.json"
)

COMEDK_SELECTION = VERIFY / (
    "comedk-forecast-backtest-v5-"
    "20261126-181248-154116.json"
)

KCET_SELECTION = VERIFY / (
    "kcet-forecast-backtest-v1-"
    "20261126-191308-008210"
) / "development-selection.json"

INTEGRATION = VERIFY / (
    "admission-2026-api-v1-20261127-205213-879762"
) / "integration-manifest.json"

PRED = ROOT / "backend/app/features/predictions"

BUNDLE = PRED / "admission_2026_preview_data.json.gz"

FORECAST_MODULE = PRED / "historical_forecast.py"

TARGET_YEAR = 2026

locks = {}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load(path):
    return json.loads(
        path.read_text(encoding="utf-8-sig")
    )

def save(name, value):

    path = OUT / name

    with path.open("x", encoding="utf-8") as handle:

        json.dump(
            value, handle,
            indent=2,
            ensure_ascii=True
        )

    return path

def lock(path, expected=None):

    digest = sha(path)

    if expected is not None:

        assert digest == expected, (
            "Checksum mismatch", str(path)
        )

    locks[path] = digest

    return digest

def norm(value):

    value = unicodedata.normalize(
        "NFKC", str(value or "")
    )

    value = value.casefold().replace("&", " and ")

    return " ".join(value.split())

def code(value):
    return str(value or "").strip().upper()

def round_number(value):

    match = re.fullmatch(
        r"(?:Round\s+)?([1-4])",
        str(value).strip(),
        flags=re.I
    )

    assert match, repr(value)

    return int(match.group(1))

def rank_value(value, exam):

    rank = Decimal(str(value))

    assert rank.is_finite()
    assert Decimal(1) <= rank <= Decimal(5000000)

    if exam == "COMEDK":
        assert rank % 1 == 0

    return rank

def scope_allowed(row):

    if row["scope"] != "ENGINEERING_CANDIDATE":
        return False

    label = re.sub(
        r"[^a-z0-9]", "",
        norm(row["branch"])
    )

    return label not in {
        "bplan",
        "planning",
        "design",
        "fashiondesign",
        "industrialdesign",
        "communicationdesign",
        "lifestyleandaccessorydesign",
        "bachelorofdesigninteriordesign"
    }

def programme_identity(row):

    return (
        row["exam"],
        row["college_code"],
        norm(row["college"]),
        norm(row["branch"])
    )

def logical_key(row):

    return (
        *programme_identity(row),
        row["quota"],
        row["category"],
        row["round"]
    )

print("\n========== PRIOR METHOD LOCKS ==========")

for path in (
    COMEDK_INVENTORY,
    COMEDK_DB_EVIDENCE,
    COMEDK_SELECTION,
    KCET_SELECTION,
    FORECAST_MODULE,
    INTEGRATION,
    KCET_DIR / "candidate-manifest.json",
    KCET_DIR / "summary.json"
):

    lock(path)

integration = load(INTEGRATION)

assert integration["source_integration"] == "PASS"
assert integration["runtime_validation"] == "PASS"
assert integration["records"] == 48125
assert integration["production_approved"] is False

comedk_selection = load(COMEDK_SELECTION)
kcet_selection = load(KCET_SELECTION)

assert comedk_selection["provisional_method"] == (
    "last_same_round"
)

assert kcet_selection["selected_method"] == (
    "weighted_same_round"
)

assert kcet_selection["2025_used_for_selection"] is False

db_evidence = load(COMEDK_DB_EVIDENCE)

assert db_evidence["database_equivalence"] == "PASS"
assert db_evidence["verified_records"] == 7437
assert db_evidence["verified_datasets"] == 12

kcet_summary = load(KCET_DIR / "summary.json")

assert kcet_summary["saved_table_numeric_audit"] == "PASS"
assert kcet_summary["total_candidate_records"] == 206216

forecast_function = runpy.run_path(
    str(FORECAST_MODULE)
)["forecast"]

print("COMEDK_SELECTED_METHOD: last_same_round")
print("KCET_SELECTED_METHOD: weighted_same_round")
print("METHOD_RESELECTION: NO")
print("TARGET_YEAR: 2026")

# ==================================================
# 1. Build checksum-locked training inventory
# ==================================================

jobs = []

inventory = load(COMEDK_INVENTORY)

for dataset in inventory["dataset_summaries"]:

    eligible = [
        item for item in dataset["csv_candidates"]
        if item["inventory_eligible"]
        and item["checksum_linked_evidence"]
    ]

    assert eligible

    assert len({
        item["sha256"] for item in eligible
    }) == 1

    item = sorted(
        eligible,
        key=lambda x: x["path"]
    )[0]

    match = re.fullmatch(
        r"COMEDK\s+(20\d{2})\s+Round\s+([1-3])",
        dataset["dataset"],
        flags=re.I
    )

    assert match, dataset["dataset"]

    year, rnd = map(int, match.groups())

    if (year, rnd) == (2023, 3):
        assert item["records"] == 455

    if (year, rnd) == (2024, 3):
        assert item["records"] == 339

    jobs.append({
        "exam": "COMEDK",
        "slot": dataset["dataset"],
        "year": year,
        "round": rnd,
        "quota": "GENERAL",
        "path": ROOT / item["path"],
        "sha256": item["sha256"],
        "records": item["records"]
    })

assert len(jobs) == 12

manifest = load(
    KCET_DIR / "candidate-manifest.json"
)

assert len(manifest) == 24

for slot, item in sorted(manifest.items()):

    match = re.fullmatch(
        r"(20\d{2})-R([1-3])-(GENERAL|HK)",
        slot
    )

    assert match, slot

    year, rnd, quota = match.groups()

    jobs.append({
        "exam": "KCET",
        "slot": slot,
        "year": int(year),
        "round": int(rnd),
        "quota": quota,
        "path": Path(item["csv"]),
        "sha256": item["sha256"],
        "source_sha256": item["source_sha256"],
        "records": item["records"]
    })

assert len(jobs) == 36

for job in jobs:

    assert 2022 <= job["year"] <= 2025

def read_training(job):

    path = job["path"]

    assert sha(path) == job["sha256"], str(path)

    records = []
    exclusions = Counter()
    physical_count = 0

    with path.open(
        encoding="utf-8-sig", newline=""
    ) as handle:

        for raw in csv.DictReader(handle):

            physical_count += 1

            exam = code(raw["exam"])
            year = int(raw["year"])
            rnd = round_number(raw["round"])

            assert exam == job["exam"]
            assert year == job["year"]
            assert rnd == job["round"]

            if exam == "KCET":

                assert raw["quota"] == job["quota"]

                assert raw["source_sha256"] == (
                    job["source_sha256"]
                )

                if not scope_allowed(raw):

                    exclusions["OUT_OF_ENGINEERING_SCOPE"] += 1
                    continue

            category = code(raw["category"])

            if exam == "COMEDK":

                assert category in {"GM", "KKR"}

            row = {
                "exam": exam,
                "year": year,
                "round": rnd,
                "quota": job["quota"],
                "college_code": code(raw["college_code"]),
                "college": raw["college"],
                "branch_code": code(raw["branch_code"]),
                "branch": raw["branch"],
                "category": category,
                "rank": rank_value(
                    raw["closing_rank"], exam
                ),
                "source_slot": job["slot"],
                "csv_sha256": job["sha256"]
            }

            assert row["college_code"]
            assert norm(row["college"])
            assert norm(row["branch"])
            assert category

            records.append(row)

    assert physical_count == job["records"]

    return job, records, exclusions

print("\n========== LOAD TRAINING DATA ==========")
print("PARALLEL_WORKERS: 4")

training = []
inventory_counts = Counter()
training_exclusions = Counter()

with ThreadPoolExecutor(max_workers=4) as pool:

    for job, rows, excluded in pool.map(
        read_training, jobs
    ):

        inventory_counts[job["exam"]] += job["records"]

        locks[job["path"]] = job["sha256"]

        training.extend(rows)

        training_exclusions.update(excluded)

        print(
            "TRAINING_SOURCE:", job["exam"],
            "|", job["slot"],
            "| TOTAL:", job["records"],
            "| ELIGIBLE:", len(rows),
            flush=True
        )

assert inventory_counts["COMEDK"] == 7437
assert inventory_counts["KCET"] == 206216

assert all(
    row["year"] < TARGET_YEAR
    for row in training
)

print("TRAINING_INVENTORY:", dict(inventory_counts))
print("TRAINING_ELIGIBLE:", len(training))
print("TRAINING_EXCLUSIONS:", dict(training_exclusions))

# ==================================================
# 2. Conservative programme identity policy
# ==================================================

annual_codes = defaultdict(set)
kcet_codes = defaultdict(set)

grouped = defaultdict(
    lambda: defaultdict(list)
)

for row in training:

    identity = programme_identity(row)

    if row["branch_code"]:

        annual_codes[
            (row["year"], *identity)
        ].add(row["branch_code"])

        if row["exam"] == "KCET":

            kcet_codes[identity].add(
                row["branch_code"]
            )

    grouped[
        logical_key(row)
    ][row["year"]].append(row)

catalogue = {}
rejected = {}
catalogue_rejections = Counter()

def weighted_history(history, target_year):

    assert history

    years = [year for year, _ in history]

    assert max(years) < target_year
    assert len(years) == len(set(years))

    weights = [
        Decimal("0.65") ** (
            target_year - year - 1
        )
        for year, _ in history
    ]

    return (
        sum(
            rank * weight
            for (_, rank), weight
            in zip(history, weights)
        ) / sum(weights)
    )

print("\n========== BUILD FROZEN FORECASTS ==========")

for key, years in grouped.items():

    identity = key[:4]
    exam = key[0]

    reason = None

    if any(
        len(rows) != 1 for rows in years.values()
    ):

        reason = "DUPLICATE_TRAINING_YEAR_KEY"

    elif any(
        len(annual_codes[(year, *identity)]) > 1
        for year in years
    ):

        reason = "AMBIGUOUS_ANNUAL_BRANCH_IDENTITY"

    elif (
        exam == "KCET"
        and len(kcet_codes[identity]) > 1
    ):

        reason = "CONFLICTING_HISTORICAL_KCET_CODES"

    if reason:

        rejected[key] = reason
        catalogue_rejections[reason] += 1
        continue

    observations = [
        years[year][0]
        for year in sorted(years)
    ]

    history = [
        (row["year"], row["rank"])
        for row in observations
    ]

    assert max(year for year, _ in history) <= 2025

    if exam == "COMEDK":

        calculated = forecast_function(
            history, TARGET_YEAR
        )

        prediction = Decimal(str(
            calculated["last_same_round"]
        ))

        assert prediction == history[-1][1]

        method = "last_same_round"

    else:

        prediction = weighted_history(
            history, TARGET_YEAR
        )

        method = "weighted_same_round"

    assert prediction > 0

    catalogue[key] = {
        "key": list(key),
        "method": method,
        "predicted_rank": str(prediction),
        "latest_same_round_baseline": str(
            history[-1][1]
        ),
        "history_year_count": len(history),
        "latest_training_year": history[-1][0],
        "history": [
            {
                "year": row["year"],
                "rank": str(row["rank"]),
                "college": row["college"],
                "branch": row["branch"],
                "original_branch_code": row["branch_code"],
                "source_slot": row["source_slot"],
                "csv_sha256": row["csv_sha256"]
            }
            for row in observations
        ],
        "identity_policy": (
            "FULL_LABEL_AND_COLLEGE_CODE_CANDIDATE"
        ),
        "official_identity_approved": False,
        "production_approved": False,
        "admission_probability": None
    }

frozen_path = save(
    "frozen-forecast-catalogue-2026.json",
    {
        "target_year": TARGET_YEAR,
        "training_years": [2022, 2023, 2024, 2025],
        "methods_locked": True,
        "forecasts": [
            catalogue[key]
            for key in sorted(catalogue)
        ],
        "rejected_training_keys": dict(
            catalogue_rejections
        ),
        "production_approved": False
    }
)

frozen_hash = sha(frozen_path)

print("FROZEN_FORECAST_KEYS:", len(catalogue))
print("TRAINING_KEY_REJECTIONS:", dict(catalogue_rejections))
print("FROZEN_CATALOGUE_SHA256:", frozen_hash)
print("2026_TARGET_RANKS_LOADED: NO")
print("FORECAST_CATALOGUE_FROZEN: PASS")

# ==================================================
# 3. Load 2026 evaluation targets only after freeze
# ==================================================

print("\n========== LOAD 2026 HOLDOUT ==========")

bundle_hash = lock(
    BUNDLE, integration["bundle_sha256"]
)

bundle = json.loads(
    gzip.decompress(BUNDLE.read_bytes())
)

assert bundle["observed_year"] == 2026
assert bundle["production_approved"] is False

assert len(bundle["records"]) == 48125
assert len(bundle["sources"]) == 8

targets = defaultdict(list)
target_counts = Counter()

for row in bundle["records"]:

    assert row["observed_year"] == 2026
    assert row["production_approved"] is False

    row["college_code"] = code(row["college_code"])
    row["branch_code"] = code(row["branch_code"])
    row["category"] = code(row["category"])

    row["actual_rank"] = rank_value(
        row["closing_rank"], row["exam"]
    )

    target_counts[row["source_slot"]] += 1

    targets[logical_key(row)].append(row)

assert sum(target_counts.values()) == 48125

for slot, count in target_counts.items():

    assert count == bundle["sources"][slot]["records"]

print("HOLDOUT_RECORDS:", sum(target_counts.values()))
print("HOLDOUT_DATASETS:", len(target_counts))
print("HOLDOUT_BUNDLE_SHA256:", bundle_hash)

# ==================================================
# 4. Fixed-method evaluation
# ==================================================

def evaluation_status(row):

    if row["exam"] == "COMEDK":

        if row["round"] == 4:

            return "ROUND_4_NO_HISTORICAL_EQUIVALENT"

        if row["round"] == 3:

            return "ROUND_3_CHANGED_STAGE_DIAGNOSTIC"

        return "COMEDK_SAME_ROUND_CANDIDATE"

    if row["document_stage"] == "PROVISIONAL":

        return (
            "KCET_HK_PROVISIONAL_DIAGNOSTIC"
            if row["quota"] == "HK"
            else "KCET_GENERAL_PROVISIONAL_DIAGNOSTIC"
        )

    return (
        "KCET_HK_FINALITY_UNCONFIRMED"
        if row["quota"] == "HK"
        else "KCET_GENERAL_FINALITY_UNCONFIRMED"
    )

def new_group():

    return {
        "targets": 0,
        "evaluated": [],
        "skipped": Counter()
    }

groups = defaultdict(new_group)
observations = []
skips = []

for key, rows in targets.items():

    for row in rows:

        cohort = evaluation_status(row)

        group_names = [
            "ALL_TARGETS",
            "COHORT:" + cohort,
            "DATASET:" + row["source_slot"],
            "CATEGORY:" + row["source_slot"]
                + ":" + row["category"]
        ]

        for name in group_names:
            groups[name]["targets"] += 1

        reason = None

        candidate = catalogue.get(key)

        if len(rows) != 1:

            reason = "AMBIGUOUS_TARGET_KEY"

        elif (
            row["exam"] == "COMEDK"
            and row["round"] == 4
        ):

            reason = "NEW_ROUND_NO_SAME_ROUND_HISTORY"

        elif (
            row["exam"] == "KCET"
            and re.match(
                r"^S[1-4]", row["category"]
            )
        ):

            reason = "NEW_RESERVATION_CATEGORY"

        elif key in rejected:

            reason = rejected[key]

        elif candidate is None:

            reason = "NO_STRICT_MATCHED_PRIOR_HISTORY"

        if reason:

            for name in group_names:

                groups[name]["skipped"][reason] += 1

            skips.append({
                "key": list(key),
                "source_slot": row["source_slot"],
                "source_page": row["source_page"],
                "reason": reason
            })

            continue

        assert candidate["latest_training_year"] < 2026

        actual = row["actual_rank"]

        predicted = Decimal(
            candidate["predicted_rank"]
        )

        baseline = Decimal(
            candidate["latest_same_round_baseline"]
        )

        error = abs(predicted - actual)

        observation = {
            "key": list(key),
            "exam": row["exam"],
            "quota": row["quota"],
            "round": row["round"],
            "category": row["category"],
            "college": row["college"],
            "branch": row["branch"],
            "target_branch_code": row["branch_code"],
            "method": candidate["method"],
            "actual_rank": str(actual),
            "predicted_rank": str(predicted),
            "latest_same_round_baseline": str(baseline),
            "absolute_error": float(error),
            "absolute_percentage_error": float(
                error / actual * 100
            ),
            "absolute_log_error": abs(
                math.log(float(predicted / actual))
            ),
            "optimistic": predicted > actual,
            "baseline_absolute_percentage_error": float(
                abs(baseline - actual) / actual * 100
            ),
            "baseline_absolute_log_error": abs(
                math.log(float(baseline / actual))
            ),
            "history_year_count": (
                candidate["history_year_count"]
            ),
            "latest_training_year": (
                candidate["latest_training_year"]
            ),
            "evaluation_cohort": cohort,
            "document_stage": row["document_stage"],
            "source_slot": row["source_slot"],
            "source_page": row["source_page"],
            "source_sha256": bundle["sources"][
                row["source_slot"]
            ]["source_sha256"],
            "identity_approved": False,
            "production_approved": False
        }

        observations.append(observation)

        for name in group_names:

            groups[name]["evaluated"].append(
                observation
            )

assert len(observations) + len(skips) == 48125

def metrics(rows):

    if not rows:
        return None

    return {
        "records": len(rows),
        "mean_absolute_error": round(
            statistics.mean(
                r["absolute_error"]
                for r in rows
            ), 6
        ),
        "median_absolute_percentage_error": round(
            statistics.median(
                r["absolute_percentage_error"]
                for r in rows
            ), 6
        ),
        "mean_absolute_log_error": round(
            statistics.mean(
                r["absolute_log_error"]
                for r in rows
            ), 9
        ),
        "optimistic_forecast_pct": round(
            100 * statistics.mean(
                r["optimistic"] for r in rows
            ), 4
        ),
        "within_10_percent_pct": round(
            100 * statistics.mean(
                r["absolute_percentage_error"] <= 10
                for r in rows
            ), 4
        ),
        "within_20_percent_pct": round(
            100 * statistics.mean(
                r["absolute_percentage_error"] <= 20
                for r in rows
            ), 4
        ),
        "baseline_median_absolute_percentage_error": round(
            statistics.median(
                r["baseline_absolute_percentage_error"]
                for r in rows
            ), 6
        ),
        "baseline_mean_absolute_log_error": round(
            statistics.mean(
                r["baseline_absolute_log_error"]
                for r in rows
            ), 9
        )
    }

reports = {}

print("\n========== EVALUATION RESULTS ==========")

for name, group in sorted(groups.items()):

    rows = group["evaluated"]

    total = group["targets"]

    assert len(rows) + sum(
        group["skipped"].values()
    ) == total

    report = {
        "target_records": total,
        "evaluated_records": len(rows),
        "coverage_pct": round(
            100 * len(rows) / total, 4
        ),
        "skipped": dict(group["skipped"]),
        "metrics": metrics(rows),
        "single_year_metrics": metrics([
            r for r in rows
            if r["history_year_count"] == 1
        ]),
        "multi_year_metrics": metrics([
            r for r in rows
            if r["history_year_count"] >= 2
        ]),
        "latest_2025_metrics": metrics([
            r for r in rows
            if r["latest_training_year"] == 2025
        ])
    }

    reports[name] = report

    if not name.startswith("CATEGORY:"):

        print(
            name + ":",
            json.dumps(report),
            flush=True
        )

# ==================================================
# 5. Persist evidence
# ==================================================

save("evaluation-by-cohort.json", reports)

with (
    OUT / "forecast-observations-2026.jsonl"
).open("x", encoding="utf-8") as handle:

    for row in observations:

        handle.write(
            json.dumps(row) + "\n"
        )

with (
    OUT / "skipped-targets-2026.jsonl"
).open("x", encoding="utf-8") as handle:

    for row in skips:

        handle.write(
            json.dumps(row) + "\n"
        )

assert sha(frozen_path) == frozen_hash

assert all(
    sha(path) == expected
    for path, expected in locks.items()
)

assert all(
    row["latest_training_year"] <= 2025
    for row in observations
)

assert all(
    row["round"] != 4
    for row in observations
    if row["exam"] == "COMEDK"
)

assert not any(
    re.match(r"^S[1-4]", row["category"])
    for row in observations
    if row["exam"] == "KCET"
)

save("input-checksums.json", {
    str(path): digest
    for path, digest in locks.items()
})

evaluated_counts = Counter(
    row["exam"]
    for row in observations
)

comparable_comedk = [
    row for row in observations
    if row["evaluation_cohort"] == (
        "COMEDK_SAME_ROUND_CANDIDATE"
    )
]

diagnostic_kcet = [
    row for row in observations
    if row["exam"] == "KCET"
]

verdict = (
    "OFFLINE_EVALUATION_COMPLETE"
    if comparable_comedk and diagnostic_kcet
    else "INSUFFICIENT_MATCHED_EVIDENCE"
)

final = {
    "target_year": 2026,
    "training_inventory": dict(inventory_counts),
    "training_eligible_records": len(training),
    "frozen_forecast_keys": len(catalogue),
    "frozen_catalogue_sha256": frozen_hash,
    "holdout_records": 48125,
    "evaluated_records": len(observations),
    "skipped_records": len(skips),
    "evaluated_by_exam": dict(evaluated_counts),
    "skip_reasons": dict(Counter(
        r["reason"] for r in skips
    )),
    "comedk_same_round_metrics": metrics(
        comparable_comedk
    ),
    "kcet_diagnostic_metrics": metrics(
        diagnostic_kcet
    ),
    "missing_2026_sources": bundle["missing_sources"],
    "method_reselection": False,
    "training_years": [2022, 2023, 2024, 2025],
    "target_rank_leakage": False,
    "identity_policy": (
        "STRICT_FULL_LABEL_CANDIDATE_MATCH"
    ),
    "official_identity_approval": "PENDING",
    "round_comparability_approval": "PENDING",
    "kcet_source_finality": "UNCONFIRMED_OR_PROVISIONAL",
    "production_forecast_approval": False,
    "admission_probability_calibrated": False,
    "original_inputs_unchanged": True,
    "database_connection": "NONE",
    "database_writes": 0,
    "publication": "NONE",
    "verdict": verdict
}

save("summary.json", final)

print("\n========== 2026 FORECAST EVALUATION SUMMARY ==========")

for key, value in final.items():

    print(
        key.upper() + ":",
        json.dumps(value),
        flush=True
    )

print("EVIDENCE_DIRECTORY:", OUT)

print("FORECAST_EVALUATION_EXECUTION: PASS")
