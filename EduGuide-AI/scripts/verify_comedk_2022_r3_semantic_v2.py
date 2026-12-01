import csv
import hashlib
import json
import re
import statistics
import sys
import unicodedata

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber
from pdfplumber.utils import extract_text


ROOT = Path(sys.argv[1])

VERIFY_DIR = ROOT / "data" / "verification"

CSV_PATH = (
    ROOT / "data" / "historical" /
    "COMEDK_2022_Round3.csv"
)

PDF_PATH = (
    ROOT / "data" / "pdfs" / "pdfs" /
    "comedk" / "COMEDK ROUND 3 2022.pdf"
)

MATRIX_PREFIX = (
    "comedk-2022-r3-matrix-v1-"
    "20261126-170038-412606"
)

MATRIX_SUMMARY = (
    VERIFY_DIR /
    (MATRIX_PREFIX + "-summary.json")
)

CELL_PATH = (
    VERIFY_DIR /
    (MATRIX_PREFIX + "-cells.csv")
)

CROSSWALK_PATH = (
    VERIFY_DIR /
    (MATRIX_PREFIX + "-crosswalk.csv")
)

HEADER_PATH = (
    VERIFY_DIR /
    (MATRIX_PREFIX + "-headers.csv")
)

GEOMETRY_PATH = (
    VERIFY_DIR /
    (MATRIX_PREFIX + "-geometry.csv")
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
EXPECTED_BRANCHES = 31
EXPECTED_COLLEGES = 76
EXPECTED_PAGES = 8
EXPECTED_LOCATIONS = 44

STAMP = datetime.now(
    timezone.utc
).strftime("%Y%m%d-%H%M%S-%f")


def sha256(path):

    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def read_csv(path):

    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as f:

        return list(
            csv.DictReader(f)
        )


def norm(value):

    return " ".join(
        str(value or "").split()
    )


def semantic_text(value):

    value = unicodedata.normalize(
        "NFKC",
        norm(value)
    ).casefold()

    value = re.sub(
        r"\band\b",
        "&",
        value
    )

    # Formatting normalization only:
    # case, spacing, punctuation, wrapped words.
    #
    # Do NOT automatically remove Engineering,
    # specializations, AI, IoT, or other terms.

    return "".join(
        char for char in value
        if char.isalnum()
        or char == "&"
    )


def num(value):

    return float(value)


def midpoint(low, high):

    return (
        float(low) + float(high)
    ) / 2.0


def contains(bbox, x, y):

    x0, top, x1, bottom = bbox

    return (
        x0 <= x <= x1
        and top <= y <= bottom
    )


def same_x_bounds(a, b, tolerance=2.0):

    return (
        abs(a[0] - b[0]) <= tolerance
        and abs(a[2] - b[2]) <= tolerance
    )


def group_values(values, tolerance=1.5):

    groups = []

    for value in sorted(values):

        if (
            not groups
            or abs(
                value -
                statistics.median(groups[-1])
            ) > tolerance
        ):

            groups.append([value])

        else:

            groups[-1].append(value)

    return [
        statistics.median(group)
        for group in groups
    ]


def text_inside(page, bbox):

    x0, top, x1, bottom = bbox

    chars = [
        char for char in page.chars
        if (
            x0 < midpoint(
                char["x0"], char["x1"]
            ) < x1

            and top < midpoint(
                char["top"], char["bottom"]
            ) < bottom
        )
    ]

    if not chars:

        return ""

    return norm(
        extract_text(
            chars,
            x_tolerance=1.5,
            y_tolerance=2.0,
        )
    )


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
# LOCK ALL SOURCE AND PRIOR EVIDENCE FILES
# ==================================================

print("\n========== SOURCE AND EVIDENCE LOCKS ==========")

required = (
    CSV_PATH,
    PDF_PATH,
    MATRIX_SUMMARY,
    CELL_PATH,
    CROSSWALK_PATH,
    HEADER_PATH,
    GEOMETRY_PATH,
)

for path in required:

    if not path.is_file():

        raise RuntimeError(
            "Required file missing: " + str(path)
        )

source_hashes = {
    str(path): sha256(path)
    for path in required
}

if source_hashes[str(CSV_PATH)] != EXPECTED_CSV_SHA:

    raise RuntimeError(
        "CSV source checksum mismatch."
    )

if source_hashes[str(PDF_PATH)] != EXPECTED_PDF_SHA:

    raise RuntimeError(
        "PDF source checksum mismatch."
    )

matrix = json.loads(
    MATRIX_SUMMARY.read_text(
        encoding="utf-8-sig"
    )
)

if (
    matrix["numeric_reconciliation"] != "PASS"

    or matrix["matched_records"] != EXPECTED_ROWS

    or matrix["csv_missing_from_pdf"] != 0

    or matrix["pdf_extra_records"] != 0

    or matrix["pdf_duplicate_numeric_keys"] != 0

    or matrix["geometry_errors"]

    or matrix["unassigned_numeric_words"]

    or matrix["provisional_column_conflicts"]

    or matrix["csv_sha256"] != EXPECTED_CSV_SHA

    or matrix["official_pdf_sha256"] != EXPECTED_PDF_SHA
):

    raise RuntimeError(
        "Prior matrix verification evidence failed."
    )

print("CSV_SOURCE_LOCK: PASS")
print("PDF_SOURCE_LOCK: PASS")
print("NUMERIC_EVIDENCE_LOCK: PASS")


# ==================================================
# LOAD PREVIOUS PHYSICAL CUTOFF CELL EVIDENCE
# ==================================================

cells = read_csv(CELL_PATH)
provisional = read_csv(CROSSWALK_PATH)

if len(cells) != EXPECTED_ROWS:

    raise RuntimeError(
        "Expected exactly 249 cell evidence rows."
    )

if len(provisional) != EXPECTED_LOCATIONS:

    raise RuntimeError(
        "Expected exactly 44 occupied locations."
    )

cells_by_page = defaultdict(list)
cells_by_location = defaultdict(list)

for cell in cells:

    page_no = int(cell["page"])
    column_no = int(cell["physical_column"])

    cells_by_page[page_no].append(cell)

    cells_by_location[
        (page_no, column_no)
    ].append(cell)

if len(cells_by_location) != EXPECTED_LOCATIONS:

    raise RuntimeError(
        "Physical column location count mismatch."
    )

page_stats = {
    int(item["page"]): item
    for item in matrix["page_statistics"]
}

print("NUMERIC_EVIDENCE_ROWS:", len(cells))
print("OCCUPIED_PHYSICAL_LOCATIONS:", len(cells_by_location))


# ==================================================
# INDEPENDENT TABLE HEADER GEOMETRY
#
# No CSV branch labels are used when choosing
# the physical header bounding boxes.
# ==================================================

def table_header_candidates(
    tables,
    location_cells,
    first_row_y
):

    result = []

    rank_mid_x = statistics.median(
        midpoint(
            cell["rank_x0"],
            cell["rank_x1"]
        )
        for cell in location_cells
    )

    for table in tables:

        boxes = [
            tuple(float(v) for v in box)
            for box in table.cells
            if box is not None
        ]

        first_row_boxes = [
            box for box in boxes
            if contains(
                box,
                rank_mid_x,
                first_row_y
            )
        ]

        if len(first_row_boxes) != 1:

            continue

        first_row_box = first_row_boxes[0]

        # Ensure every rank in this occupied column
        # falls inside a body cell with the same
        # horizontal boundaries.

        all_ranks_supported = True

        for cell in location_cells:

            x = midpoint(
                cell["rank_x0"],
                cell["rank_x1"]
            )

            y = num(cell["rank_y"])

            body_matches = [
                box for box in boxes
                if (
                    contains(box, x, y)

                    and same_x_bounds(
                        box,
                        first_row_box
                    )

                    and box[0] <= num(
                        cell["rank_x0"]
                    ) + 1.0

                    and box[2] >= num(
                        cell["rank_x1"]
                    ) - 1.0
                )
            ]

            if len(body_matches) != 1:

                all_ranks_supported = False

                break

        if not all_ranks_supported:

            continue

        above = [
            box for box in boxes
            if (
                box[3] <= first_row_y

                and same_x_bounds(
                    box,
                    first_row_box
                )

                and abs(
                    box[3] - first_row_box[1]
                ) <= 3.0
            )
        ]

        if len(above) == 1:

            result.append(above[0])

    return result


def unique_boxes(boxes, tolerance=2.0):

    unique = []

    for box in boxes:

        duplicate = any(
            all(
                abs(a - b) <= tolerance
                for a, b in zip(box, old)
            )
            for old in unique
        )

        if not duplicate:

            unique.append(box)

    return unique


def edge_header_candidate(
    page,
    location_cells,
    first_row_y
):

    rank_mid_x = statistics.median(
        midpoint(
            cell["rank_x0"],
            cell["rank_x1"]
        )
        for cell in location_cells
    )

    horizontal = [
        edge for edge in page.edges
        if (
            edge.get("orientation") == "h"

            and num(edge["x0"]) < rank_mid_x

            and num(edge["x1"]) > rank_mid_x

            and num(edge["top"]) < first_row_y - 1.0
        )
    ]

    y_values = group_values(
        [
            midpoint(
                edge["top"],
                edge["bottom"]
            )
            for edge in horizontal
        ]
    )

    if len(y_values) < 2:

        return None, "HEADER_Y_BOUNDARIES_NOT_FOUND"

    header_bottom = y_values[-1]
    header_top = y_values[-2]

    if not 8.0 <= header_bottom - header_top <= 130.0:

        return None, "UNEXPECTED_HEADER_HEIGHT"

    header_mid_y = midpoint(
        header_top,
        header_bottom
    )

    vertical = [
        edge for edge in page.edges
        if edge.get("orientation") == "v"
    ]

    header_x_values = group_values([
        midpoint(
            edge["x0"],
            edge["x1"]
        )
        for edge in vertical

        if (
            num(edge["top"]) - 1.5
            <= header_mid_y
            <= num(edge["bottom"]) + 1.5
        )
    ])

    body_x_values = group_values([
        midpoint(
            edge["x0"],
            edge["x1"]
        )
        for edge in vertical

        if (
            num(edge["top"]) - 1.5
            <= first_row_y
            <= num(edge["bottom"]) + 1.5
        )
    ])

    # Require the header boundaries to align with
    # real body boundaries, not estimated centers.

    aligned_x = [
        x for x in header_x_values
        if any(
            abs(x - body_x) <= 2.0
            for body_x in body_x_values
        )
    ]

    left = [
        x for x in aligned_x
        if x < rank_mid_x
    ]

    right = [
        x for x in aligned_x
        if x > rank_mid_x
    ]

    if not left or not right:

        return None, "ALIGNED_X_BOUNDARIES_NOT_FOUND"

    x0 = max(left)
    x1 = min(right)

    if not 15.0 <= x1 - x0 <= 200.0:

        return None, "UNEXPECTED_HEADER_WIDTH"

    # A physically valid column must contain
    # the full horizontal extent of all its ranks.

    for cell in location_cells:

        if (
            num(cell["rank_x0"]) < x0 - 1.0

            or num(cell["rank_x1"]) > x1 + 1.0
        ):

            return None, "RANK_OUTSIDE_COLUMN_BOUNDARIES"

    return (
        x0,
        header_top,
        x1,
        header_bottom,
    ), "PDF_EDGE_GRID"


header_results = []
geometry_diagnostics = []

rank_evidence_errors = []

print("\n========== FRESH PDF HEADER EXTRACTION ==========")

with pdfplumber.open(PDF_PATH) as doc:

    if len(doc.pages) != EXPECTED_PAGES:

        raise RuntimeError(
            "PDF page count changed."
        )

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        first_y = float(
            page_stats[page_no]["first_row_y"]
        )

        words = page.extract_words()

        # Reconfirm that all saved numeric cells
        # still refer to actual words in the PDF.

        for cell in cells_by_page[page_no]:

            matches = [
                word for word in words

                if (
                    word["text"].strip()
                    == str(cell["closing_rank"])

                    and abs(
                        num(word["x0"])
                        - num(cell["rank_x0"])
                    ) <= 0.5

                    and abs(
                        num(word["x1"])
                        - num(cell["rank_x1"])
                    ) <= 0.5

                    and abs(
                        midpoint(
                            word["top"],
                            word["bottom"]
                        )
                        - num(cell["rank_y"])
                    ) <= 0.5
                )
            ]

            if len(matches) != 1:

                rank_evidence_errors.append({
                    "page": page_no,
                    "college_code":
                        cell["college_code"],
                    "closing_rank":
                        cell["closing_rank"],
                    "word_matches": len(matches),
                })

        # Try multiple table detection tolerances.
        # None of these searches use branch names.

        tables = []

        for tolerance in (2, 3, 5):

            settings = {
                "vertical_strategy": "lines",
                "horizontal_strategy": "lines",
                "snap_tolerance": tolerance,
                "join_tolerance": tolerance,
                "intersection_tolerance": tolerance,
                "edge_min_length": 5,
            }

            try:

                detected = page.find_tables(
                    table_settings=settings
                )

                tables.extend(detected)

            except Exception as exc:

                geometry_diagnostics.append({
                    "page": page_no,
                    "tolerance": tolerance,
                    "error": type(exc).__name__,
                })

        print(
            "\nPAGE={} TABLE_CANDIDATES={} "
            "PDF_EDGES={} FIRST_ROW_Y={:.3f}".format(
                page_no,
                len(tables),
                len(page.edges),
                first_y,
            )
        )

        locations = sorted(
            location
            for location in cells_by_location
            if location[0] == page_no
        )

        for location in locations:

            location_cells = (
                cells_by_location[location]
            )

            candidates = unique_boxes(
                table_header_candidates(
                    tables,
                    location_cells,
                    first_y
                )
            )

            bbox = None
            method = ""
            reason = ""

            if len(candidates) == 1:

                bbox = candidates[0]

                method = "PDF_TABLE_CELL"

            elif len(candidates) > 1:

                reason = "AMBIGUOUS_TABLE_HEADER"

            else:

                bbox, reason = (
                    edge_header_candidate(
                        page,
                        location_cells,
                        first_y
                    )
                )

                if bbox is not None:

                    method = reason

                    reason = ""

            official_header = ""

            if bbox is not None:

                official_header = text_inside(
                    page,
                    bbox
                )

                if not official_header:

                    reason = "EMPTY_HEADER_TEXT"

            result = {
                "page": page_no,

                "physical_column":
                    location[1],

                "group":
                    int(
                        location_cells[0]["group"]
                    ),

                "course_slice":
                    int(
                        location_cells[0][
                            "course_slice"
                        ]
                    ),

                "center_x1":
                    statistics.median([
                        num(cell["rank_x1"])
                        for cell in location_cells
                    ]),

                "records":
                    len(location_cells),

                "method":
                    method,

                "official_header":
                    official_header,

                "header_bbox":
                    json.dumps(
                        bbox,
                        ensure_ascii=True
                    ),

                "geometry_issue":
                    reason,
            }

            header_results.append(result)

            print(
                "  COLUMN={:02d} X1={:.3f} "
                "METHOD={} HEADER={!r} ISSUE={}".format(
                    location[1],
                    result["center_x1"],
                    method or "NONE",
                    official_header,
                    reason or "NONE",
                )
            )

            if reason:

                geometry_diagnostics.append({
                    "page": page_no,
                    "physical_column": location[1],
                    "reason": reason,
                    "table_boxes": candidates,
                })


print(
    "\nRANK_EVIDENCE_ERRORS:",
    len(rank_evidence_errors)
)


# ==================================================
# LOAD CSV BRANCH DICTIONARY AFTER PDF EXTRACTION
# ==================================================

csv_rows = read_csv(CSV_PATH)

if len(csv_rows) != EXPECTED_ROWS:

    raise RuntimeError(
        "CSV record count mismatch."
    )

name_to_codes = defaultdict(set)
branch_names = defaultdict(set)

for row in csv_rows:

    branch_code = norm(
        row["branch_code"]
    ).upper()

    branch_name = norm(
        row["branch"]
    )

    name_to_codes[
        semantic_text(branch_name)
    ].add(branch_code)

    branch_names[branch_code].add(
        branch_name
    )

# ==================================================
# V2: DATASET-SPECIFIC EXPLICIT COURSE ALIAS
# ==================================================

alias_pdf_label = (
    "Computer Science & Engineering"
    "( Artificial Intelligence & Machine Learning)"
)

alias_csv_label = (
    "Computer Science (AI & Machine Learning)"
)

alias_code = "CSAIML"

alias_pdf_key = semantic_text(alias_pdf_label)
alias_csv_key = semantic_text(alias_csv_label)

standalone_ai_key = semantic_text(
    "Artificial Intelligence & Machine Learning"
)

# Validate the actual internal dictionary mapping.

if name_to_codes.get(alias_csv_key, set()) != {alias_code}:

    raise RuntimeError(
        "CSAIML internal dictionary identity mismatch."
    )

if name_to_codes.get(
    standalone_ai_key, set()
) != {"BC504230CC31E"}:

    raise RuntimeError(
        "Standalone AI/ML branch identity mismatch."
    )

if len({
    alias_pdf_key,
    alias_csv_key,
    standalone_ai_key
}) != 3:

    raise RuntimeError(
        "Alias normalization unexpectedly merges distinct labels."
    )

existing_alias_codes = name_to_codes.get(
    alias_pdf_key,
    set()
)

if existing_alias_codes - {alias_code}:

    raise RuntimeError(
        "Official PDF alias collides with another branch."
    )

# Verify fresh independent PDF geometry before
# adding the alias to the semantic dictionary.

alias_headers = [
    item for item in header_results
    if semantic_text(
        item["official_header"]
    ) == alias_pdf_key
]

observed_locations = sorted(
    (
        item["page"],
        item["physical_column"],
        item["records"],
    )
    for item in alias_headers
)

expected_locations = [
    (3, 1, 9),
    (7, 1, 3),
]

if observed_locations != expected_locations:

    raise RuntimeError(
        "Alias PDF location evidence changed: "
        + repr(observed_locations)
    )

if any(
    item["geometry_issue"]
    or item["method"] != "PDF_TABLE_CELL"
    for item in alias_headers
):

    raise RuntimeError(
        "Alias lacks independent table-cell geometry."
    )

if abs(
    alias_headers[0]["center_x1"]
    - alias_headers[1]["center_x1"]
) > 0.5:

    raise RuntimeError(
        "Alias columns do not physically align."
    )

# Apply only this exact dataset-specific mapping.
# No historical source or application dictionary
# is modified.

name_to_codes[alias_pdf_key].add(alias_code)

alias_evidence = {
    "dataset": "COMEDK 2022 Round 3",
    "official_pdf_label": alias_pdf_label,
    "historical_csv_label": alias_csv_label,
    "internal_branch_code": alias_code,
    "verified_pdf_locations": observed_locations,
    "affected_records": 12,
    "standalone_ai_ml_code": "BC504230CC31E",
    "standalone_ai_ml_preserved": True,
    "method": "EXPLICIT_DATASET_SPECIFIC_ALIAS",
    "global_alias_applied": False,
    "source_modified": False,
}

print("\n========== EXPLICIT V2 COURSE ALIAS ==========")

print("ALIAS_PDF_LABEL:", alias_pdf_label)
print("ALIAS_CSV_LABEL:", alias_csv_label)
print("ALIAS_BRANCH_CODE:", alias_code)
print("ALIAS_LOCATIONS:", observed_locations)
print("ALIAS_AFFECTED_RECORDS: 12")
print("STANDALONE_AI_ML_BRANCH_PRESERVED: YES")
print("ALIAS_COLLISION: NONE")
print("EXPLICIT_ALIAS_VALIDATION: PASS")


normalization_collisions = {
    name: sorted(codes)
    for name, codes in name_to_codes.items()
    if len(codes) > 1
}

print("\n========== CSV BRANCH DICTIONARY ==========")

print(
    "CSV_BRANCH_CODES:",
    len(branch_names)
)

print(
    "NORMALIZATION_COLLISIONS:",
    len(normalization_collisions)
)

for name, codes in normalization_collisions.items():

    print(
        "NORMALIZATION_COLLISION:",
        name,
        codes,
    )


# ==================================================
# COMPARE INDEPENDENT PDF HEADER WITH CSV BRANCH
# ==================================================

semantic_results = []

verified_codes = set()

resolved_locations = {}

review_locations = []

print("\n========== INDEPENDENT SEMANTIC COMPARISON ==========")

for item in header_results:

    location = (
        item["page"],
        item["physical_column"],
    )

    location_cells = (
        cells_by_location[location]
    )

    expected_codes = sorted({
        norm(
            cell["csv_branch_code"]
        ).upper()

        for cell in location_cells
    })

    expected_names = sorted({
        norm(
            cell["csv_branch_name"]
        )

        for cell in location_cells
    })

    header_key = semantic_text(
        item["official_header"]
    )

    independently_matched_codes = sorted(
        name_to_codes.get(
            header_key,
            set()
        )
    )

    if item["geometry_issue"]:

        status = "GEOMETRY_REVIEW"

    elif not header_key:

        status = "EMPTY_HEADER"

    elif len(independently_matched_codes) == 0:

        status = "LABEL_REVIEW"

    elif len(independently_matched_codes) > 1:

        status = "AMBIGUOUS_LABEL"

    elif len(expected_codes) != 1:

        status = "CSV_COLUMN_CONFLICT"

    elif independently_matched_codes != expected_codes:

        status = "BRANCH_MISMATCH"

    else:

        status = "PASS"

        verified_codes.add(
            independently_matched_codes[0]
        )

        resolved_locations[location] = (
            independently_matched_codes[0]
        )

    result = dict(item)

    result.update({
        "csv_branch_codes":
            "|".join(expected_codes),

        "csv_branch_names":
            "|".join(expected_names),

        "independent_branch_codes":
            "|".join(
                independently_matched_codes
            ),

        "status":
            status,
    })

    semantic_results.append(result)

    if status != "PASS":

        review_locations.append(result)

    print(
        "PAGE={} COLUMN={} "
        "PDF={!r} CSV={!r} "
        "EXPECTED_CODE={} "
        "INDEPENDENT_CODE={} "
        "RECORDS={} STATUS={}".format(
            item["page"],
            item["physical_column"],
            item["official_header"],
            result["csv_branch_names"],
            result["csv_branch_codes"],
            result["independent_branch_codes"],
            item["records"],
            status,
        )
    )


# ==================================================
# CROSS-GROUP PHYSICAL ALIGNMENT
# ==================================================

print("\n========== CROSS-GROUP ALIGNMENT ==========")

branch_locations = defaultdict(
    lambda: defaultdict(list)
)

for item in semantic_results:

    location = (
        item["page"],
        item["physical_column"],
    )

    # Include provisional crosswalk for the
    # structural check, even if a header still
    # requires independent semantic review.

    codes = item["csv_branch_codes"].split("|")

    if len(codes) != 1:

        continue

    branch_locations[
        codes[0]
    ][
        item["group"]
    ].append(item)

same_group_duplicates = []
alignment_errors = []
alignment_rows = []

for code, groups in sorted(
    branch_locations.items()
):

    for group, locations in groups.items():

        if len(locations) > 1:

            same_group_duplicates.append({
                "branch_code": code,
                "group": group,
                "locations": locations,
            })

    if 1 not in groups or 2 not in groups:

        continue

    if (
        len(groups[1]) != 1
        or len(groups[2]) != 1
    ):

        alignment_errors.append({
            "branch_code": code,
            "reason": "AMBIGUOUS_GROUP_LOCATION",
        })

        continue

    left = groups[1][0]
    right = groups[2][0]

    delta = abs(
        left["center_x1"]
        - right["center_x1"]
    )

    aligned = (
        left["course_slice"]
        == right["course_slice"]

        and delta <= 2.0
    )

    row = {
        "branch_code": code,

        "group1_slice":
            left["course_slice"],

        "group2_slice":
            right["course_slice"],

        "group1_x1":
            round(left["center_x1"], 3),

        "group2_x1":
            round(right["center_x1"], 3),

        "x_delta":
            round(delta, 3),

        "status":
            "PASS" if aligned
            else "NEEDS_REVIEW",
    }

    alignment_rows.append(row)

    if not aligned:

        alignment_errors.append(row)

    print(
        "BRANCH={} X_DELTA={:.3f} STATUS={}".format(
            code,
            delta,
            row["status"],
        )
    )


# ==================================================
# INDEPENDENT BRANCH-AWARE RECORD RECONCILIATION
# ==================================================

expected = Counter(
    (
        norm(row["college_code"]).upper(),
        norm(row["branch_code"]).upper(),
        norm(row["category"]).upper(),
        int(row["closing_rank"]),
    )
    for row in csv_rows
)

independent = Counter()

record_evidence = []

for cell in cells:

    location = (
        int(cell["page"]),
        int(cell["physical_column"]),
    )

    code = resolved_locations.get(location)

    if code:

        key = (
            norm(cell["college_code"]).upper(),
            code,
            norm(cell["category"]).upper(),
            int(cell["closing_rank"]),
        )

        independent[key] += 1

    record_evidence.append({
        "page": location[0],

        "physical_column":
            location[1],

        "college_code":
            cell["college_code"],

        "category":
            cell["category"],

        "closing_rank":
            cell["closing_rank"],

        "csv_branch_code":
            cell["csv_branch_code"],

        "independent_branch_code":
            code or "",

        "status":
            "PASS" if code
            else "UNRESOLVED_HEADER",
    })

missing = list(
    (expected - independent).elements()
)

extra = list(
    (independent - expected).elements()
)

matched = sum(
    (expected & independent).values()
)

print("\n========== BRANCH-AWARE RECORD RECONCILIATION ==========")

print("CSV_RECORDS:", len(csv_rows))

print(
    "INDEPENDENTLY_RESOLVED_RECORDS:",
    sum(independent.values())
)

print(
    "BRANCH_AWARE_MATCHED_RECORDS:",
    matched
)

print(
    "BRANCH_AWARE_MISSING_RECORDS:",
    len(missing)
)

print(
    "BRANCH_AWARE_EXTRA_RECORDS:",
    len(extra)
)

print(
    "INDEPENDENTLY_VERIFIED_BRANCH_CODES:",
    len(verified_codes)
)

print(
    "INDEPENDENTLY_VERIFIED_LOCATIONS:",
    len(resolved_locations)
)

print(
    "REVIEW_LOCATIONS:",
    len(review_locations)
)

print(
    "CROSS_GROUP_ALIGNMENT_CHECKED:",
    len(alignment_rows)
)

print(
    "CROSS_GROUP_ALIGNMENT_ERRORS:",
    len(alignment_errors)
)

print(
    "SAME_GROUP_BRANCH_DUPLICATES:",
    len(same_group_duplicates)
)

print(
    "UNVERIFIED_BRANCH_CODES:",
    sorted(
        set(branch_names)
        - verified_codes
    )
)

status_counts = Counter(
    item["status"]
    for item in semantic_results
)

print(
    "HEADER_STATUS_COUNTS:",
    dict(status_counts)
)

for item in review_locations:

    print(
        "REVIEW:",
        "PAGE=" + str(item["page"]),
        "COLUMN=" + str(
            item["physical_column"]
        ),
        "PDF=" + repr(
            item["official_header"]
        ),
        "CSV=" + repr(
            item["csv_branch_names"]
        ),
        "STATUS=" + item["status"],
        "ISSUE=" + item["geometry_issue"],
    )

semantic_pass = (
    len(header_results) == EXPECTED_LOCATIONS

    and len(resolved_locations)
        == EXPECTED_LOCATIONS

    and len(verified_codes)
        == EXPECTED_BRANCHES

    and matched == EXPECTED_ROWS

    and sum(independent.values())
        == EXPECTED_ROWS

    and not missing

    and not extra

    and not review_locations

    and not rank_evidence_errors

    and not normalization_collisions

    and not alignment_errors

    and not same_group_duplicates
)


# ==================================================
# GEOMETRY FALLBACK DIAGNOSTICS
# ==================================================

failed_pages = sorted({
    item["page"]

    for item in review_locations

    if item["status"] == "GEOMETRY_REVIEW"
})

if failed_pages:

    print("\n========== HEADER GEOMETRY DIAGNOSTICS ==========")

    saved_headers = read_csv(
        HEADER_PATH
    )

    saved_geometry = read_csv(
        GEOMETRY_PATH
    )

    for page_no in failed_pages:

        print(
            "\nFAILED_HEADER_PAGE:",
            page_no
        )

        print(
            "FIRST_ROW_Y:",
            page_stats[page_no]["first_row_y"]
        )

        for word in saved_headers:

            if int(word["page"]) == page_no:

                print(
                    "HEADER_WORD:",
                    word["text"],
                    "X0=" + word["x0"],
                    "X1=" + word["x1"],
                    "TOP=" + word["top"],
                    "BOTTOM=" + word["bottom"],
                )

        relevant_geometry = [
            row for row in saved_geometry

            if (
                int(row["page"]) == page_no

                and num(row["top"])
                    < float(
                        page_stats[page_no][
                            "first_row_y"
                        ]
                    ) + 15.0
            )
        ]

        for row in relevant_geometry[:100]:

            print(
                "GEOMETRY:",
                row
            )


# ==================================================
# SAVE VERSIONED SEMANTIC EVIDENCE
# ==================================================

prefix = (
    "comedk-2022-r3-semantic-v2-" + STAMP
)

header_output = (
    VERIFY_DIR /
    (prefix + "-header-crosswalk.csv")
)

record_output = (
    VERIFY_DIR /
    (prefix + "-record-equivalence.csv")
)

alignment_output = (
    VERIFY_DIR /
    (prefix + "-alignment.csv")
)

summary_output = (
    VERIFY_DIR /
    (prefix + "-summary.json")
)

export_csv(
    header_output,
    semantic_results,
    [
        "page",
        "physical_column",
        "group",
        "course_slice",
        "center_x1",
        "records",
        "method",
        "official_header",
        "header_bbox",
        "geometry_issue",
        "csv_branch_codes",
        "csv_branch_names",
        "independent_branch_codes",
        "status",
    ]
)

export_csv(
    record_output,
    record_evidence,
    [
        "page",
        "physical_column",
        "college_code",
        "category",
        "closing_rank",
        "csv_branch_code",
        "independent_branch_code",
        "status",
    ]
)

export_csv(
    alignment_output,
    alignment_rows,
    [
        "branch_code",
        "group1_slice",
        "group2_slice",
        "group1_x1",
        "group2_x1",
        "x_delta",
        "status",
    ]
)

# Verify that no historical source or previous
# evidence file changed during the audit.

for path in required:

    if sha256(path) != source_hashes[str(path)]:

        raise RuntimeError(
            "Source or prior evidence changed: "
            + str(path)
        )

summary = {
    "dataset":
        "COMEDK 2022 Round 3",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "source_and_prior_evidence_hashes":
        source_hashes,

    "numeric_reconciliation":
        "PASS",

    "csv_records":
        EXPECTED_ROWS,

    "csv_unique_colleges":
        EXPECTED_COLLEGES,

    "csv_unique_branch_codes":
        EXPECTED_BRANCHES,

    "occupied_physical_locations":
        len(header_results),

    "independently_verified_locations":
        len(resolved_locations),

    "independently_verified_branch_codes":
        len(verified_codes),

    "independently_resolved_records":
        sum(independent.values()),

    "branch_aware_matched_records":
        matched,

    "branch_aware_missing_records":
        missing,

    "branch_aware_extra_records":
        extra,

    "review_locations":
        review_locations,

    "header_status_counts":
        dict(status_counts),

    "rank_evidence_errors":
        rank_evidence_errors,

    "normalization_collisions":
        normalization_collisions,

    "cross_group_alignment_checked":
        len(alignment_rows),

    "cross_group_alignment_errors":
        alignment_errors,

    "same_group_branch_duplicates":
        same_group_duplicates,

    "geometry_diagnostics":
        geometry_diagnostics,

    "independent_semantic_validation":
        "PASS" if semantic_pass
        else "NEEDS_REVIEW",

    "database_equivalence":
        "PENDING",

    "header_crosswalk_evidence":
        str(header_output),

    "record_equivalence_evidence":
        str(record_output),

    "alignment_evidence":
        str(alignment_output),

    "source_csv_modified":
        False,

    "source_pdf_modified":
        False,

    "previous_evidence_modified":
        False,

    "database_writes":
        0,

    "publication":
        "NONE",

    "final_verdict":
        "NEEDS_REVIEW",

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
}

summary["verifier_version"] = 2
summary["explicit_course_alias"] = alias_evidence
summary["explicit_course_alias_count"] = 1
summary["alias_affected_records"] = 12
summary["prior_semantic_verifier_modified"] = False

with summary_output.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        summary,
        f,
        indent=2,
        ensure_ascii=False
    )

print("\n========== FINAL R3 SEMANTIC SUMMARY ==========")

print("CSV_RECORDS:", EXPECTED_ROWS)

print(
    "NUMERIC_RECONCILIATION: PASS"
)

print(
    "INDEPENDENTLY_VERIFIED_LOCATIONS:",
    len(resolved_locations)
)

print(
    "INDEPENDENTLY_VERIFIED_BRANCH_CODES:",
    len(verified_codes)
)

print(
    "BRANCH_AWARE_MATCHED_RECORDS:",
    matched
)

print(
    "BRANCH_AWARE_MISSING_RECORDS:",
    len(missing)
)

print(
    "BRANCH_AWARE_EXTRA_RECORDS:",
    len(extra)
)

print(
    "REVIEW_LOCATIONS:",
    len(review_locations)
)

print(
    "CROSS_GROUP_ALIGNMENT_ERRORS:",
    len(alignment_errors)
)

print(
    "SAME_GROUP_BRANCH_DUPLICATES:",
    len(same_group_duplicates)
)

print(
    "INDEPENDENT_SEMANTIC_VALIDATION:",
    summary["independent_semantic_validation"]
)

print("HEADER_CROSSWALK:", header_output)
print("RECORD_EQUIVALENCE:", record_output)
print("ALIGNMENT_EVIDENCE:", alignment_output)
print("SUMMARY_REPORT:", summary_output)

print("SOURCE_CSV_UNCHANGED: YES")
print("SOURCE_PDF_UNCHANGED: YES")
print("PREVIOUS_EVIDENCE_UNCHANGED: YES")
print("DATABASE_CONNECTION: NONE")
print("DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("FINAL_VERDICT: NEEDS_REVIEW")

sys.exit(
    0 if semantic_pass else 2
)