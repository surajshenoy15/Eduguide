import csv
import hashlib
import json
import re
import statistics
import sys

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


ROOT = Path(sys.argv[1])

CSV_PATH = (
    ROOT / "data" / "historical" /
    "COMEDK_2022_Round3.csv"
)

PDF_PATH = (
    ROOT / "data" / "pdfs" / "pdfs" /
    "comedk" / "COMEDK ROUND 3 2022.pdf"
)

VERIFY_DIR = ROOT / "data" / "verification"

INVENTORY_PATH = (
    VERIFY_DIR /
    "comedk-2022-r3-source-inventory-v1-20261126-165843-566744.json"
)

EXPECTED_CSV_SHA = (
    "c614239e7343dd4fc301190fef4ce3225"
    "37575084d97232e21f8515a86409585"
)

EXPECTED_PDF_SHA = (
    "27ed0d991c45777f91d9e9851821ea10b"
    "b30b671df325105ae25afa397bcd620"
)

EXPECTED_ROWS = 249
EXPECTED_COLLEGES = 76
EXPECTED_BRANCHES = 31
EXPECTED_PAGES = 8

ROW_TOLERANCE = 2.0
COLUMN_TOLERANCE = 3.0

STAMP = datetime.now(
    timezone.utc
).strftime("%Y%m%d-%H%M%S-%f")


def sha256(path):

    digest = hashlib.sha256()

    with path.open("rb") as f:

        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b""
        ):
            digest.update(chunk)

    return digest.hexdigest()


def norm(value):

    return " ".join(
        str(value or "").split()
    )


def cy(word):

    return (
        float(word["top"])
        +
        float(word["bottom"])
    ) / 2


def cx(word):

    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2


def duplicate_count(counter):

    return sum(
        count - 1
        for count in counter.values()
        if count > 1
    )


def clusters(values, tolerance):

    result = []

    for value in sorted(values):

        if (
            not result
            or abs(
                value -
                statistics.median(result[-1])
            ) > tolerance
        ):

            result.append([value])

        else:

            result[-1].append(value)

    return result


def export_csv(path, records, fields):

    with path.open(
        "x",
        encoding="utf-8-sig",
        newline=""
    ) as f:

        writer = csv.DictWriter(
            f,
            fieldnames=fields
        )

        writer.writeheader()
        writer.writerows(records)


# ==================================================
# SOURCE AND INVENTORY LOCKS
# ==================================================

print("\n========== SOURCE LOCKS ==========")

for path in (
    CSV_PATH,
    PDF_PATH,
    INVENTORY_PATH,
):

    if not path.is_file():

        raise RuntimeError(
            "Missing required source: " + str(path)
        )

csv_sha = sha256(CSV_PATH)
pdf_sha = sha256(PDF_PATH)

print("CSV_SHA256:", csv_sha)
print("PDF_SHA256:", pdf_sha)

if csv_sha != EXPECTED_CSV_SHA:
    raise RuntimeError("CSV checksum mismatch.")

if pdf_sha != EXPECTED_PDF_SHA:
    raise RuntimeError("PDF checksum mismatch.")

inventory = json.loads(
    INVENTORY_PATH.read_text(
        encoding="utf-8-sig"
    )
)

if (
    inventory["source_inventory"] != "PASS"
    or inventory["csv_integrity"] != "PASS"
    or inventory["csv_records"] != EXPECTED_ROWS
    or inventory["csv_sha256"] != EXPECTED_CSV_SHA
    or EXPECTED_PDF_SHA not in {
        item["sha256"]
        for item in inventory[
            "target_pdf_candidates"
        ]
    }
):

    raise RuntimeError(
        "Previous inventory evidence failed validation."
    )

print("CSV_SOURCE_LOCK: PASS")
print("PDF_SOURCE_LOCK: PASS")
print("INVENTORY_EVIDENCE_LOCK: PASS")


# ==================================================
# LOAD CSV REFERENCE RECORDS
# ==================================================

with CSV_PATH.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )

csv_counter = Counter()
csv_by_key = {}

csv_colleges = set()
csv_branches = set()

for row in csv_rows:

    identity = (
        norm(row["exam"]).upper(),
        norm(row["year"]),
        norm(row["round"]).upper(),
        norm(row["category"]).upper(),
    )

    if identity != (
        "COMEDK",
        "2022",
        "ROUND 3",
        "GM",
    ):

        raise RuntimeError(
            "Unexpected CSV identity: "
            + repr(identity)
        )

    college_code = norm(
        row["college_code"]
    ).upper()

    branch_code = norm(
        row["branch_code"]
    ).upper()

    rank = int(row["closing_rank"])

    if rank <= 0:
        raise RuntimeError("Invalid CSV rank.")

    key = (
        college_code,
        "GM",
        rank,
    )

    csv_counter[key] += 1
    csv_by_key[key] = row

    csv_colleges.add(college_code)
    csv_branches.add(branch_code)

if (
    len(csv_rows) != EXPECTED_ROWS
    or len(csv_colleges) != EXPECTED_COLLEGES
    or len(csv_branches) != EXPECTED_BRANCHES
    or duplicate_count(csv_counter)
):

    raise RuntimeError(
        "CSV inventory differs from locked evidence."
    )

print("\n========== CSV REFERENCE ==========")

print("CSV_RECORDS:", len(csv_rows))
print("CSV_GM:", len(csv_rows))
print("CSV_UNIQUE_COLLEGES:", len(csv_colleges))
print("CSV_UNIQUE_BRANCH_CODES:", len(csv_branches))
print("CSV_DUPLICATE_NUMERIC_KEYS: 0")


# ==================================================
# DISCOVER PDF PAGE GEOMETRY
# ==================================================

page_sequences = {}
page_rows = {}
page_columns = {}
page_stats = []

header_words = []
geometry = []
cells = []

geometry_errors = []
unassigned_numbers = []

print("\n========== PDF IDENTITY ==========")

with pdfplumber.open(PDF_PATH) as doc:

    if len(doc.pages) != EXPECTED_PAGES:

        raise RuntimeError(
            "Unexpected PDF page count."
        )

    identity = norm(
        doc.pages[0].extract_text()
    )[:1000]

    identity_checks = {
        "engineering": bool(
            re.search(
                r"\bengineering\b",
                identity,
                re.I
            )
        ),

        "round_3": bool(
            re.search(
                r"\bround\s*3\b",
                identity,
                re.I
            )
        ),

        "general_merit": bool(
            re.search(
                r"general\s*merit",
                identity,
                re.I
            )
        ),

        "notification_date": bool(
            re.search(
                r"14[./-]11[./-](?:2022|22)\b",
                identity
            )
        ),

        "cutoff": bool(
            re.search(
                r"cut[\s-]*off",
                identity,
                re.I
            )
        ),
    }

    for key, value in identity_checks.items():

        print(
            key.upper() + ":",
            str(value).upper()
        )

    print("PDF_PAGES:", len(doc.pages))
    print("IDENTITY_TEXT:", identity[:600])

    if not all(identity_checks.values()):

        raise RuntimeError(
            "Official PDF identity validation failed."
        )

    print("PDF_IDENTITY: PASS")

    print("\n========== PAGE GEOMETRY ==========")

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        code_words = [
            word for word in words
            if re.fullmatch(
                r"E\d{3}",
                word["text"].strip(),
                re.I
            )
        ]

        category_words = [
            word for word in words
            if word["text"].strip().upper() == "GM"
        ]

        if not code_words or not category_words:

            geometry_errors.append({
                "page": page_no,
                "reason": "MISSING_ROW_ANCHORS",
            })

            continue

        rows = []

        # Associate college codes with their GM
        # category marker using page-specific geometry.

        for code_word in code_words:

            candidates = [
                word
                for word in category_words
                if (
                    abs(cy(word) - cy(code_word))
                    <= ROW_TOLERANCE

                    and float(word["x0"])
                    > float(code_word["x1"])
                )
            ]

            if len(candidates) != 1:

                geometry_errors.append({
                    "page": page_no,
                    "college_code": code_word["text"],
                    "reason": "AMBIGUOUS_GM_ANCHOR",
                    "candidates": len(candidates),
                })

                continue

            gm_word = candidates[0]

            rows.append({
                "college_code":
                    code_word["text"].upper(),

                "category": "GM",

                "y": cy(gm_word),

                "college_code_x0":
                    float(code_word["x0"]),

                "college_code_x1":
                    float(code_word["x1"]),

                "category_x0":
                    float(gm_word["x0"]),

                "category_x1":
                    float(gm_word["x1"]),
            })

        rows.sort(
            key=lambda row: row["y"]
        )

        if not rows:

            geometry_errors.append({
                "page": page_no,
                "reason": "NO_VALID_ROWS",
            })

            continue

        sequence = tuple(
            row["college_code"]
            for row in rows
        )

        if len(set(sequence)) != len(sequence):

            geometry_errors.append({
                "page": page_no,
                "reason": "DUPLICATE_COLLEGE_ANCHORS",
            })

        page_sequences[page_no] = sequence
        page_rows[page_no] = rows

        data_x_min = max(
            row["category_x1"]
            for row in rows
        ) + 2.0

        first_row_y = rows[0]["y"]
        last_row_y = rows[-1]["y"]

        # Capture independent header word coordinates.
        # Do not assign semantic branch truth yet.

        for word in words:

            if (
                float(word["bottom"])
                < first_row_y - 2.0

                and float(word["x1"])
                >= data_x_min
            ):

                header_words.append({
                    "page": page_no,
                    "text": word["text"],
                    "x0": round(
                        float(word["x0"]), 3
                    ),
                    "x1": round(
                        float(word["x1"]), 3
                    ),
                    "top": round(
                        float(word["top"]), 3
                    ),
                    "bottom": round(
                        float(word["bottom"]), 3
                    ),
                })

        # Record table geometry for the independent
        # branch-header verification step.

        for rect in page.rects:

            geometry.append({
                "page": page_no,
                "type": "rect",
                "x0": float(rect["x0"]),
                "x1": float(rect["x1"]),
                "top": float(rect["top"]),
                "bottom": float(rect["bottom"]),
            })

        for line in page.lines:

            geometry.append({
                "page": page_no,
                "type": "line",
                "x0": float(line["x0"]),
                "x1": float(line["x1"]),
                "top": float(line["top"]),
                "bottom": float(line["bottom"]),
            })

        page_cells = []

        numeric_words = [
            word for word in words
            if (
                re.fullmatch(
                    r"\d+",
                    word["text"].strip()
                )

                and float(word["x0"])
                >= data_x_min

                and first_row_y - ROW_TOLERANCE
                <= cy(word)
                <= last_row_y + ROW_TOLERANCE
            )
        ]

        for word in numeric_words:

            candidates = [
                row for row in rows
                if abs(
                    row["y"] - cy(word)
                ) <= ROW_TOLERANCE
            ]

            if len(candidates) != 1:

                unassigned_numbers.append({
                    "page": page_no,
                    "text": word["text"],
                    "x0": float(word["x0"]),
                    "x1": float(word["x1"]),
                    "y": cy(word),
                    "row_candidates": len(candidates),
                })

                continue

            row = candidates[0]

            cell = {
                "page": page_no,

                "college_code":
                    row["college_code"],

                "category": "GM",

                "closing_rank":
                    int(word["text"]),

                "rank_x0":
                    float(word["x0"]),

                "rank_x1":
                    float(word["x1"]),

                "rank_y": cy(word),

                "row_y_delta":
                    abs(
                        row["y"] - cy(word)
                    ),
            }

            page_cells.append(cell)
            cells.append(cell)

        physical_clusters = clusters(
            [
                cell["rank_x1"]
                for cell in page_cells
            ],
            COLUMN_TOLERANCE
        )

        columns = []

        for index, cluster in enumerate(
            physical_clusters,
            1
        ):

            column = {
                "page": page_no,

                "physical_column": index,

                "center_x1":
                    statistics.median(cluster),

                "min_x1": min(cluster),

                "max_x1": max(cluster),

                "cells": len(cluster),
            }

            columns.append(column)

        page_columns[page_no] = columns

        for cell in page_cells:

            candidates = [
                column
                for column in columns
                if abs(
                    cell["rank_x1"]
                    -
                    column["center_x1"]
                ) <= COLUMN_TOLERANCE
            ]

            if len(candidates) != 1:

                geometry_errors.append({
                    "page": page_no,
                    "reason": "AMBIGUOUS_COLUMN",
                    "cell": cell,
                })

                continue

            column = candidates[0]

            cell["physical_column"] = (
                column["physical_column"]
            )

            cell["column_center_x1"] = (
                column["center_x1"]
            )

            cell["column_x_delta"] = abs(
                cell["rank_x1"]
                -
                column["center_x1"]
            )

        stat = {
            "page": page_no,
            "width": float(page.width),
            "height": float(page.height),
            "college_code_words": len(code_words),
            "gm_words": len(category_words),
            "gm_rows": len(rows),
            "unique_colleges": len(set(sequence)),
            "data_x_min": round(data_x_min, 3),
            "first_row_y": round(first_row_y, 3),
            "last_row_y": round(last_row_y, 3),
            "numeric_candidates": len(numeric_words),
            "cutoff_cells": len(page_cells),
            "occupied_physical_columns": len(columns),
            "rectangles": len(page.rects),
            "lines": len(page.lines),
        }

        page_stats.append(stat)

        print(
            "PAGE={:02d} GM_ROWS={} "
            "COLLEGES={} CUTOFF_CELLS={} "
            "PHYSICAL_COLUMNS={} DATA_X_MIN={:.3f}".format(
                page_no,
                len(rows),
                len(set(sequence)),
                len(page_cells),
                len(columns),
                data_x_min,
            )
        )

        for column in columns:

            print(
                "  COLUMN={:02d} X1={:.3f} CELLS={}".format(
                    column["physical_column"],
                    column["center_x1"],
                    column["cells"],
                )
            )

        if len(rows) != len(category_words):

            geometry_errors.append({
                "page": page_no,
                "reason": "GM_ANCHOR_COUNT_MISMATCH",
                "gm_words": len(category_words),
                "associated_rows": len(rows),
            })


# ==================================================
# DISCOVER REPEATED COLLEGE GROUPS
# ==================================================

print("\n========== COLLEGE GROUP DISCOVERY ==========")

group_map = defaultdict(list)

for page_no, sequence in page_sequences.items():

    group_map[sequence].append(page_no)

groups = []

page_to_group = {}
page_to_slice = {}

for group_id, (sequence, pages) in enumerate(
    sorted(
        group_map.items(),
        key=lambda item: min(item[1])
    ),
    1
):

    pages = sorted(pages)

    group = {
        "group": group_id,
        "pages": pages,
        "college_count": len(sequence),
        "college_codes": list(sequence),
    }

    groups.append(group)

    print(
        f"GROUP={group_id} "
        f"PAGES={pages} "
        f"COLLEGES={len(sequence)}"
    )

    for course_slice, page_no in enumerate(
        pages,
        1
    ):

        page_to_group[page_no] = group_id
        page_to_slice[page_no] = course_slice

for cell in cells:

    cell["group"] = page_to_group.get(
        cell["page"]
    )

    cell["course_slice"] = page_to_slice.get(
        cell["page"]
    )

all_pdf_colleges = {
    college
    for sequence in page_sequences.values()
    for college in sequence
}

active_pdf_colleges = {
    cell["college_code"]
    for cell in cells
}

print("DISCOVERED_COLLEGE_GROUPS:", len(groups))
print("PDF_ALL_COLLEGE_ANCHORS:", len(all_pdf_colleges))
print("PDF_ACTIVE_COLLEGES:", len(active_pdf_colleges))

print(
    "PDF_COLLEGES_WITHOUT_CUTOFFS:",
    len(
        all_pdf_colleges -
        active_pdf_colleges
    )
)

print(
    "CSV_COLLEGES_MISSING_FROM_PDF:",
    len(csv_colleges - active_pdf_colleges)
)

print(
    "PDF_ACTIVE_COLLEGES_EXTRA:",
    len(active_pdf_colleges - csv_colleges)
)

# Do not assume the Round 2 group sizes.
# Report repeated sequences and overlaps.

group_overlaps = []

for i, first in enumerate(groups):

    for second in groups[i + 1:]:

        overlap = sorted(
            set(first["college_codes"])
            &
            set(second["college_codes"])
        )

        result = {
            "group_1": first["group"],
            "group_2": second["group"],
            "overlap_count": len(overlap),
            "college_codes": overlap,
        }

        group_overlaps.append(result)

        print(
            "GROUP_OVERLAP:",
            first["group"],
            second["group"],
            len(overlap),
        )


# ==================================================
# EXACT NUMERIC RECONCILIATION
# ==================================================

print("\n========== NUMERIC RECONCILIATION ==========")

pdf_counter = Counter(
    (
        cell["college_code"],
        cell["category"],
        cell["closing_rank"],
    )
    for cell in cells
)

missing = list(
    (csv_counter - pdf_counter).elements()
)

extra = list(
    (pdf_counter - csv_counter).elements()
)

pdf_duplicates = duplicate_count(
    pdf_counter
)

matched = sum(
    (csv_counter & pdf_counter).values()
)

print("CSV_RECORDS:", EXPECTED_ROWS)
print("PDF_NONEMPTY_CUTOFF_CELLS:", len(cells))
print("MATCHED_RECORDS:", matched)
print("CSV_MISSING_FROM_PDF:", len(missing))
print("PDF_EXTRA_RECORDS:", len(extra))
print("PDF_DUPLICATE_NUMERIC_KEYS:", pdf_duplicates)
print("GEOMETRY_ERRORS:", len(geometry_errors))
print("UNASSIGNED_NUMERIC_WORDS:", len(unassigned_numbers))

for item in missing[:25]:
    print("MISSING:", item)

for item in extra[:25]:
    print("EXTRA:", item)

for item in geometry_errors[:15]:
    print("GEOMETRY_ERROR:", item)

for item in unassigned_numbers[:15]:
    print("UNASSIGNED_NUMBER:", item)

numeric_pass = (
    len(page_sequences) == EXPECTED_PAGES

    and len(cells) == EXPECTED_ROWS

    and matched == EXPECTED_ROWS

    and not missing

    and not extra

    and not pdf_duplicates

    and not geometry_errors

    and not unassigned_numbers

    and active_pdf_colleges == csv_colleges
)

print(
    "NUMERIC_RECONCILIATION:",
    "PASS" if numeric_pass else "NEEDS_REVIEW"
)


# ==================================================
# PROVISIONAL COLUMN CROSSWALK
#
# This is CSV-inferred consistency evidence.
# It is NOT independent semantic verification.
# ==================================================

crosswalk = defaultdict(
    lambda: {
        "codes": set(),
        "names": set(),
        "records": 0,
    }
)

for cell in cells:

    key = (
        cell["college_code"],
        cell["category"],
        cell["closing_rank"],
    )

    source = csv_by_key.get(key)

    cell["csv_branch_code"] = ""
    cell["csv_branch_name"] = ""

    if not source:
        continue

    cell["csv_branch_code"] = norm(
        source["branch_code"]
    ).upper()

    cell["csv_branch_name"] = norm(
        source["branch"]
    )

    if "physical_column" not in cell:
        continue

    location = (
        cell["page"],
        cell["physical_column"],
    )

    item = crosswalk[location]

    item["codes"].add(
        cell["csv_branch_code"]
    )

    item["names"].add(
        cell["csv_branch_name"]
    )

    item["records"] += 1

crosswalk_rows = []
column_conflicts = []

mapped_branches = set()

print("\n========== PROVISIONAL COLUMN CROSSWALK ==========")

for (page_no, column_no), item in sorted(
    crosswalk.items()
):

    codes = sorted(item["codes"])
    names = sorted(item["names"])

    status = (
        "CONSISTENT"
        if len(codes) == 1 and len(names) == 1
        else "NEEDS_REVIEW"
    )

    if status == "CONSISTENT":

        mapped_branches.add(codes[0])

    column = next(
        column
        for column in page_columns[page_no]
        if column["physical_column"] == column_no
    )

    record = {
        "page": page_no,

        "group": page_to_group[page_no],

        "course_slice": page_to_slice[page_no],

        "physical_column": column_no,

        "column_center_x1":
            round(column["center_x1"], 3),

        "csv_branch_codes": "|".join(codes),

        "csv_branch_names": "|".join(names),

        "records": item["records"],

        "status": status,
    }

    crosswalk_rows.append(record)

    if status != "CONSISTENT":
        column_conflicts.append(record)

    print(
        "PAGE={} COLUMN={} X1={:.3f} "
        "BRANCH={} NAME={} RECORDS={} {}".format(
            page_no,
            column_no,
            column["center_x1"],
            record["csv_branch_codes"],
            record["csv_branch_names"],
            item["records"],
            status,
        )
    )

print(
    "PROVISIONAL_MAPPED_BRANCH_CODES:",
    len(mapped_branches)
)

print(
    "PROVISIONAL_COLUMN_CONFLICTS:",
    len(column_conflicts)
)

print(
    "UNMAPPED_BRANCH_CODES:",
    sorted(csv_branches - mapped_branches)
)

print(
    "INDEPENDENT_HEADER_VERIFICATION: PENDING"
)


# ==================================================
# SAVE VERSIONED EVIDENCE
# ==================================================

prefix = (
    "comedk-2022-r3-matrix-v1-" + STAMP
)

cell_path = (
    VERIFY_DIR / (prefix + "-cells.csv")
)

header_path = (
    VERIFY_DIR / (prefix + "-headers.csv")
)

geometry_path = (
    VERIFY_DIR / (prefix + "-geometry.csv")
)

crosswalk_path = (
    VERIFY_DIR / (prefix + "-crosswalk.csv")
)

summary_path = (
    VERIFY_DIR / (prefix + "-summary.json")
)

export_csv(
    cell_path,
    cells,
    [
        "page",
        "college_code",
        "category",
        "closing_rank",
        "rank_x0",
        "rank_x1",
        "rank_y",
        "row_y_delta",
        "physical_column",
        "column_center_x1",
        "column_x_delta",
        "group",
        "course_slice",
        "csv_branch_code",
        "csv_branch_name",
    ]
)

export_csv(
    header_path,
    header_words,
    [
        "page",
        "text",
        "x0",
        "x1",
        "top",
        "bottom",
    ]
)

export_csv(
    geometry_path,
    geometry,
    [
        "page",
        "type",
        "x0",
        "x1",
        "top",
        "bottom",
    ]
)

export_csv(
    crosswalk_path,
    crosswalk_rows,
    [
        "page",
        "group",
        "course_slice",
        "physical_column",
        "column_center_x1",
        "csv_branch_codes",
        "csv_branch_names",
        "records",
        "status",
    ]
)

if sha256(CSV_PATH) != EXPECTED_CSV_SHA:

    raise RuntimeError(
        "CSV source changed during verification."
    )

if sha256(PDF_PATH) != EXPECTED_PDF_SHA:

    raise RuntimeError(
        "PDF source changed during verification."
    )

summary = {
    "dataset": "COMEDK 2022 Round 3",

    "csv_sha256": EXPECTED_CSV_SHA,

    "official_pdf_sha256": EXPECTED_PDF_SHA,

    "pdf_identity": "PASS",

    "pdf_pages": EXPECTED_PAGES,

    "csv_records": EXPECTED_ROWS,

    "csv_gm": EXPECTED_ROWS,

    "csv_unique_colleges": len(csv_colleges),

    "csv_unique_branch_codes": len(csv_branches),

    "page_statistics": page_stats,

    "college_groups": groups,

    "group_overlaps": group_overlaps,

    "pdf_all_college_anchors":
        len(all_pdf_colleges),

    "pdf_active_colleges":
        len(active_pdf_colleges),

    "pdf_nonempty_cutoff_cells":
        len(cells),

    "matched_records": matched,

    "csv_missing_from_pdf": len(missing),

    "pdf_extra_records": len(extra),

    "missing_records": missing,

    "extra_records": extra,

    "pdf_duplicate_numeric_keys":
        pdf_duplicates,

    "geometry_errors": geometry_errors,

    "unassigned_numeric_words":
        unassigned_numbers,

    "numeric_reconciliation":
        "PASS" if numeric_pass
        else "NEEDS_REVIEW",

    "provisional_mapped_branch_codes":
        len(mapped_branches),

    "provisional_column_conflicts":
        column_conflicts,

    "unmapped_branch_codes":
        sorted(csv_branches - mapped_branches),

    "independent_semantic_validation":
        "PENDING",

    "database_equivalence":
        "PENDING",

    "evidence": {
        "cells": str(cell_path),
        "headers": str(header_path),
        "geometry": str(geometry_path),
        "crosswalk": str(crosswalk_path),
    },

    "source_csv_modified": False,

    "source_pdf_modified": False,

    "database_writes": 0,

    "publication": "NONE",

    "final_verdict": "NEEDS_REVIEW",

    "created_at_utc":
        datetime.now(timezone.utc).isoformat(),
}

with summary_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        summary,
        f,
        indent=2,
        ensure_ascii=False
    )

print("\n========== FINAL 2022 R3 MATRIX SUMMARY ==========")

print("CSV_RECORDS:", EXPECTED_ROWS)
print("PDF_NONEMPTY_CUTOFF_CELLS:", len(cells))
print("MATCHED_RECORDS:", matched)
print("CSV_MISSING_FROM_PDF:", len(missing))
print("PDF_EXTRA_RECORDS:", len(extra))
print("PDF_DUPLICATE_NUMERIC_KEYS:", pdf_duplicates)
print("PDF_ACTIVE_COLLEGES:", len(active_pdf_colleges))
print("DISCOVERED_COLLEGE_GROUPS:", len(groups))
print("GEOMETRY_ERRORS:", len(geometry_errors))
print("UNASSIGNED_NUMERIC_WORDS:", len(unassigned_numbers))

print(
    "PROVISIONAL_MAPPED_BRANCH_CODES:",
    len(mapped_branches)
)

print(
    "PROVISIONAL_COLUMN_CONFLICTS:",
    len(column_conflicts)
)

print(
    "NUMERIC_RECONCILIATION:",
    summary["numeric_reconciliation"]
)

print("INDEPENDENT_SEMANTIC_VALIDATION: PENDING")
print("DATABASE_EQUIVALENCE: PENDING")

print("CELL_EVIDENCE:", cell_path)
print("HEADER_EVIDENCE:", header_path)
print("GEOMETRY_EVIDENCE:", geometry_path)
print("CROSSWALK_EVIDENCE:", crosswalk_path)
print("SUMMARY_REPORT:", summary_path)

print("CSV_SOURCE_UNCHANGED: YES")
print("PDF_SOURCE_UNCHANGED: YES")
print("DATABASE_CONNECTION: NONE")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: NEEDS_REVIEW")

sys.exit(
    0 if numeric_pass else 2
)