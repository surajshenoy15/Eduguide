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


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2022_Round1.csv"
)

pdf_path = (
    root /
    "data/pdfs/pdfs/comedk/"
    "COMEDK ROUND 1 2022.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


EXPECTED_CSV_SHA = (
    "49eb50001682f62d17fedbdcc83ed76a"
    "96c91a83f3f78b54e0e32fc9e1767a0b"
)

EXPECTED_PDF_SHA = (
    "6d817296e0f5c4f61619ab13b5a9e667"
    "17f18dc6b3eb2aabdf765bb6724fc7f5"
)

EXPECTED_ROWS = 769
EXPECTED_GM = 592
EXPECTED_KKR = 177
EXPECTED_BRANCHES = 42

EXPECTED_PAGES = 24
PAGES_PER_BLOCK = 6

EXPECTED_COLUMNS_BY_BLOCK = {
    1: 13,
    2: 13,
    3: 12,
    4: 4,
}

DATA_X_MIN = 245.0
ROW_Y_TOLERANCE = 1.75

# Previous diagnostic showed false sub-clusters
# separated by only ~1.68 points because rank strings
# have different glyph widths.
#
# Real course columns are ~35-43 points apart.
COLUMN_CLUSTER_TOLERANCE = 6.0


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def norm(value):
    return " ".join(
        str(value or "")
        .replace("\n", " ")
        .strip()
        .split()
    )


def cy(word):
    return (
        float(word["top"])
        +
        float(word["bottom"])
    ) / 2.0


def normalize_category(value):

    value = (
        norm(value)
        .upper()
    )

    if value == "HKR":
        return "KKR"

    return value


def numeric_key(row):
    return (
        norm(
            row["college_code"]
        ).upper(),

        normalize_category(
            row["category"]
        ),

        int(
            row["closing_rank"]
        ),
    )


def cluster_values(
    values,
    tolerance
):

    values = sorted(
        values
    )

    clusters = []

    for value in values:

        if not clusters:

            clusters.append(
                [value]
            )

            continue


        center = statistics.median(
            clusters[-1]
        )


        if abs(
            value
            -
            center
        ) <= tolerance:

            clusters[-1].append(
                value
            )

        else:

            clusters.append(
                [value]
            )


    return clusters


# ==================================================
# SOURCE LOCK
# ==================================================

csv_sha = sha256(
    csv_path
)

pdf_sha = sha256(
    pdf_path
)


if csv_sha != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "2022 R1 CSV checksum mismatch."
    )

if pdf_sha != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "2022 R1 PDF checksum mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )


if len(csv_rows) != EXPECTED_ROWS:
    raise RuntimeError(
        "Expected 769 CSV rows."
    )


csv_categories = Counter(
    normalize_category(
        row["category"]
    )
    for row in csv_rows
)


if csv_categories != Counter({
    "GM": EXPECTED_GM,
    "KKR": EXPECTED_KKR,
}):
    raise RuntimeError(
        "Unexpected CSV category distribution."
    )


unique_branches = sorted({
    norm(
        row["branch_code"]
    )
    for row in csv_rows
})


if len(unique_branches) != EXPECTED_BRANCHES:
    raise RuntimeError(
        "Expected exactly 42 CSV branch codes."
    )


csv_counter = Counter(
    numeric_key(row)
    for row in csv_rows
)


if len(csv_counter) != EXPECTED_ROWS:
    raise RuntimeError(
        "CSV numeric keys are not unique."
    )


csv_by_key = {
    numeric_key(row): row
    for row in csv_rows
}


print(
    "\n========== SOURCE LOCK =========="
)

print(
    "CSV_SHA256:",
    csv_sha
)

print(
    "PDF_SHA256:",
    pdf_sha
)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "CSV_GM:",
    csv_categories["GM"]
)

print(
    "CSV_KKR:",
    csv_categories["KKR"]
)

print(
    "CSV_UNIQUE_BRANCH_CODES:",
    len(unique_branches)
)


# ==================================================
# EXTRACT ALL 769 OFFICIAL PDF CELLS
# ==================================================

cells = []

page_rows = {}

block_x1_values = defaultdict(
    list
)


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected {EXPECTED_PAGES} pages."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        college_words = [
            word
            for word in words
            if re.fullmatch(
                r"E\d{3}",
                word[
                    "text"
                ].strip()
            )
        ]


        category_words = [
            word
            for word in words
            if (
                word[
                    "text"
                ].strip()
                .upper()
                in {
                    "GM",
                    "HKR",
                }
            )
        ]


        rows = []


        for category_word in category_words:

            row_y = cy(
                category_word
            )


            college_candidates = [
                word
                for word in college_words
                if abs(
                    cy(word)
                    -
                    row_y
                )
                <=
                ROW_Y_TOLERANCE
            ]


            if len(
                college_candidates
            ) != 1:

                raise RuntimeError(
                    "Unable to uniquely associate "
                    f"college row on page {page_no}."
                )


            college_word = (
                college_candidates[
                    0
                ]
            )


            rows.append({
                "college_code":
                    college_word[
                        "text"
                    ]
                    .strip()
                    .upper(),

                "raw_category":
                    category_word[
                        "text"
                    ]
                    .strip()
                    .upper(),

                "category":
                    normalize_category(
                        category_word[
                            "text"
                        ]
                    ),

                "y":
                    row_y,
            })


        page_rows[
            page_no
        ] = rows


        numeric_words = [
            word
            for word in words
            if (
                re.fullmatch(
                    r"\d+",
                    word[
                        "text"
                    ].strip()
                )
                and
                float(
                    word["x0"]
                )
                >=
                DATA_X_MIN
            )
        ]


        for number_word in numeric_words:

            number_y = cy(
                number_word
            )


            matching_rows = [
                row
                for row in rows
                if abs(
                    row["y"]
                    -
                    number_y
                )
                <=
                ROW_Y_TOLERANCE
            ]


            # Ignore title/header/footer numbers.
            if not matching_rows:
                continue


            if len(
                matching_rows
            ) != 1:

                raise RuntimeError(
                    "Ambiguous numeric row association "
                    f"on page {page_no}."
                )


            row = (
                matching_rows[
                    0
                ]
            )


            block = (
                (
                    page_no - 1
                )
                //
                PAGES_PER_BLOCK
            ) + 1


            cell = {
                "page":
                    page_no,

                "block":
                    block,

                "college_code":
                    row[
                        "college_code"
                    ],

                "raw_category":
                    row[
                        "raw_category"
                    ],

                "category":
                    row[
                        "category"
                    ],

                "closing_rank":
                    int(
                        number_word[
                            "text"
                        ]
                    ),

                "x0":
                    float(
                        number_word[
                            "x0"
                        ]
                    ),

                "x1":
                    float(
                        number_word[
                            "x1"
                        ]
                    ),

                "y":
                    number_y,
            }


            cells.append(
                cell
            )


            block_x1_values[
                block
            ].append(
                cell[
                    "x1"
                ]
            )


print(
    "\n========== PDF CELL EXTRACTION =========="
)

print(
    "PDF_NONEMPTY_CELLS:",
    len(cells)
)


pdf_categories = Counter(
    cell[
        "category"
    ]
    for cell in cells
)


print(
    "PDF_GM:",
    pdf_categories["GM"]
)

print(
    "PDF_KKR:",
    pdf_categories["KKR"]
)


pdf_counter = Counter(
    (
        cell[
            "college_code"
        ],
        cell[
            "category"
        ],
        cell[
            "closing_rank"
        ],
    )
    for cell in cells
)


missing = list(
    (
        csv_counter
        -
        pdf_counter
    ).elements()
)


extra = list(
    (
        pdf_counter
        -
        csv_counter
    ).elements()
)


numeric_pass = (
    len(cells)
    ==
    EXPECTED_ROWS
    and
    pdf_categories
    ==
    Counter({
        "GM": EXPECTED_GM,
        "KKR": EXPECTED_KKR,
    })
    and
    len(missing)
    ==
    0
    and
    len(extra)
    ==
    0
)


print(
    "CSV_MISSING_FROM_PDF:",
    len(missing)
)

print(
    "PDF_EXTRA_RECORDS:",
    len(extra)
)

print(
    "NUMERIC_RECONCILIATION:",
    (
        "PASS"
        if numeric_pass
        else
        "NEEDS_REVIEW"
    )
)


if not numeric_pass:
    raise RuntimeError(
        "Previously proven numeric equivalence did not reproduce."
    )


# ==================================================
# DISCOVER REAL 42 PHYSICAL COURSE COLUMNS
# ==================================================

block_clusters = {}


print(
    "\n========== PHYSICAL COURSE COLUMN DISCOVERY =========="
)


for block in range(
    1,
    5
):

    clusters = cluster_values(
        block_x1_values[
            block
        ],
        COLUMN_CLUSTER_TOLERANCE
    )


    column_objects = []


    for index, cluster in enumerate(
        clusters,
        1
    ):

        column_objects.append({
            "block":
                block,

            "column":
                index,

            "center_x1":
                statistics.median(
                    cluster
                ),

            "min_x1":
                min(
                    cluster
                ),

            "max_x1":
                max(
                    cluster
                ),

            "cells":
                len(
                    cluster
                ),
        })


    block_clusters[
        block
    ] = column_objects


    expected = (
        EXPECTED_COLUMNS_BY_BLOCK[
            block
        ]
    )


    print(
        "BLOCK={} DISCOVERED_COLUMNS={} EXPECTED_COLUMNS={}".format(
            block,
            len(
                column_objects
            ),
            expected,
        )
    )


    for item in column_objects:

        print(
            "  COLUMN={:02d} CENTER_X1={:.2f} "
            "RANGE={:.2f}-{:.2f} CELLS={}".format(
                item[
                    "column"
                ],
                item[
                    "center_x1"
                ],
                item[
                    "min_x1"
                ],
                item[
                    "max_x1"
                ],
                item[
                    "cells"
                ],
            )
        )


column_count_pass = all(
    len(
        block_clusters[
            block
        ]
    )
    ==
    EXPECTED_COLUMNS_BY_BLOCK[
        block
    ]
    for block in range(
        1,
        5
    )
)


total_physical_columns = sum(
    len(
        block_clusters[
            block
        ]
    )
    for block in range(
        1,
        5
    )
)


print(
    "TOTAL_PHYSICAL_COLUMNS:",
    total_physical_columns
)

print(
    "PHYSICAL_COLUMN_COUNT_VALIDATION:",
    (
        "PASS"
        if (
            column_count_pass
            and
            total_physical_columns
            ==
            EXPECTED_BRANCHES
        )
        else
        "NEEDS_REVIEW"
    )
)


if not (
    column_count_pass
    and
    total_physical_columns
    ==
    EXPECTED_BRANCHES
):

    raise RuntimeError(
        "Physical course-column count does not equal 42."
    )


# ==================================================
# ASSIGN EVERY CELL TO ONE PHYSICAL COLUMN
# ==================================================

unassigned_cells = []


for cell in cells:

    candidates = []


    for column in block_clusters[
        cell[
            "block"
        ]
    ]:

        delta = abs(
            cell[
                "x1"
            ]
            -
            column[
                "center_x1"
            ]
        )


        if delta <= (
            COLUMN_CLUSTER_TOLERANCE
        ):

            candidates.append(
                (
                    delta,
                    column,
                )
            )


    if not candidates:

        unassigned_cells.append(
            cell
        )

        continue


    candidates.sort(
        key=lambda item:
            item[
                0
            ]
    )


    cell[
        "physical_column"
    ] = (
        candidates[
            0
        ][1][
            "column"
        ]
    )

    cell[
        "column_center_x1"
    ] = (
        candidates[
            0
        ][1][
            "center_x1"
        ]
    )

    cell[
        "column_x_delta"
    ] = (
        candidates[
            0
        ][0]
    )


print(
    "\nUNASSIGNED_CELLS:",
    len(
        unassigned_cells
    )
)


if unassigned_cells:

    raise RuntimeError(
        "One or more PDF cutoff cells could not "
        "be assigned to a physical course column."
    )


# ==================================================
# EXTRACT HEADER TEXT FOR EACH PHYSICAL COLUMN
# ==================================================

header_labels = {}


with pdfplumber.open(
    pdf_path
) as doc:

    for block in range(
        1,
        5
    ):

        first_page = (
            (
                block - 1
            )
            *
            PAGES_PER_BLOCK
            +
            1
        )


        words = (
            doc.pages[
                first_page - 1
            ]
            .extract_words()
        )


        header_words = [
            word
            for word in words
            if (
                55.0
                <=
                float(
                    word["top"]
                )
                <=
                110.0
                and
                float(
                    word["x0"]
                )
                >=
                DATA_X_MIN
            )
        ]


        columns = (
            block_clusters[
                block
            ]
        )


        # Rank values are approximately right-aligned.
        # Course-header center lies ~8 px left of x1.
        centers = [
            item[
                "center_x1"
            ]
            -
            8.0
            for item in columns
        ]


        for index, column in enumerate(
            columns
        ):

            center = (
                centers[
                    index
                ]
            )


            if index == 0:

                if len(centers) > 1:

                    half_gap = (
                        centers[
                            1
                        ]
                        -
                        center
                    ) / 2.0

                else:

                    half_gap = 25.0


                left = (
                    center
                    -
                    half_gap
                )

            else:

                left = (
                    centers[
                        index - 1
                    ]
                    +
                    center
                ) / 2.0


            if (
                index + 1
                ==
                len(
                    centers
                )
            ):

                if index > 0:

                    half_gap = (
                        center
                        -
                        centers[
                            index - 1
                        ]
                    ) / 2.0

                else:

                    half_gap = 25.0


                right = (
                    center
                    +
                    half_gap
                )

            else:

                right = (
                    center
                    +
                    centers[
                        index + 1
                    ]
                ) / 2.0


            selected = [
                word
                for word in header_words
                if (
                    left
                    <=
                    (
                        (
                            float(
                                word["x0"]
                            )
                            +
                            float(
                                word["x1"]
                            )
                        )
                        /
                        2.0
                    )
                    <
                    right
                )
            ]


            selected.sort(
                key=lambda word: (
                    float(
                        word["top"]
                    ),
                    float(
                        word["x0"]
                    ),
                )
            )


            label = norm(
                " ".join(
                    word[
                        "text"
                    ]
                    for word in selected
                )
            )


            header_labels[
                (
                    block,
                    column[
                        "column"
                    ],
                )
            ] = label


# ==================================================
# MAP OFFICIAL PHYSICAL COLUMN -> CSV BRANCH
# ==================================================

cluster_mapping = defaultdict(
    lambda: {
        "branch_codes":
            set(),

        "branch_names":
            set(),

        "records":
            0,

        "gm":
            0,

        "kkr":
            0,

        "x_deltas":
            [],
    }
)


branch_locations = defaultdict(
    set
)


equivalence_rows = []


for cell in cells:

    key = (
        cell[
            "college_code"
        ],
        cell[
            "category"
        ],
        cell[
            "closing_rank"
        ],
    )


    source = (
        csv_by_key[
            key
        ]
    )


    branch_code = norm(
        source[
            "branch_code"
        ]
    )


    branch_name = norm(
        source[
            "branch"
        ]
    )


    location = (
        cell[
            "block"
        ],
        cell[
            "physical_column"
        ],
    )


    item = (
        cluster_mapping[
            location
        ]
    )


    item[
        "branch_codes"
    ].add(
        branch_code
    )

    item[
        "branch_names"
    ].add(
        branch_name
    )

    item[
        "records"
    ] += 1

    item[
        cell[
            "category"
        ].lower()
    ] += 1

    item[
        "x_deltas"
    ].append(
        cell[
            "column_x_delta"
        ]
    )


    branch_locations[
        branch_code
    ].add(
        location
    )


    equivalence_rows.append({
        "page":
            cell[
                "page"
            ],

        "block":
            cell[
                "block"
            ],

        "physical_column":
            cell[
                "physical_column"
            ],

        "official_header":
            header_labels.get(
                location,
                ""
            ),

        "college_code":
            cell[
                "college_code"
            ],

        "raw_pdf_category":
            cell[
                "raw_category"
            ],

        "normalized_category":
            cell[
                "category"
            ],

        "closing_rank":
            cell[
                "closing_rank"
            ],

        "rank_x1":
            round(
                cell[
                    "x1"
                ],
                3
            ),

        "column_center_x1":
            round(
                cell[
                    "column_center_x1"
                ],
                3
            ),

        "column_x_delta":
            round(
                cell[
                    "column_x_delta"
                ],
                3
            ),

        "csv_branch_code":
            branch_code,

        "csv_branch_name":
            branch_name,
    })


# ==================================================
# CROSSWALK VALIDATION
# ==================================================

crosswalk_rows = []

physical_conflicts = []

branch_multi_column = []


print(
    "\n========== OFFICIAL PHYSICAL COLUMN -> CSV BRANCH =========="
)


for block in range(
    1,
    5
):

    for column in block_clusters[
        block
    ]:

        location = (
            block,
            column[
                "column"
            ],
        )


        item = (
            cluster_mapping[
                location
            ]
        )


        codes = sorted(
            item[
                "branch_codes"
            ]
        )

        names = sorted(
            item[
                "branch_names"
            ]
        )


        status = (
            "PASS"
            if (
                len(codes)
                ==
                1
                and
                len(names)
                ==
                1
            )
            else
            "REVIEW"
        )


        header = (
            header_labels.get(
                location,
                ""
            )
        )


        max_delta = (
            max(
                item[
                    "x_deltas"
                ]
            )
            if item[
                "x_deltas"
            ]
            else
            None
        )


        result = {
            "block":
                block,

            "physical_column":
                column[
                    "column"
                ],

            "column_center_x1":
                round(
                    column[
                        "center_x1"
                    ],
                    3
                ),

            "official_header":
                header,

            "internal_branch_codes":
                "|".join(
                    codes
                ),

            "internal_branch_names":
                "|".join(
                    names
                ),

            "records":
                item[
                    "records"
                ],

            "gm_records":
                item[
                    "gm"
                ],

            "kkr_records":
                item[
                    "kkr"
                ],

            "max_x_delta":
                (
                    round(
                        max_delta,
                        3
                    )
                    if max_delta
                    is not None
                    else ""
                ),

            "status":
                status,
        }


        crosswalk_rows.append(
            result
        )


        print(
            "BLOCK={} COLUMN={:02d} X1={:.2f} "
            "HEADER={!r} -> {} | {} | "
            "RECORDS={} GM={} KKR={} | {}".format(
                block,
                column[
                    "column"
                ],
                column[
                    "center_x1"
                ],
                header,
                "|".join(
                    codes
                ),
                "|".join(
                    names
                ),
                item[
                    "records"
                ],
                item[
                    "gm"
                ],
                item[
                    "kkr"
                ],
                status,
            )
        )


        if status != "PASS":

            physical_conflicts.append(
                result
            )


for branch_code, locations in sorted(
    branch_locations.items()
):

    if len(
        locations
    ) != 1:

        branch_multi_column.append({
            "branch_code":
                branch_code,

            "locations":
                sorted(
                    locations
                ),
        })


mapped_branch_codes = {
    row[
        "internal_branch_codes"
    ]
    for row in crosswalk_rows
    if row[
        "status"
    ]
    ==
    "PASS"
}


print(
    "\n========== CROSSWALK SUMMARY =========="
)

print(
    "PHYSICAL_COLUMNS:",
    len(
        crosswalk_rows
    )
)

print(
    "CSV_UNIQUE_BRANCH_CODES:",
    len(
        unique_branches
    )
)

print(
    "MAPPED_UNIQUE_BRANCH_CODES:",
    len(
        mapped_branch_codes
    )
)

print(
    "PHYSICAL_COLUMN_CONFLICTS:",
    len(
        physical_conflicts
    )
)

print(
    "BRANCHES_IN_MULTIPLE_PHYSICAL_COLUMNS:",
    len(
        branch_multi_column
    )
)


missing_branch_codes = sorted(
    set(
        unique_branches
    )
    -
    mapped_branch_codes
)


print(
    "UNMAPPED_CSV_BRANCH_CODES:",
    len(
        missing_branch_codes
    )
)


if missing_branch_codes:

    print(
        "UNMAPPED_BRANCH_LIST:",
        "|".join(
            missing_branch_codes
        )
    )


semantic_pass = (
    numeric_pass
    and
    total_physical_columns
    ==
    EXPECTED_BRANCHES
    and
    len(
        crosswalk_rows
    )
    ==
    EXPECTED_BRANCHES
    and
    len(
        physical_conflicts
    )
    ==
    0
    and
    len(
        branch_multi_column
    )
    ==
    0
    and
    len(
        mapped_branch_codes
    )
    ==
    EXPECTED_BRANCHES
    and
    len(
        missing_branch_codes
    )
    ==
    0
)


print(
    "SEMANTIC_VALIDATION:",
    (
        "PASS"
        if semantic_pass
        else
        "NEEDS_REVIEW"
    )
)


# ==================================================
# EVIDENCE
# ==================================================

stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


crosswalk_path = (
    verify_dir /
    (
        "comedk-2022-r1-course-crosswalk-v1-"
        + stamp
        + ".csv"
    )
)


with crosswalk_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "block",
        "physical_column",
        "column_center_x1",
        "official_header",
        "internal_branch_codes",
        "internal_branch_names",
        "records",
        "gm_records",
        "kkr_records",
        "max_x_delta",
        "status",
    ]


    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        crosswalk_rows
    )


equivalence_path = (
    verify_dir /
    (
        "comedk-2022-r1-cell-equivalence-v1-"
        + stamp
        + ".csv"
    )
)


with equivalence_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = list(
        equivalence_rows[
            0
        ].keys()
    )


    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        equivalence_rows
    )


summary_path = (
    verify_dir /
    (
        "comedk-2022-r1-semantic-summary-v1-"
        + stamp
        + ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2022 Round 1",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        EXPECTED_ROWS,

    "csv_gm":
        EXPECTED_GM,

    "csv_kkr":
        EXPECTED_KKR,

    "pdf_nonempty_cells":
        len(
            cells
        ),

    "numeric_reconciliation":
        (
            "PASS"
            if numeric_pass
            else
            "NEEDS_REVIEW"
        ),

    "physical_columns_by_block": {
        str(block):
            len(
                block_clusters[
                    block
                ]
            )
        for block in range(
            1,
            5
        )
    },

    "total_physical_columns":
        total_physical_columns,

    "expected_branch_codes":
        EXPECTED_BRANCHES,

    "mapped_branch_codes":
        len(
            mapped_branch_codes
        ),

    "physical_column_conflicts":
        len(
            physical_conflicts
        ),

    "branches_in_multiple_columns":
        len(
            branch_multi_column
        ),

    "unmapped_branch_codes":
        len(
            missing_branch_codes
        ),

    "semantic_validation":
        (
            "PASS"
            if semantic_pass
            else
            "NEEDS_REVIEW"
        ),

    "database_validation":
        "PENDING_FRESH_CHECK",

    "pdf_category_mapping":
        "HKR -> KKR",

    "source_csv_modified":
        False,

    "source_pdf_modified":
        False,

    "database_writes":
        0,

    "publication":
        "NONE",

    "final_verdict":
        "NEEDS_REVIEW",

    "crosswalk_evidence":
        str(
            crosswalk_path
        ),

    "cell_equivalence_evidence":
        str(
            equivalence_path
        ),

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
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


print(
    "\n========== FINAL 2022 R1 SEMANTIC SUMMARY =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_ROWS
)

print(
    "PDF_NONEMPTY_CELLS:",
    len(
        cells
    )
)

print(
    "NUMERIC_RECONCILIATION:",
    (
        "PASS"
        if numeric_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "TOTAL_PHYSICAL_COLUMNS:",
    total_physical_columns
)

print(
    "MAPPED_BRANCH_CODES:",
    len(
        mapped_branch_codes
    )
)

print(
    "PHYSICAL_COLUMN_CONFLICTS:",
    len(
        physical_conflicts
    )
)

print(
    "BRANCHES_IN_MULTIPLE_PHYSICAL_COLUMNS:",
    len(
        branch_multi_column
    )
)

print(
    "UNMAPPED_CSV_BRANCH_CODES:",
    len(
        missing_branch_codes
    )
)

print(
    "SEMANTIC_VALIDATION:",
    (
        "PASS"
        if semantic_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "CROSSWALK_EVIDENCE:",
    crosswalk_path
)

print(
    "CELL_EQUIVALENCE_EVIDENCE:",
    equivalence_path
)

print(
    "SUMMARY_REPORT:",
    summary_path
)

print(
    "SOURCE_CSV_MODIFIED: NO"
)

print(
    "SOURCE_PDF_MODIFIED: NO"
)

print(
    "DATABASE_WRITES: NONE"
)

print(
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)


if not semantic_pass:

    raise RuntimeError(
        "COMEDK 2022 R1 semantic validation requires review."
    )