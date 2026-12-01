import sys
import csv
import re
import json
import hashlib

from pathlib import Path
from decimal import Decimal
from collections import Counter, defaultdict
from datetime import datetime, timezone

import pdfplumber

root = Path(sys.argv[1])
verify = root / "data/verification"

source = verify / "kcet-physical-v3-20261126-185333-984191"
reconcile = verify / "kcet-reconciliation-v1-20261126-190151-106499"

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

out = verify / ("kcet-exception-repair-v1-" + stamp)
out.mkdir()

def load(path):
    return json.loads(
        path.read_text(encoding="utf-8")
    )

def save(name, obj):
    with (out / name).open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def write_csv(path, rows, fields):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

def position(row):
    return tuple(
        int(row[k]) for k in (
            "source_page", "table_index",
            "row_index", "column_index"
        )
    )

def compact(name):
    # Whitespace-only normalization.
    # Preserve punctuation and specialization words.
    return re.sub(r"\s+", "", name.casefold())

def scale(rank):
    return max(
        0, -Decimal(rank).normalize().as_tuple().exponent
    )

summary = load(source / "summary.json")
manifest = load(source / "source-manifest.json")

exceptions = load(
    reconcile / "extraction-exceptions.json"
)

assert len(exceptions) == 121

groups = defaultdict(list)

for issue in exceptions:
    groups[issue["slot"]].append(issue)

locks = {}
records = {}
repaired = []
remaining = []
structural = []
candidate_manifest = {}

print("\n========== TARGETED DECIMAL REPAIR ==========")

for dataset in summary["results"]:

    slot = dataset["slot"]
    path = Path(dataset["csv"])
    raw_path = source / (slot + "-raw-tables.jsonl")
    pdf_path = Path(manifest[slot]["path"])

    assert sha(path) == dataset["csv_sha256"]
    assert sha(raw_path) == dataset["raw_tables_sha256"]
    assert sha(pdf_path) == manifest[slot]["sha256"]

    for p in (path, raw_path, pdf_path):
        locks[p] = sha(p)

    rows = read_csv(path)

    original_count = len(rows)

    assert original_count == dataset["records"]

    tables = {}

    if groups[slot]:

        with raw_path.open(encoding="utf-8") as f:
            for line in f:
                item = json.loads(line)
                tables[
                    (item["page"], item["table"])
                ] = item

    by_row = defaultdict(list)
    existing_positions = set()

    for row in rows:

        pos = position(row)

        assert pos not in existing_positions

        existing_positions.add(pos)
        by_row[pos[:3]].append(row)

    added = []

    for issue in groups[slot]:

        if issue["reason"] != "INVALID_RANK_CELL":

            structural.append(issue)
            continue

        try:

            page = int(issue["page"])
            table = int(issue["table"])
            rn = int(issue["row"])

            matrix = tables[(page, table)]["matrix"]

            raw = issue["raw"]

            if not isinstance(raw, str):
                raise ValueError("Missing raw rank")

            raw = raw.strip()

            # Only repair a decimal split by whitespace.
            # Do not join arbitrary integers or text.

            if not re.fullmatch(
                r"\d+\.\s*\d+(?:\s+\d+)*",
                raw
            ):
                raise ValueError(
                    "Not a wrapped decimal"
                )

            if not re.search(r"\s", raw):
                raise ValueError(
                    "No wrapping to repair"
                )

            text = re.sub(r"\s+", "", raw)
            rank = Decimal(text)

            if not Decimal(1) <= rank <= Decimal(5000000):
                raise ValueError("Rank outside range")

            siblings = by_row.get(
                (page, table, rn), []
            )

            if not siblings:
                raise ValueError(
                    "No independently located sibling cells"
                )

            identity = {
                (
                    r["college_code"],
                    r["college"],
                    r["branch_code"],
                    r["branch"],
                    r["raw_course"]
                )
                for r in siblings
            }

            if len(identity) != 1:
                raise ValueError(
                    "Conflicting course identity"
                )

            matching_columns = {
                col
                for header in matrix[:rn - 1]
                for col, value in enumerate(header)
                if col > 0
                and (value or "").strip().upper()
                    == issue["category"]
            }

            if len(matching_columns) != 1:
                raise ValueError(
                    "Category column ambiguous"
                )

            col = next(iter(matching_columns))

            if matrix[rn - 1][col] != issue["raw"]:
                raise ValueError("Raw cell mismatch")

            if matrix[rn - 1][0] != siblings[0]["raw_course"]:
                raise ValueError("Course cell mismatch")

            pos = (page, table, rn, col)

            if pos in existing_positions:
                raise ValueError(
                    "Physical cell already exists"
                )

            row = dict(siblings[0])

            row.update({
                "category": issue["category"],
                "closing_rank": format(rank, "f"),
                "column_index": str(col),
                "raw_rank": issue["raw"]
            })

            added.append(row)
            existing_positions.add(pos)

            repaired.append({
                "slot": slot,
                "page": page,
                "table": table,
                "row": rn,
                "column": col,
                "category": issue["category"],
                "raw": issue["raw"],
                "repaired_rank": format(rank, "f"),
                "decimal_scale": scale(rank)
            })

        except Exception as exc:

            remaining.append({
                **issue,
                "repair_error": str(exc)
            })

    combined = rows + added

    keys = [
        (
            r["college_code"],
            r["branch_code"] or compact(r["branch"]),
            r["category"]
        )
        for r in combined
    ]

    duplicate_keys = sum(
        count > 1
        for count in Counter(keys).values()
    )

    # Preserve every record even if an identity
    # conflict emerges after normalization.

    records[slot] = combined

    if added:

        destination = out / (slot + ".csv")

        write_csv(
            destination,
            combined,
            list(rows[0])
        )

    else:

        destination = path

    candidate_manifest[slot] = {
        "csv": str(destination),
        "sha256": sha(destination),
        "original_records": original_count,
        "added_records": len(added),
        "records": len(combined),
        "normalized_duplicate_keys": duplicate_keys,
        "source_sha256": manifest[slot]["sha256"],
        "approved": False
    }

    if groups[slot]:

        print(
            slot,
            "| ORIGINAL:", original_count,
            "| REPAIRED:", len(added),
            "| TOTAL:", len(combined),
            "| NORMALIZED_DUPLICATES:", duplicate_keys
        )

save("repaired-decimal-cells.json", repaired)
save("unresolved-decimal-cells.json", remaining)
save("candidate-manifest.json", candidate_manifest)

print("\n========== STRUCTURAL EXCEPTIONS ==========")

diagnostics = []

for slot in sorted({
    issue["slot"] for issue in structural
}):

    issues = [
        i for i in structural
        if i["slot"] == slot
    ]

    with pdfplumber.open(
        manifest[slot]["path"]
    ) as pdf:

        for page_no in sorted({
            i["page"] for i in issues
        }):

            page = pdf.pages[page_no - 1]

            text = page.extract_text(
                x_tolerance=1,
                y_tolerance=2
            ) or ""

            previous_text = ""

            if page_no > 1:

                previous_page = pdf.pages[page_no - 2]

                previous_text = (
                    previous_page.extract_text() or ""
                )

                previous_page.close()

            record = {
                "slot": slot,
                "page": page_no,
                "issues": [
                    i for i in issues
                    if i["page"] == page_no
                ],
                "page_text": text,
                "previous_page_tail": previous_text[-1800:]
            }

            diagnostics.append(record)

            print(
                "\nSLOT:", slot,
                "| PAGE:", page_no
            )

            print(
                "REASONS:",
                [i["reason"] for i in record["issues"]]
            )

            print("PAGE_START:", text[:1000])
            print("PAGE_END:", text[-300:])

            page.close()

save("structural-exceptions.json", diagnostics)

print("\n========== COURSE IDENTITY GROUPING ==========")

groups_2025 = defaultdict(Counter)
historical_codes = defaultdict(set)
historical_names = defaultdict(set)

for slot, rows in records.items():

    for row in rows:

        name = row["branch"]
        key = compact(name)

        if slot.startswith("2025"):

            groups_2025[key][name] += 1

        else:

            if row["branch_code"]:

                historical_codes[key].add(
                    row["branch_code"]
                )

                historical_names[
                    row["branch_code"]
                ].add(name)

course_groups = []

for key, variants in sorted(groups_2025.items()):

    codes = sorted(historical_codes.get(key, set()))

    course_groups.append({
        "normalized_key": key,
        "variants": dict(variants),
        "records": sum(variants.values()),
        "historical_code_candidates": codes,
        "approved": False
    })

    if len(variants) > 1:

        print(
            "WRAPPED_NAME_GROUP:",
            " | ".join(sorted(variants))
        )

save("2025-course-name-groups.json", course_groups)

save("historical-course-code-reference.json", {
    code: sorted(names)
    for code, names in sorted(historical_names.items())
})

all_rows = [
    row
    for rows in records.values()
    for row in rows
]

max_scale = max(
    scale(row["closing_rank"])
    for row in all_rows
)

unchanged = all(
    sha(path) == digest
    for path, digest in locks.items()
)

assert len(repaired) + len(remaining) == 113
assert len(structural) == 8

assert len(all_rows) == 205518 + len(repaired)
assert unchanged

final = {
    "original_candidate_records": 205518,
    "repaired_decimal_cells": len(repaired),
    "unresolved_decimal_cells": len(remaining),
    "structural_exceptions": len(structural),
    "updated_candidate_records": len(all_rows),
    "maximum_decimal_scale": max_scale,
    "fractional_ranks": sum(
        Decimal(r["closing_rank"]) % 1 != 0
        for r in all_rows
    ),
    "original_distinct_2025_labels": len({
        row["branch"]
        for slot, rows in records.items()
        if slot.startswith("2025")
        for row in rows
    }),
    "normalized_2025_course_groups": len(course_groups),
    "historical_code_candidates": sum(
        len(g["historical_code_candidates"]) == 1
        for g in course_groups
    ),
    "original_sources_unchanged": unchanged,
    "database_writes": 0,
    "production_approved": False,
    "publication": "NONE"
}

save("summary.json", final)

print("\n========== KCET EXCEPTION REPAIR SUMMARY ==========")

for key, value in final.items():
    print(key.upper() + ":", value)

print("REPORT_DIRECTORY:", out)