import sys
import re
import csv
import json
import hashlib

from pathlib import Path
from decimal import Decimal
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = Path(sys.argv[1])
VERIFY = ROOT / "data/verification"

V3 = VERIFY / "kcet-physical-v3-20261126-185333-984191"
REPAIR = VERIFY / "kcet-exception-repair-v1-20261126-190317-837471"

STAMP = datetime.now(timezone.utc).strftime(
    "%Y%m%d-%H%M%S-%f"
)

OUT = VERIFY / ("kcet-numeric-final-v1-" + STAMP)
OUT.mkdir()

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def save(name, value):
    with (OUT / name).open("x", encoding="utf-8") as f:
        json.dump(value, f, indent=2, ensure_ascii=True)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def norm(value):
    return " ".join((value or "").split())

def compact(value):
    return re.sub(r"\s+", "", value.casefold())

def position(row):
    return tuple(
        int(row[k]) for k in (
            "source_page", "table_index",
            "row_index", "column_index"
        )
    )

def parse_rank(raw):

    text = (raw or "").strip()

    if text in ("-", "--", "\u2013", "\u2014"):
        return None

    if re.fullmatch(
        r"\d+\s*\.\s*\d+(?:\s+\d+)*",
        text
    ):
        text = re.sub(r"\s+", "", text)

    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        raise ValueError("Invalid rank: " + repr(raw))

    value = Decimal(text)

    if not Decimal(1) <= value <= Decimal(5000000):
        raise ValueError("Rank outside permitted range")

    return value

GENERAL = set("""
1G 1K 1R 2AG 2AK 2AR 2BG 2BK 2BR
3AG 3AK 3AR 3BG 3BK 3BR GM GMK GMR
SCG SCK SCR STG STK STR
""".split())

HK = set("""
1H 1KH 1RH 2AH 2AKH 2ARH 2BH 2BKH 2BRH
3AH 3AKH 3ARH 3BH 3BKH 3BRH GMH GMKH GMRH
SCH SCKH SCRH STH STKH STRH
""".split())

def find_header(matrix, quota):

    base = HK if quota == "HK" else GENERAL

    allowed = base | (
        {"GMPH"} if quota == "HK"
        else {"GMP", "NRI", "OPN", "OTH"}
    )

    matches = []

    for index, row in enumerate(matrix):

        codes = [norm(c).upper() for c in row[1:]]

        if (
            base.issubset(codes)
            and set(codes).issubset(allowed)
            and len(codes) == len(set(codes))
        ):
            matches.append((index, codes))

    if len(matches) != 1:
        raise ValueError("Table header not unique")

    return matches[0]

assert parse_rank("77697.84\n375") == Decimal("77697.84375")
assert parse_rank("117924.7\n5") == Decimal("117924.75")
assert parse_rank("248135.\n5") == Decimal("248135.5")
assert parse_rank("--") is None

print("DECIMAL_PARSER: PASS")

source_manifest = load(V3 / "source-manifest.json")
v3_summary = load(V3 / "summary.json")
manifest = load(REPAIR / "candidate-manifest.json")

unresolved = load(REPAIR / "unresolved-decimal-cells.json")
structural = load(REPAIR / "structural-exceptions.json")

assert len(manifest) == 24
assert len(unresolved) == 1

v3_results = {
    row["slot"]: row
    for row in v3_summary["results"]
}

# Establish the four known page-break cases.
# Never apply unrestricted college-header carry-forward.

expected = {
    "2025-R2-GENERAL": (85, 86),
    "2025-R2-HK": (83, 84),
    "2025-R3-GENERAL": (85, 86),
    "2025-R3-HK": (83, 84)
}

diagnostics = {
    (row["slot"], row["page"]): row
    for row in structural
}

continuations = {}

for slot, (heading_page, table_page) in expected.items():

    heading = diagnostics[(slot, heading_page)]
    continuation = diagnostics[(slot, table_page)]

    lines = [
        line.strip()
        for line in heading["page_text"].splitlines()
        if line.strip()
    ]

    assert len(lines) == 2
    assert lines[0].startswith("College: E237 ")
    assert lines[1].startswith("Generated on:")
    assert "PRESIDENCY" in lines[0].upper()

    assert continuation["page_text"].lstrip().startswith(
        "Course Name"
    )

    assert not re.search(
        r"College:\s*E\d+",
        continuation["page_text"],
        re.I
    )

    issues = [
        issue for issue in continuation["issues"]
        if issue["reason"] == "COLLEGE_HEADER_UNRESOLVED"
    ]

    assert len(issues) == 1

    table_no = int(issues[0]["table"])

    continuations[(slot, table_page, table_no)] = {
        "college_code": "E237",
        "college": lines[0].split("E237", 1)[1].strip(),
        "heading_page": heading_page
    }

print("PRESIDENCY_PAGE_BREAK_CASES:", len(continuations))

locks = {}
all_results = {}
recovered = []
errors = []
audit = []
total = 0
fractional = 0
maximum_scale = 0

for slot, item in sorted(manifest.items()):

    csv_path = Path(item["csv"])
    pdf_path = Path(source_manifest[slot]["path"])
    raw_path = V3 / (slot + "-raw-tables.jsonl")

    assert sha(csv_path) == item["sha256"]
    assert sha(pdf_path) == source_manifest[slot]["sha256"]

    assert sha(raw_path) == (
        v3_results[slot]["raw_tables_sha256"]
    )

    for path in (csv_path, pdf_path, raw_path):
        locks[path] = sha(path)

    with csv_path.open(
        encoding="utf-8-sig", newline=""
    ) as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == item["records"]

    existing = {
        position(row): row for row in rows
    }

    assert len(existing) == len(rows)

    table_records = defaultdict(list)

    for pos, row in existing.items():
        table_records[pos[:2]].append(row)

    year, round_name, quota = slot.split("-")

    missing_decimal = unresolved[0]

    expected_positions = set()
    additions = []
    dataset_errors = []
    numeric_cells = 0

    def flag(reason, **details):

        dataset_errors.append({
            "slot": slot,
            "reason": reason,
            **details
        })

    with raw_path.open(encoding="utf-8") as f:

        for line in f:

            obj = json.loads(line)

            page = obj["page"]
            table = obj["table"]
            matrix = obj["matrix"]

            continuation = continuations.get(
                (slot, page, table)
            )

            try:

                header_index, categories = find_header(
                    matrix, quota
                )

            except ValueError as exc:

                flag(
                    "TABLE_HEADER_REVIEW",
                    page=page,
                    table=table,
                    error=str(exc)
                )

                continue

            known_rows = table_records[(page, table)]

            identities = {
                (r["college_code"], r["college"])
                for r in known_rows
            }

            for rn, cells in enumerate(
                matrix[header_index + 1:],
                header_index + 2
            ):

                if not any(norm(c) for c in cells):
                    continue

                if len(cells) != len(categories) + 1:

                    flag(
                        "ROW_WIDTH_MISMATCH",
                        page=page,
                        table=table,
                        row=rn
                    )

                    continue

                for col, category in enumerate(
                    categories, 1
                ):

                    raw = cells[col]
                    pos = (page, table, rn, col)

                    try:

                        value = parse_rank(raw)

                    except ValueError:

                        flag(
                            "UNRESOLVED_RANK",
                            position=pos,
                            category=category,
                            raw=raw
                        )

                        continue

                    if value is None:
                        continue

                    numeric_cells += 1
                    expected_positions.add(pos)

                    if pos in existing:

                        row = existing[pos]

                        if (
                            Decimal(row["closing_rank"]) != value
                            or row["category"] != category
                            or row["raw_rank"] != raw
                            or row["raw_course"] != cells[0]
                            or row["source_sha256"]
                                != item["source_sha256"]
                        ):

                            flag(
                                "CELL_CONTENT_MISMATCH",
                                position=pos
                            )

                        continue

                    is_decimal_exception = (
                        slot == missing_decimal["slot"]
                        and page == missing_decimal["page"]
                        and table == missing_decimal["table"]
                        and rn == missing_decimal["row"]
                        and category == missing_decimal["category"]
                        and raw == missing_decimal["raw"]
                    )

                    if not continuation and not is_decimal_exception:

                        flag(
                            "UNEXPECTED_MISSING_CELL",
                            position=pos,
                            category=category,
                            raw=raw
                        )

                        continue

                    if continuation:

                        college_code = continuation["college_code"]
                        college = continuation["college"]

                        recovery_type = "VERIFIED_PAGE_BREAK"

                    elif len(identities) == 1:

                        college_code, college = next(
                            iter(identities)
                        )

                        recovery_type = "WRAPPED_DECIMAL"

                    else:

                        flag(
                            "COLLEGE_IDENTITY_UNRESOLVED",
                            position=pos,
                            raw=raw
                        )

                        continue

                    branch = norm(cells[0])

                    if year != "2025" or not branch:

                        flag(
                            "COURSE_IDENTITY_UNRESOLVED",
                            position=pos
                        )

                        continue

                    row = {
                        "exam": "KCET",
                        "year": year,
                        "round": round_name[1:],
                        "quota": quota,
                        "college_code": college_code,
                        "college": college,
                        "branch_code": "",
                        "branch": branch,
                        "category": category,
                        "closing_rank": format(value, "f"),
                        "source_sha256": item["source_sha256"],
                        "source_page": str(page),
                        "table_index": str(table),
                        "row_index": str(rn),
                        "column_index": str(col),
                        "raw_rank": raw,
                        "raw_course": cells[0],
                        "scope": (
                            "NON_ENGINEERING_REVIEW"
                            if "ARCHITECTURE" in branch.upper()
                            else "ENGINEERING_CANDIDATE"
                        )
                    }

                    assert set(row) == set(rows[0])

                    additions.append(row)
                    existing[pos] = row

                    recovered.append({
                        "slot": slot,
                        "position": pos,
                        "category": category,
                        "rank": format(value, "f"),
                        "college_code": college_code,
                        "method": recovery_type
                    })

    extra_positions = set(existing) - expected_positions
    missing_positions = expected_positions - set(existing)

    for pos in sorted(extra_positions):
        flag("CSV_CELL_NOT_IN_NUMERIC_INVENTORY", position=pos)

    for pos in sorted(missing_positions):
        flag("NUMERIC_CELL_NOT_IN_CSV", position=pos)

    combined = rows + additions

    duplicate_keys = sum(
        count > 1 for count in Counter(
            (
                r["college_code"],
                r["branch_code"] or compact(r["branch"]),
                r["category"]
            )
            for r in combined
        ).values()
    )

    if duplicate_keys:
        flag(
            "NORMALIZED_IDENTITY_DUPLICATES",
            count=duplicate_keys
        )

    destination = csv_path

    if additions:

        destination = OUT / (slot + ".csv")

        with destination.open(
            "x", encoding="utf-8", newline=""
        ) as f:

            writer = csv.DictWriter(
                f, fieldnames=list(rows[0])
            )

            writer.writeheader()
            writer.writerows(combined)

    all_results[slot] = {
        "csv": str(destination),
        "sha256": sha(destination),
        "records": len(combined),
        "added_records": len(additions),
        "source_sha256": item["source_sha256"],
        "approved": False
    }

    total += len(combined)

    for row in combined:

        value = Decimal(row["closing_rank"])

        fractional += int(value % 1 != 0)

        maximum_scale = max(
            maximum_scale,
            -value.normalize().as_tuple().exponent
        )

    errors.extend(dataset_errors)

    audit.append({
        "slot": slot,
        "numeric_cells": numeric_cells,
        "records": len(combined),
        "added_records": len(additions),
        "issues": len(dataset_errors)
    })

    print(
        slot,
        "| RECORDS:", len(combined),
        "| ADDED:", len(additions),
        "| ISSUES:", len(dataset_errors),
        flush=True
    )

unchanged = all(
    sha(path) == digest
    for path, digest in locks.items()
)

assert unchanged
assert total == 205630 + len(recovered)

recovered_tables = {
    (r["slot"], r["position"][0], r["position"][1])
    for r in recovered
    if r["method"] == "VERIFIED_PAGE_BREAK"
}

methods = Counter(
    r["method"] for r in recovered
)

save("candidate-manifest.json", all_results)
save("recovered-cells.json", recovered)
save("remaining-issues.json", errors)
save("dataset-audit.json", audit)

final = {
    "datasets": len(all_results),
    "previous_records": 205630,
    "newly_recovered_records": len(recovered),
    "total_candidate_records": total,
    "presidency_tables_recovered": len(recovered_tables),
    "presidency_records_recovered": methods["VERIFIED_PAGE_BREAK"],
    "remaining_decimal_cell_recovered": methods["WRAPPED_DECIMAL"],
    "fractional_ranks": fractional,
    "maximum_decimal_scale": maximum_scale,
    "remaining_issues": len(errors),
    "issues_by_reason": dict(Counter(
        e["reason"] for e in errors
    )),
    "saved_table_numeric_audit": (
        "PASS"
        if not errors
        and recovered_tables == set(continuations)
        and methods["WRAPPED_DECIMAL"] == 1
        else "NEEDS_REVIEW"
    ),
    "original_sources_unchanged": unchanged,
    "production_approved": False,
    "database_writes": 0,
    "publication": "NONE"
}

save("summary.json", final)

print("\n========== KCET NUMERIC FINAL SUMMARY ==========")

for key, value in final.items():
    print(key.upper() + ":", value)

for issue in errors[:10]:
    print("REMAINING_ISSUE:", json.dumps(issue))

print("REPORT_DIRECTORY:", OUT)

if final["saved_table_numeric_audit"] != "PASS":
    sys.exit(1)