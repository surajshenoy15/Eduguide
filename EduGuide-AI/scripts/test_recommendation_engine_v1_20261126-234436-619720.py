import sys
import json
import hashlib
import runpy

from pathlib import Path
from datetime import datetime, timezone
from time import perf_counter

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data" / "verification"

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

module_path = ROOT / (
    "backend/app/features/predictions/recommendation_engine.py"
)

service_path = ROOT / (
    "backend/app/features/predictions/service.py"
)

summary_path = VERIFY / (
    "comedk-forecast-backtest-v5-20261126-181248-154116.json"
)

catalogue_path = VERIFY / (
    "comedk-forecast-catalogue-v5-20261126-181248-154116.json"
)

locks = {
    path: sha(path)
    for path in (
        module_path,
        service_path,
        summary_path,
        catalogue_path,
    )
}

assert locks[service_path] == (
    "987e1c303658d262d872e0588f9f27e2"
    "b7073faa5d77e9b4cbddd6f8fa66b669"
)

module = runpy.run_path(str(module_path))

recommend = module["recommend"]
classify = module["classify"]

summary = json.loads(
    summary_path.read_text(encoding="utf-8-sig")
)

catalogue = json.loads(
    catalogue_path.read_text(encoding="utf-8-sig")
)

assert summary["backtest_version"] == 5
assert summary["input_records"] == 7437
assert summary["provisional_method"] == "last_same_round"
assert summary["publication"] == "NONE"

# Verify the frozen catalogue hashes against
# the original V5 per-year evidence.

EXPECTED = {
    2023: (
        1408,
        "07c5b439b00aa7bbbc5ff906fb9d19de5"
        "cee623dab4e04cc8d9ace7ad549ea89"
    ),
    2024: (
        2449,
        "aaa8fa2057a7c831e7cf09b39a8907d33"
        "5fc532b5bad8669ca7e7078f89187aa"
    ),
    2025: (
        2815,
        "ec4919dafdeba2699e9b76b30b01eadb9"
        "444adbb5699afd5222e40cd2f502d20"
    ),
}

key_fields = (
    "college_code",
    "branch_code",
    "category",
    "round",
)

for year, (count, expected_sha) in EXPECTED.items():

    items = []

    for row in catalogue:

        if row["test_year"] != year:
            continue

        key = [row[name] for name in key_fields]

        payload = {
            k: v for k, v in row.items()
            if k not in (*key_fields, "test_year")
        }

        items.append([key, payload])

    items.sort(key=lambda item: item[0])

    digest = hashlib.sha256(
        json.dumps(
            items, sort_keys=True
        ).encode("utf-8")
    ).hexdigest()

    assert len(items) == count
    assert digest == expected_sha
    assert digest == summary["folds"][str(year)][
        "forecast_catalogue_sha256"
    ]

    print("FROZEN_CATALOGUE_CHECK:", year, "PASS")

assert len(catalogue) == 6672

# ==================================================
# UNIT TESTS
# ==================================================

assert classify(8000, [8000, 12000]) == (
    "within_lower_estimate"
)

assert classify(10000, [8000, 12000]) == (
    "within_estimated_range"
)

assert classify(12001, [8000, 12000]) == (
    "above_estimated_range"
)

assert classify(10000, None) == "limited_evidence"

sample = {
    "test_year": 2025,
    "college_code": "TEST001",
    "branch_code": "CSE",
    "category": "GM",
    "round": 1,
    "source_years": [2023, 2024],
    "history_years": 2,
    "predictions": {
        "last_same_round": 10000
    },
    "interval": [8000, 12000],
    "interval_sample_size": 100,
}

args = {
    "rank": 9000,
    "category": "GM",
    "target_year": 2025,
    "target_round": 1,
}

result = recommend([sample], **args)

assert result["total_candidates"] == 1

assert result["recommendations"][0][
    "classification"
] == "within_estimated_range"

assert result["recommendations"][0][
    "admission_probability"
] is None

assert not result["production_approved"]

assert recommend(
    [sample],
    **{**args, "category": "KKR"}
)["total_candidates"] == 0

assert recommend(
    [sample],
    **{**args, "target_round": 2}
)["total_candidates"] == 0

assert recommend(
    [sample],
    **args,
    preferred_branches=["ECE"]
)["total_candidates"] == 0

for bad in (0, -1, float("nan"), float("inf")):

    try:
        recommend([sample], **{**args, "rank": bad})
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid rank accepted")

for invalid in (
    [sample, sample],
    [{**sample, "source_years": [2024, 2025]}],
    [{**sample, "interval": [12000, 8000]}],
    [{**sample, "interval_sample_size": 10}],
):

    try:
        recommend(invalid, **args)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid forecast accepted")

print("RECOMMENDATION_UNIT_TESTS: PASS")
print("NO_CATEGORY_OR_ROUND_FALLBACK: PASS")
print("FUTURE_YEAR_LEAKAGE_GUARD: PASS")
print("DUPLICATE_PROGRAMME_GUARD: PASS")

# ==================================================
# REAL HISTORICAL CATALOGUE SMOKE TESTS
# ==================================================

cases = []
example = None

for category in ("GM", "KKR"):

    for rnd in (1, 2, 3):

        for rank in (1000, 10000, 25000, 50000, 100000):

            start = perf_counter()

            result = recommend(
                catalogue,
                rank=rank,
                category=category,
                target_year=2025,
                target_round=rnd,
                limit=40,
            )

            elapsed = round(
                (perf_counter() - start) * 1000,
                3
            )

            items = result["recommendations"]

            assert len(items) <= 40

            assert all(
                r["category"] == category
                and r["round"] == rnd
                and max(r["source_years"]) < 2025
                and r["admission_probability"] is None
                for r in items
            )

            case = {
                "rank": rank,
                "category": category,
                "round": rnd,
                "total_candidates": result["total_candidates"],
                "returned": len(items),
                "classification_counts":
                    result["classification_counts"],
                "local_compute_ms": elapsed,
            }

            cases.append(case)

            print("STUDENT_CASE:", json.dumps(case))

            if category == "GM" and rnd == 1 and rank == 25000:
                example = result

assert len(cases) == 30

assert any(
    case["returned"] > 0 for case in cases
)

for path, digest in locks.items():

    if sha(path) != digest:
        raise RuntimeError(
            "Locked source modified: " + str(path)
        )

output = VERIFY / (
    "recommendation-engine-v1-" + stamp + ".json"
)

report = {
    "version": module["VERSION"],
    "frozen_catalogue_checks": "PASS",
    "unit_tests": "PASS",
    "student_cases_tested": len(cases),
    "max_local_compute_ms": max(
        case["local_compute_ms"] for case in cases
    ),
    "cases": cases,
    "example_report": example,
    "source_immutability": "PASS",
    "live_service_modified": False,
    "database_connection": "NONE",
    "database_writes": 0,
    "publication": "NONE",
    "production_approved": False,
    "final_verdict": "OFFLINE_PREVIEW_ONLY",
}

with output.open("x", encoding="utf-8") as f:
    json.dump(report, f, indent=2)

print("\n========== RECOMMENDATION ENGINE SUMMARY ==========")
print("STUDENT_CASES_TESTED:", len(cases))
print("MAX_LOCAL_COMPUTE_MS:", report["max_local_compute_ms"])
print("RECOMMENDATION_UNIT_TESTS: PASS")
print("FROZEN_CATALOGUE_CHECKS: PASS")
print("LIVE_SERVICE_MODIFIED: NO")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: OFFLINE_PREVIEW_ONLY")
print("SUMMARY_JSON:", output)