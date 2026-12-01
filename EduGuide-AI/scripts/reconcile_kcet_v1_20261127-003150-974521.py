import sys
import re
import csv
import json
import hashlib

from pathlib import Path
from decimal import Decimal
from datetime import datetime, timezone
from collections import Counter, defaultdict

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data/verification"

SOURCE = VERIFY / (
    "kcet-physical-v3-20261126-185333-984191"
)

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = VERIFY / ("kcet-reconciliation-v1-" + STAMP)
OUT.mkdir()

def sha(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()

def load(path):
    return json.loads(
        Path(path).read_text(encoding="utf-8")
    )

def save(name, data):
    with (OUT / name).open(
        "x", encoding="utf-8"
    ) as f:
        json.dump(data, f, indent=2, ensure_ascii=True)

def read_csv(path):
    with Path(path).open(
        encoding="utf-8-sig", newline=""
    ) as f:
        return list(csv.DictReader(f))

def normal(text):
    return " ".join(
        re.findall(
            r"[a-z0-9]+",
            (text or "").casefold()
        )
    )

summary = load(SOURCE / "summary.json")
manifest = load(SOURCE / "source-manifest.json")

assert summary["datasets_completed"] == 24
assert summary["candidate_records"] == 205518
assert len(manifest) == 24

records = {}
exceptions = []
transfer_failures = []
raw_audit = []
locks = {}

print("\n========== PHYSICAL CELL RECONCILIATION ==========")

for dataset in summary["results"]:

    slot = dataset["slot"]

    csv_path = Path(dataset["csv"])
    raw_path = SOURCE / (slot + "-raw-tables.jsonl")
    review_path = SOURCE / (slot + "-review.json")
    pdf_path = Path(manifest[slot]["path"])

    assert sha(csv_path) == dataset["csv_sha256"]
    assert sha(raw_path) == dataset["raw_tables_sha256"]
    assert sha(pdf_path) == manifest[slot]["sha256"]

    for path in (
        csv_path, raw_path, review_path, pdf_path
    ):
        locks[path] = sha(path)

    rows = read_csv(csv_path)
    records[slot] = rows

    assert len(rows) == dataset["records"]

    tables = {}

    with raw_path.open(encoding="utf-8") as f:

        for line in f:

            obj = json.loads(line)

            key = (
                obj["page"], obj["table"]
            )

            assert key not in tables
            tables[key] = obj["matrix"]

    positions = set()
    failures = 0

    for row in rows:

        try:

            page = int(row["source_page"])
            table = int(row["table_index"])
            rn = int(row["row_index"])
            col = int(row["column_index"])

            key = (page, table, rn, col)

            if key in positions:
                raise ValueError("Duplicate physical position")

            positions.add(key)

            matrix = tables[(page, table)]

            raw_rank = matrix[rn - 1][col]
            raw_course = matrix[rn - 1][0]

            assert raw_rank == row["raw_rank"]
            assert raw_course == row["raw_course"]

            # Locate the category header physically
            # preceding this row.

            headers = [
                header
                for header in matrix[:rn - 1]
                if len(header) > col
                and (header[col] or "").strip().upper()
                    == row["category"]
            ]

            assert headers, "Category header mismatch"

            # Preserve decimal precision, including
            # decimal line wrapping inside one cell.

            text = raw_rank.strip()

            text = re.sub(
                r"(?<=\.)\s+(?=\d)", "", text
            )

            text = re.sub(
                r"(?<=\d)\s+(?=\.)", "", text
            )

            assert re.fullmatch(
                r"\d+(?:\.\d+)?", text
            )

            assert Decimal(text) == Decimal(
                row["closing_rank"]
            )

            assert row["source_sha256"] == (
                manifest[slot]["sha256"]
            )

        except Exception as exc:

            failures += 1

            transfer_failures.append({
                "slot": slot,
                "row": row,
                "error": repr(exc)
            })

    review = load(review_path)

    for issue in review["issues"]:

        exceptions.append({
            "slot": slot,
            **issue
        })

    raw_audit.append({
        "slot": slot,
        "records": len(rows),
        "raw_tables": len(tables),
        "cell_transfer_failures": failures,
        "review_issues": len(review["issues"])
    })

    print(
        slot,
        "| RECORDS:", len(rows),
        "| CELL_ERRORS:", failures,
        "| REVIEW:", len(review["issues"]),
        flush=True
    )

assert sum(
    len(rows) for rows in records.values()
) == 205518

save("raw-cell-audit.json", raw_audit)
save("cell-transfer-failures.json", transfer_failures)
save("extraction-exceptions.json", exceptions)

print("\n========== REMAINING EXCEPTIONS ==========")

issue_counts = Counter(
    item["reason"] for item in exceptions
)

print("ISSUES_BY_REASON:", dict(issue_counts))

patterns = Counter(
    (
        item["reason"],
        repr(item.get("raw"))
    )
    for item in exceptions
)

for (reason, raw), count in patterns.most_common(30):

    print(
        "ISSUE:", reason,
        "| RAW:", raw,
        "| COUNT:", count
    )

print("\n========== BRANCH IDENTITY CROSSWALK ==========")

# Earlier official PDF codes are reference evidence,
# not permission to invent new official 2025 codes.

by_name = defaultdict(set)
by_college_name = defaultdict(set)
code_names = defaultdict(set)
observed = defaultdict(Counter)

for slot, rows in records.items():

    if slot.startswith("2025"):
        continue

    for row in rows:

        code = row["branch_code"].upper()
        name = normal(row["branch"])
        college = row["college_code"]

        if not code or not name:
            continue

        by_name[name].add(code)
        by_college_name[(college, name)].add(code)
        code_names[code].add(row["branch"])

for slot, rows in records.items():

    if not slot.startswith("2025"):
        continue

    for row in rows:

        observed[row["branch"]][
            row["college_code"]
        ] += 1

crosswalk = []

for name, colleges in sorted(observed.items()):

    normalized = normal(name)

    global_codes = sorted(
        by_name.get(normalized, set())
    )

    local_codes = set()

    for college in colleges:

        local_codes.update(
            by_college_name.get(
                (college, normalized), set()
            )
        )

    if len(global_codes) == 1:

        status = "EXACT_NAME_CANDIDATE"
        candidate = global_codes[0]

    elif len(global_codes) > 1:

        status = "CONFLICTING_HISTORICAL_CODES"
        candidate = None

    else:

        status = "MANUAL_CROSSWALK_REQUIRED"
        candidate = None

    crosswalk.append({
        "course_2025": name,
        "normalized_name": normalized,
        "records": sum(colleges.values()),
        "colleges": len(colleges),
        "exact_global_codes": global_codes,
        "exact_same_college_codes": sorted(local_codes),
        "proposed_historical_code": candidate,
        "status": status,
        "approved": False
    })

    print(
        "COURSE:", name,
        "| RECORDS:", sum(colleges.values()),
        "| CODE:", candidate or "-",
        "|", status
    )

save("2025-branch-crosswalk-candidates.json", crosswalk)

save(
    "historical-official-branch-names.json",
    {
        code: sorted(names)
        for code, names in sorted(code_names.items())
    }
)

print("\n========== LEGACY CSV RECONCILIATION ==========")

legacy_root = ROOT / "data/historical"

comparisons = []

def key(row):
    return (
        row["college_code"].strip().upper(),
        row["branch_code"].strip().upper(),
        row["category"].strip().upper()
    )

for year in range(2022, 2026):

    for round_no in (1, 2, 3):

        paths = [
            p for p in legacy_root.rglob("*.csv")
            if re.fullmatch(
                rf"KCET[_ -]+{year}[_ -]+"
                rf"Round[_ -]*{round_no}",
                p.stem,
                re.I
            )
        ]

        dataset = f"{year}-R{round_no}"

        if len(paths) != 1:

            comparisons.append({
                "dataset": dataset,
                "status": "LEGACY_FILE_UNRESOLVED",
                "matches": [str(p) for p in paths]
            })

            print(dataset, "| LEGACY_FILE_UNRESOLVED")
            continue

        path = paths[0]

        locks[path] = sha(path)

        legacy = read_csv(path)

        candidates = (
            records[dataset + "-GENERAL"]
            + records[dataset + "-HK"]
        )

        result = {
            "dataset": dataset,
            "legacy_file": str(path),
            "legacy_records": len(legacy),
            "physical_candidates": len(candidates)
        }

        if year == 2025:

            result["status"] = (
                "BRANCH_CROSSWALK_REQUIRED"
            )

            comparisons.append(result)

            print(
                dataset,
                "| LEGACY:", len(legacy),
                "| PHYSICAL:", len(candidates),
                "| CROSSWALK_REQUIRED"
            )

            continue

        try:

            old = defaultdict(list)
            new = defaultdict(list)

            for row in legacy:

                old[key(row)].append(
                    Decimal(row["closing_rank"])
                )

            # Only compare categories represented
            # in the legacy dataset.

            categories = {
                k[2] for k in old
            }

            for row in candidates:

                k = key(row)

                if k[2] in categories:

                    new[k].append(
                        Decimal(row["closing_rank"])
                    )

            common = set(old) & set(new)

            matched = 0
            rank_conflicts = []

            for k in sorted(common):

                if sorted(old[k]) == sorted(new[k]):

                    matched += 1

                else:

                    rank_conflicts.append({
                        "key": k,
                        "legacy": [
                            str(v) for v in old[k]
                        ],
                        "physical": [
                            str(v) for v in new[k]
                        ]
                    })

            result.update({
                "status": "COMPARED",
                "legacy_categories": sorted(categories),
                "matching_keys_and_ranks": matched,
                "rank_conflicts": len(rank_conflicts),
                "legacy_only_keys": len(
                    set(old) - set(new)
                ),
                "physical_only_keys": len(
                    set(new) - set(old)
                )
            })

            save(
                dataset + "-legacy-differences.json",
                {
                    "rank_conflicts": rank_conflicts,
                    "legacy_only_keys": sorted(
                        set(old) - set(new)
                    ),
                    "physical_only_keys": sorted(
                        set(new) - set(old)
                    )
                }
            )

        except Exception as exc:

            result["status"] = "LEGACY_SCHEMA_REVIEW"
            result["error"] = repr(exc)

        comparisons.append(result)

        print(json.dumps(result))

save("legacy-comparison-summary.json", comparisons)

unchanged = all(
    path.exists() and sha(path) == digest
    for path, digest in locks.items()
)

crosswalk_counts = Counter(
    row["status"] for row in crosswalk
)

crosswalk_record_counts = Counter()

for row in crosswalk:

    crosswalk_record_counts[
        row["status"]
    ] += row["records"]

final = {
    "datasets": len(records),
    "candidate_records": 205518,
    "physical_cell_transfer_failures": len(
        transfer_failures
    ),
    "remaining_extraction_issues": len(exceptions),
    "issues_by_reason": dict(issue_counts),
    "distinct_2025_course_labels": len(crosswalk),
    "crosswalk_counts": dict(crosswalk_counts),
    "crosswalk_record_counts": dict(
        crosswalk_record_counts
    ),
    "maximum_decimal_scale": (
        summary["maximum_decimal_scale"]
    ),
    "legacy_datasets_compared": sum(
        r["status"] == "COMPARED"
        for r in comparisons
    ),
    "locked_files_unchanged": unchanged,
    "full_pdf_extraction_repeated": False,
    "database_writes": 0,
    "publication": "NONE",
    "production_approved": False
}

save("summary.json", final)

print("\n========== KCET RECONCILIATION SUMMARY ==========")

for name, value in final.items():
    print(name.upper() + ":", value)

print("REPORT_DIRECTORY:", OUT)

assert unchanged

if transfer_failures:
    sys.exit(1)