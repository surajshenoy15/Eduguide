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

REGISTRY = VERIFY / (
    "kcet-course-registry-v1-20261126-190654-454978"
)

CROSSWALK = VERIFY / (
    "kcet-seat-crosswalk-v2-20261126-191038-914814"
)

BACKTEST = VERIFY / (
    "kcet-forecast-backtest-v1-20261126-191308-008210"
)

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = VERIFY / ("kcet-recommendation-preview-v1-" + STAMP)
OUT.mkdir()

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save(name, obj):
    with (OUT / name).open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def normalize(value):
    value = value.casefold().replace("&", " and ")
    value = re.sub(r"\bengg\b", "engineering", value)
    return re.sub(r"[^a-z0-9]", "", value)

def scope_allowed(row):

    if row["scope"] != "ENGINEERING_CANDIDATE":
        return False

    return normalize(row["branch"]) not in {
        "bplan",
        "planning",
        "design",
        "fashiondesign",
        "industrialdesign",
        "communicationdesign",
        "lifestyleandaccessorydesign",
        "bachelorofdesigninteriordesign"
    }

GENERAL = set("""
1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
3AG 3AK 3AR 3BG 3BK 3BR GM GMK GMR
SCG SCK SCR STG STK STR
""".split())

locks = {}

def lock(path, expected=None):

    digest = sha(path)

    if expected is not None:
        assert digest == expected, str(path)

    locks[path] = digest

manifest = load(SOURCE / "candidate-manifest.json")
source_summary = load(SOURCE / "summary.json")

assert source_summary["saved_table_numeric_audit"] == "PASS"
assert source_summary["total_candidate_records"] == 206216
assert len(manifest) == 24

frozen_path = BACKTEST / "frozen-catalogue-2025.json"

lock(
    frozen_path,
    "12a479f42292ef42ad08862447517feaea7204da1c38ac26214a55d97f1f9ea7"
)

frozen = load(frozen_path)

assert len(frozen) == 58314

forecast_index = {}

for row in frozen:

    key = (
        row["college_code"],
        row["branch_code"],
        row["quota"],
        row["category"],
        int(row["round"])
    )

    assert key not in forecast_index
    assert row["target_year"] == 2025

    assert all(
        int(h["year"]) < 2025
        for h in row["history"]
    )

    forecast_index[key] = row

selection_path = BACKTEST / "development-selection.json"
lock(selection_path)

selection = load(selection_path)

assert selection["selected_method"] == "weighted_same_round"
assert selection["2025_used_for_selection"] is False

crosswalk_path = CROSSWALK / "2025-programme-crosswalk.json"
mapping_path = REGISTRY / "2025-record-identity-map.jsonl"

lock(crosswalk_path)
lock(mapping_path)

crosswalk = load(crosswalk_path)

programmes = {
    row["programme_id"]: row
    for row in crosswalk
}

assert len(programmes) == 1587

assert sum(
    r["records"] for r in programmes.values()
) == 55940

supported = {
    r["programme_id"]: r
    for r in crosswalk
    if r["crosswalk_status"]
        == "EXACT_REFERENCE_MATRIX_CANDIDATE"
    and r["proposed_kea_code"]
    and not r["approved"]
}

assert len(supported) == 1027

mapping = {}

with mapping_path.open(encoding="utf-8") as f:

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

print("FROZEN_2025_FORECASTS: PASS")
print("FORECAST_KEYS:", len(forecast_index))
print("PROGRAMME_REGISTRY: PASS")

cohorts = defaultdict(list)
mismatch_samples = defaultdict(list)

preview = []
preview_keys = set()

counts = Counter()

print("\n========== 2025 FORECAST DIAGNOSTICS ==========")

for slot, item in sorted(manifest.items()):

    if not slot.startswith("2025-"):
        continue

    path = Path(item["csv"])

    lock(path, item["sha256"])

    dataset_count = 0

    with path.open(
        encoding="utf-8-sig", newline=""
    ) as f:

        for row in csv.DictReader(f):

            counts["2025_records"] += 1
            dataset_count += 1

            pos = (
                slot,
                str(row["source_page"]),
                str(row["table_index"]),
                str(row["row_index"]),
                str(row["column_index"])
            )

            link = mapping[pos]

            assert link["source_sha256"] == row["source_sha256"]
            assert row["source_sha256"] == item["source_sha256"]
            assert link["category"] == row["category"]

            actual = Decimal(row["closing_rank"])

            assert actual == Decimal(link["closing_rank"])
            assert actual.is_finite()
            assert Decimal(1) <= actual <= Decimal(5000000)

            programme = programmes[link["programme_id"]]

            assert programme["college_code"] == row["college_code"]

            if row["quota"] != "GENERAL":
                counts["hk_excluded"] += 1
                continue

            counts["general_records"] += 1

            if not scope_allowed(row):

                counts["scope_excluded"] += 1
                continue

            counts["engineering_candidates"] += 1

            # Standalone historical lookup:
            # No official branch code is required.

            if row["category"] in GENERAL:

                preview_key = (
                    programme["programme_id"],
                    row["category"],
                    int(row["round"])
                )

                assert preview_key not in preview_keys

                preview_keys.add(preview_key)

                preview.append({
                    "exam": "KCET",
                    "observed_year": 2025,
                    "round": int(row["round"]),
                    "quota": "GENERAL",
                    "category": row["category"],
                    "programme_id": programme["programme_id"],
                    "college_code": row["college_code"],
                    "college": row["college"],
                    "branch": row["branch"],
                    "closing_rank": format(actual, "f"),
                    "official_kea_code": None,
                    "proposed_kea_code": (
                        programme["proposed_kea_code"]
                    ),
                    "source_sha256": row["source_sha256"],
                    "source_page": int(row["source_page"]),
                    "table_index": int(row["table_index"]),
                    "row_index": int(row["row_index"]),
                    "column_index": int(row["column_index"]),
                    "production_approved": False
                })

            else:

                counts["special_category_excluded"] += 1

            # Diagnostic backtest, using forecasts
            # frozen before the 2025 evaluation.

            if programme["programme_id"] not in supported:

                counts["unresolved_mapping"] += 1
                continue

            counts["mapping_supported"] += 1

            key = (
                row["college_code"],
                programme["proposed_kea_code"],
                row["quota"],
                row["category"],
                int(row["round"])
            )

            forecast = forecast_index.get(key)

            if forecast is None:

                counts["no_forecast_key"] += 1
                continue

            same_college = (
                normalize(row["college"])
                == forecast["identity"][0]
            )

            same_branch = (
                normalize(row["branch"])
                == forecast["identity"][1]
            )

            if same_college and same_branch:

                cohort = "STRICT_IDENTITY_MATCH"

            elif same_college:

                cohort = "BRANCH_NAME_MISMATCH"

            elif same_branch:

                cohort = "COLLEGE_NAME_MISMATCH"

            else:

                cohort = "BOTH_NAMES_MISMATCH"

            predicted = Decimal(
                forecast["estimates"]["weighted_same_round"]
            )

            observation = {
                "college_code": row["college_code"],
                "proposed_branch_code": key[1],
                "category": row["category"],
                "round": int(row["round"]),
                "actual": str(actual),
                "predicted": str(predicted),
                "history_years": len(forecast["history"]),
                "cohort": cohort,
                "identity_approved": False
            }

            cohorts[cohort].append(observation)
            cohorts["ALL_CODE_LINKED_DIAGNOSTIC"].append(
                observation
            )

            if cohort != "STRICT_IDENTITY_MATCH":

                examples = mismatch_samples[cohort]

                if len(examples) < 30:

                    sample = {
                        "college_code": row["college_code"],
                        "proposed_branch_code": key[1],
                        "historical_college": forecast["college"],
                        "current_college": row["college"],
                        "historical_branch": forecast["branch"],
                        "current_branch": row["branch"]
                    }

                    if sample not in examples:
                        examples.append(sample)

    assert dataset_count == item["records"]

    print(
        slot,
        "| RECORDS:", dataset_count,
        flush=True
    )

assert counts["2025_records"] == 55940
assert counts["general_records"] == 44412
assert counts["engineering_candidates"] == 44374
assert counts["mapping_supported"] == 24989

assert len(cohorts["STRICT_IDENTITY_MATCH"]) == 23

assert len(
    cohorts["ALL_CODE_LINKED_DIAGNOSTIC"]
) == 21101

def metrics(rows):

    if not rows:
        return {"evaluated": 0}

    absolute = []
    percentage = []
    logarithmic = []
    optimistic = 0

    for row in rows:

        actual = Decimal(row["actual"])
        predicted = Decimal(row["predicted"])

        absolute.append(
            float(abs(predicted - actual))
        )

        percentage.append(
            float(abs(predicted - actual) / actual) * 100
        )

        logarithmic.append(
            abs(math.log(float(predicted / actual)))
        )

        optimistic += int(predicted > actual)

    return {
        "evaluated": len(rows),
        "mae": round(statistics.mean(absolute), 4),
        "median_absolute_percentage_error": round(
            statistics.median(percentage), 4
        ),
        "mean_absolute_log_error": round(
            statistics.mean(logarithmic), 8
        ),
        "optimistic_forecast_pct": round(
            optimistic / len(rows) * 100, 4
        )
    }

diagnostics = {
    name: metrics(rows)
    for name, rows in cohorts.items()
}

save("forecast-identity-diagnostics.json", diagnostics)
save("identity-mismatch-samples.json", dict(mismatch_samples))

for name, values in diagnostics.items():
    print("COHORT:", name, json.dumps(values))

for name, samples in mismatch_samples.items():

    print("\nIDENTITY_MISMATCH:", name)

    for sample in samples[:5]:
        print(json.dumps(sample))

print("\n========== HISTORICAL RECOMMENDATION MODULE ==========")

MODULE = r"""
from decimal import Decimal, InvalidOperation

VERSION = "kcet-historical-preview-v1"

GENERAL_CATEGORIES = frozenset(
    '''
    1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
    3AG 3AK 3AR 3BG 3BK 3BR GM GMK GMR
    SCG SCK SCR STG STK STR
    '''.split()
)

def parse_rank(value):

    if isinstance(value, bool):
        raise ValueError("Invalid rank")

    try:
        rank = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Invalid rank")

    if not rank.is_finite():
        raise ValueError("Invalid rank")

    if not Decimal(1) <= rank <= Decimal(5000000):
        raise ValueError("Rank outside supported range")

    if -rank.normalize().as_tuple().exponent > 6:
        raise ValueError("Unsupported decimal precision")

    return rank


def build_index(records):

    index = {}
    seen = set()

    for row in records:

        if row["exam"] != "KCET":
            raise ValueError("Incorrect examination")

        if row["observed_year"] != 2025:
            raise ValueError("Incorrect historical year")

        if row["quota"] != "GENERAL":
            raise ValueError("Unsupported quota")

        if row["category"] not in GENERAL_CATEGORIES:
            raise ValueError("Unsupported category")

        if type(row["round"]) is not int:
            raise ValueError("Invalid round")

        if row["round"] not in (1, 2, 3):
            raise ValueError("Invalid round")

        if row["production_approved"]:
            raise ValueError("Expected preview data")

        key = (
            row["programme_id"],
            row["category"],
            row["round"]
        )

        if key in seen:
            raise ValueError("Duplicate programme record")

        seen.add(key)

        rank = parse_rank(row["closing_rank"])

        group = (row["category"], row["round"])

        index.setdefault(group, []).append(
            (rank, dict(row))
        )

    return index


def recommend(
    index,
    *,
    rank,
    category,
    round_no,
    branch_search=None,
    limit=40
):

    student_rank = parse_rank(rank)

    category = str(category).strip().upper()

    if category not in GENERAL_CATEGORIES:
        raise ValueError("Unsupported category")

    if type(round_no) is not int or round_no not in (1, 2, 3):
        raise ValueError("Unsupported round")

    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid result limit")

    query = (branch_search or "").strip().casefold()

    matches = []

    for closing_rank, row in index.get(
        (category, round_no), []
    ):

        if query and query not in row["branch"].casefold():
            continue

        within = student_rank <= closing_rank

        distance = abs(
            student_rank - closing_rank
        )

        result = dict(row)

        result.update({
            "student_rank": format(student_rank, "f"),
            "historical_fit": (
                "WITHIN_OBSERVED_CUTOFF"
                if within
                else "ABOVE_OBSERVED_CUTOFF"
            ),
            "rank_difference": format(
                closing_rank - student_rank, "f"
            ),
            "admission_probability": None,
            "eligibility_confirmed": False,
            "seat_availability_confirmed": False,
            "production_approved": False
        })

        matches.append((
            not within,
            distance,
            row["programme_id"],
            result
        ))

    matches.sort(
        key=lambda item: item[:3]
    )

    return {
        "engine_version": VERSION,
        "mode": "HISTORICAL_PREVIEW_ONLY",
        "observed_year": 2025,
        "category": category,
        "round": round_no,
        "total_matches": len(matches),
        "within_observed_cutoff": sum(
            not item[0] for item in matches
        ),
        "results": [
            item[3] for item in matches[:limit]
        ],
        "disclaimer": (
            "Historical cutoff comparison only. "
            "Admission, eligibility and seat availability "
            "are not guaranteed."
        )
    }
"""

# Validate and execute the new module locally
# before creating any backend source file.

namespace = {}

exec(
    compile(MODULE, "kcet_historical_preview.py", "exec"),
    namespace
)

build_index = namespace["build_index"]
recommend = namespace["recommend"]
parse_rank = namespace["parse_rank"]

assert parse_rank("77697.84375") == Decimal("77697.84375")
assert parse_rank("53340.5") == Decimal("53340.5")

index = build_index(preview)

anchors = [
    row for row in preview
    if row["college_code"] == "E001"
    and row["category"] == "GM"
    and row["round"] == 2
    and "civil" in row["branch"].casefold()
    and Decimal(row["closing_rank"]) == Decimal("53340.5")
]

assert len(anchors) == 1

anchor_index = build_index(anchors)

exact = recommend(
    anchor_index,
    rank="53340.5",
    category="GM",
    round_no=2
)

assert exact["results"][0]["historical_fit"] == (
    "WITHIN_OBSERVED_CUTOFF"
)

above = recommend(
    anchor_index,
    rank="53340.500001",
    category="GM",
    round_no=2
)

assert above["results"][0]["historical_fit"] == (
    "ABOVE_OBSERVED_CUTOFF"
)

empty = recommend(
    anchor_index,
    rank=10000,
    category="GM",
    round_no=3
)

assert empty["total_matches"] == 0

assert not recommend(
    anchor_index,
    rank=10000,
    category="SCG",
    round_no=2
)["results"]

for bad in (True, "NaN", "Infinity", "-1", "0", "abc"):

    try:
        parse_rank(bad)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid rank accepted")

try:
    recommend(
        index,
        rank=10000,
        category="GMH",
        round_no=1
    )
except ValueError:
    pass
else:
    raise AssertionError("HK silently accepted")

try:
    build_index(anchors + anchors)
except ValueError:
    pass
else:
    raise AssertionError("Duplicate accepted")

print("DECIMAL_PRECISION_TESTS: PASS")
print("CATEGORY_AND_ROUND_ISOLATION: PASS")
print("DUPLICATE_GUARD: PASS")
print("HK_FALLBACK_BLOCKED: PASS")

import time

simulations = []
max_elapsed_ms = 0.0

for rank in (1000, 5000, 25000, 75000, 150000):

    for category in ("GM", "2AG", "SCG"):

        for round_no in (1, 2, 3):

            start = time.perf_counter()

            result = recommend(
                index,
                rank=rank,
                category=category,
                round_no=round_no
            )

            elapsed = (
                time.perf_counter() - start
            ) * 1000

            max_elapsed_ms = max(
                max_elapsed_ms, elapsed
            )

            assert len(result["results"]) <= 40

            assert all(
                r["category"] == category
                and r["round"] == round_no
                and r["admission_probability"] is None
                and not r["production_approved"]
                for r in result["results"]
            )

            simulations.append({
                "rank": rank,
                "category": category,
                "round": round_no,
                "total_matches": result["total_matches"],
                "within_observed_cutoff": (
                    result["within_observed_cutoff"]
                ),
                "returned": len(result["results"]),
                "elapsed_ms": round(elapsed, 3)
            })

sample = recommend(
    index,
    rank=25000,
    category="GM",
    round_no=1,
    limit=10
)

print("\n========== SAMPLE STUDENT RESULT ==========")

for row in sample["results"]:

    print(
        row["college_code"],
        "|", row["college"],
        "|", row["branch"],
        "| CUTOFF:", row["closing_rank"],
        "|", row["historical_fit"]
    )

save("historical-preview-2025.json", preview)
save("simulated-queries.json", simulations)
save("sample-student-result.json", sample)

# Install the isolated backend module only after
# the offline tests have passed.

module_path = (
    ROOT / "backend/app/features/predictions/"
    "kcet_historical_preview.py"
)

assert module_path.parent.is_dir()

assert all(
    sha(path) == digest
    for path, digest in locks.items()
)

if module_path.exists():

    if module_path.read_text(encoding="utf-8") != MODULE:

        raise RuntimeError(
            "Existing module differs; refusing overwrite"
        )

else:

    with module_path.open("x", encoding="utf-8") as f:
        f.write(MODULE)

final = {
    "selected_forecast_method": "weighted_same_round",
    "strict_2025_evaluated": 23,
    "code_linked_diagnostic_records": 21101,
    "diagnostic_metrics": diagnostics,
    "forecast_validated_for_production": False,
    "historical_preview_records": len(preview),
    "distinct_preview_programmes": len({
        r["programme_id"] for r in preview
    }),
    "preview_groups": len(index),
    "source_counts": dict(counts),
    "simulated_queries": len(simulations),
    "maximum_local_query_ms": round(max_elapsed_ms, 3),
    "offline_unit_tests": "PASS",
    "backend_module": str(module_path),
    "backend_module_sha256": sha(module_path),
    "preview_catalogue_sha256": sha(
        OUT / "historical-preview-2025.json"
    ),
    "historical_sources_unchanged": True,
    "live_api_modified": False,
    "production_approved": False,
    "database_writes": 0,
    "publication": "NONE"
}

save("summary.json", final)

print("\n========== KCET PREVIEW ENGINE SUMMARY ==========")

for key, value in final.items():
    print(key.upper() + ":", json.dumps(value))

print("REPORT_DIRECTORY:", OUT)
print("KCET_HISTORICAL_PREVIEW: PASS")