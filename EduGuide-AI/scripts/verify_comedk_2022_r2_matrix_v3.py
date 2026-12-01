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
    "data/historical/COMEDK_2022_Round2.csv"
)

pdf_path = (
    root /
    "data/pdfs/pdfs/comedk/"
    "COMEDK ROUND 2 2022.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


EXPECTED_CSV_SHA = (
    "f046d458b0ceaf001e6fcfa4fe582f87"
    "914267cdca08d4367ce67cbc2dcfefbf"
)

EXPECTED_PDF_SHA = (
    "bc03d205a37839bf157ee2fd30225ef2"
    "d493178a4be318353828dca0f5afd393"
)

EXPECTED_ROWS = 390
EXPECTED_GM = 390
EXPECTED_COLLEGES = 98
EXPECTED_BRANCHES = 38
EXPECTED_PAGES = 8

ROW_Y_TOLERANCE = 1.75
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


def numeric_key(row):
    return (
        norm(
            row["college_code"]
        ).upper(),
        int(
            row["closing_rank"]
        ),
    )


def cluster_values(
    values,
    tolerance
):
    values = sorted(values)
    clusters = []

    for value in values:

        if not clusters:
            clusters.append([value])
            continue

        center = statistics.median(
            clusters[-1]
        )

        if abs(
            value - center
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

csv_sha = sha256(csv_path)
pdf_sha = sha256(pdf_path)


if csv_sha != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "2022 R2 CSV checksum mismatch."
    )


if pdf_sha != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "2022 R2 PDF checksum mismatch."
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
        "Expected exactly 390 CSV rows."
    )


categories = Counter(
    norm(
        row["category"]
    ).upper()
    for row in csv_rows
)


if categories != Counter({
    "GM": EXPECTED_GM
}):
    raise RuntimeError(
        "Expected all 390 CSV rows to be GM."
    )


unique_colleges = {
    norm(
        row["college_code"]
    ).upper()
    for row in csv_rows
}


unique_branches = {
    norm(
        row["branch_code"]
    )
    for row in csv_rows
}


if len(unique_colleges) != EXPECTED_COLLEGES:
    raise RuntimeError(
        "Expected 98 CSV colleges."
    )


if len(unique_branches) != EXPECTED_BRANCHES:
    raise RuntimeError(
        "Expected 38 CSV branches."
    )


csv_counter = Counter(
    numeric_key(row)
    for row in csv_rows
)


csv_duplicate_keys = sum(
    count - 1
    for count in csv_counter.values()
    if count > 1
)


if csv_duplicate_keys:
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
    categories["GM"]
)

print(
    "CSV_UNIQUE_COLLEGES:",
    len(unique_colleges)
)

print(
    "CSV_UNIQUE_BRANCH_CODES:",
    len(unique_branches)
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicate_keys
)


# ==================================================
# PDF IDENTITY
# ==================================================

with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected {EXPECTED_PAGES} pages, "
            f"found {len(doc.pages)}."
        )


    first_text = norm(
        " ".join(
            (
                doc.pages[index]
                .extract_text()
                or ""
            )
            for index in range(
                min(
                    3,
                    len(doc.pages)
                )
            )
        )
    )


lower = first_text.lower()


engineering = (
    "engineering"
    in lower
)

round2 = (
    "round 2"
    in lower
    or
    "round-2"
    in lower
    or
    "round2"
    in lower
)

phase2 = (
    "phase 2"
    in lower
    or
    "phase-2"
    in lower
    or
    "phase2"
    in lower
)

cutoff = (
    "cut off"
    in lower
    or
    "cut-off"
    in lower
    or
    "cutoff"
    in lower
)

general_merit = (
    "general merit"
    in lower
)

year_2022 = (
    "2022"
    in lower
    or
    re.search(
        r"\b\d{1,2}[./-]\d{1,2}[./-]22\b",
        first_text
    )
    is not None
)


print(
    "\n========== PDF IDENTITY =========="
)

print(
    "ENGINEERING:",
    str(engineering).upper()
)

print(
    "YEAR_2022:",
    str(year_2022).upper()
)

print(
    "ROUND_2:",
    str(round2).upper()
)

print(
    "PHASE_2:",
    str(phase2).upper()
)

print(
    "GENERAL_MERIT:",
    str(general_merit).upper()
)

print(
    "CUTOFF:",
    str(cutoff).upper()
)

print(
    "PDF_PAGES:",
    EXPECTED_PAGES
)

print(
    "IDENTITY_TEXT:",
    first_text[:500]
)


identity_pass = (
    engineering
    and
    year_2022
    and
    round2
    and
    phase2
    and
    general_merit
    and
    cutoff
)


if not identity_pass:
    raise RuntimeError(
        "2022 R2 official PDF identity failed."
    )


print(
    "PDF_IDENTITY: PASS"
)


# ==================================================
# EXTRACT GM TABLE ROWS FIRST
# ==================================================

page_rows = {}
page_sequences = {}

all_gm_words = []


with pdfplumber.open(
    pdf_path
) as doc:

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


        gm_words = [
            word
            for word in words
            if (
                word[
                    "text"
                ].strip()
                .upper()
                ==
                "GM"
            )
        ]


        all_gm_words.extend(
            gm_words
        )


        rows = []


        for gm_word in gm_words:

            row_y = cy(
                gm_word
            )


            candidates = sorted(
                (
                    abs(
                        cy(college_word)
                        -
                        row_y
                    ),
                    college_word,
                )
                for college_word
                in college_words
                if abs(
                    cy(college_word)
                    -
                    row_y
                )
                <=
                ROW_Y_TOLERANCE
            )


            if len(
                candidates
            ) != 1:

                raise RuntimeError(
                    "Unable to uniquely associate GM row "
                    f"with college on page {page_no}, "
                    f"y={row_y:.3f}, "
                    f"candidates={len(candidates)}"
                )


            college_word = (
                candidates[
                    0
                ][1]
            )


            rows.append({
                "college_code":
                    college_word[
                        "text"
                    ]
                    .strip()
                    .upper(),

                "y":
                    row_y,

                "gm_x1":
                    float(
                        gm_word[
                            "x1"
                        ]
                    ),
            })


        rows.sort(
            key=lambda item:
                item["y"]
        )


        page_rows[
            page_no
        ] = rows


        page_sequences[
            page_no
        ] = tuple(
            row[
                "college_code"
            ]
            for row in rows
        )


if not all_gm_words:
    raise RuntimeError(
        "No GM row tokens detected."
    )


CATEGORY_X_MAX = max(
    float(
        word["x1"]
    )
    for word in all_gm_words
)


DATA_X_MIN = (
    CATEGORY_X_MAX
    +
    5.0
)


print(
    "\n========== GM ROW GEOMETRY =========="
)

print(
    "CATEGORY_X_MAX:",
    round(
        CATEGORY_X_MAX,
        3
    )
)

print(
    "DATA_X_MIN:",
    round(
        DATA_X_MIN,
        3
    )
)


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    print(
        "PAGE={:02d} GM_ROWS={} UNIQUE_COLLEGES={}".format(
            page_no,
            len(
                page_rows[
                    page_no
                ]
            ),
            len({
                row[
                    "college_code"
                ]
                for row in page_rows[
                    page_no
                ]
            }),
        )
    )


# ==================================================
# V3: DISCOVER TWO COLLEGE GROUPS
#
# Pages 1-4 share one ordered college sequence.
# Pages 5-8 share a second ordered sequence.
#
# Each group spans four COURSE-SLICE pages.
# ==================================================

sequence_groups = defaultdict(list)


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    sequence_groups[
        page_sequences[
            page_no
        ]
    ].append(
        page_no
    )


groups = sorted(
    [
        {
            "pages":
                list(pages),

            "sequence":
                sequence,
        }
        for sequence, pages
        in sequence_groups.items()
    ],
    key=lambda item:
        item["pages"][0]
)


print(
    "\n========== COLLEGE GROUP DISCOVERY =========="
)

print(
    "DISCOVERED_COLLEGE_GROUPS:",
    len(groups)
)


if len(groups) != 2:
    raise RuntimeError(
        "Expected exactly two repeated college groups."
    )


for group_id, group in enumerate(
    groups,
    1
):

    group[
        "group"
    ] = group_id

    group[
        "colleges"
    ] = set(
        group[
            "sequence"
        ]
    )

    print(
        "GROUP_{}_PAGES: {}".format(
            group_id,
            ",".join(
                str(page)
                for page
                in group[
                    "pages"
                ]
            ),
        )
    )

    print(
        "GROUP_{}_COLLEGES: {}".format(
            group_id,
            len(
                group[
                    "colleges"
                ]
            ),
        )
    )


group1 = groups[0]
group2 = groups[1]


group1_pages = (
    group1[
        "pages"
    ]
)

group2_pages = (
    group2[
        "pages"
    ]
)


group1_colleges = (
    group1[
        "colleges"
    ]
)

group2_colleges = (
    group2[
        "colleges"
    ]
)


intersection = (
    group1_colleges
    &
    group2_colleges
)


union = (
    group1_colleges
    |
    group2_colleges
)


print(
    "GROUP_COLLEGE_INTERSECTION:",
    len(intersection)
)

print(
    "GROUP_COLLEGE_UNION:",
    len(union)
)


structure_errors = []


if group1_pages != [1, 2, 3, 4]:
    structure_errors.append(
        "GROUP_1_PAGES"
    )


if group2_pages != [5, 6, 7, 8]:
    structure_errors.append(
        "GROUP_2_PAGES"
    )


if len(group1_colleges) != 46:
    structure_errors.append(
        "GROUP_1_COLLEGE_COUNT"
    )


if len(group2_colleges) != 52:
    structure_errors.append(
        "GROUP_2_COLLEGE_COUNT"
    )


if intersection:
    structure_errors.append(
        "GROUP_INTERSECTION"
    )


if len(union) != EXPECTED_COLLEGES:
    structure_errors.append(
        "GROUP_UNION_COUNT"
    )


if union != unique_colleges:

    structure_errors.append(
        "GROUP_UNION_CSV_MISMATCH"
    )

    print(
        "GROUP_UNION_MISSING_FROM_PDF:",
        sorted(
            unique_colleges
            -
            union
        )
    )

    print(
        "GROUP_UNION_EXTRA_IN_PDF:",
        sorted(
            union
            -
            unique_colleges
        )
    )


structure_pass = (
    len(
        structure_errors
    )
    ==
    0
)


print(
    "COLLEGE_GROUP_STRUCTURE:",
    (
        "PASS"
        if structure_pass
        else
        "NEEDS_REVIEW"
    )
)


if not structure_pass:

    print(
        "STRUCTURE_ERRORS:",
        "|".join(
            structure_errors
        )
    )

    raise RuntimeError(
        "2022 R2 college-group structure failed."
    )


# ==================================================
# PAGE -> GROUP / COURSE-SLICE MAP
# ==================================================

page_to_group = {}
page_to_slice = {}


for group in groups:

    for course_slice, page_no in enumerate(
        group[
            "pages"
        ],
        1
    ):

        page_to_group[
            page_no
        ] = group[
            "group"
        ]

        page_to_slice[
            page_no
        ] = course_slice


print(
    "\n========== PAGE COURSE-SLICE MAP =========="
)


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    print(
        "PAGE={} GROUP={} COURSE_SLICE={}".format(
            page_no,
            page_to_group[
                page_no
            ],
            page_to_slice[
                page_no
            ],
        )
    )


# ==================================================
# EXTRACT ALL NON-EMPTY CUTOFF CELLS
#
# IMPORTANT:
# physical columns are now PAGE-specific.
# ==================================================

cells = []

page_x1 = defaultdict(list)

page_cell_counts = {}


with pdfplumber.open(
    pdf_path
) as doc:

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        rows = page_rows[
            page_no
        ]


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
                    word[
                        "x0"
                    ]
                )
                >=
                DATA_X_MIN
            )
        ]


        page_cells = []


        for number_word in numeric_words:

            number_y = cy(
                number_word
            )


            row_candidates = [
                row
                for row in rows
                if abs(
                    row[
                        "y"
                    ]
                    -
                    number_y
                )
                <=
                ROW_Y_TOLERANCE
            ]


            # Header/date values do not align with
            # a GM college row.
            if not row_candidates:
                continue


            if len(
                row_candidates
            ) != 1:

                raise RuntimeError(
                    "Ambiguous cutoff-to-row association "
                    f"on page {page_no}, "
                    f"y={number_y:.3f}."
                )


            row = (
                row_candidates[
                    0
                ]
            )


            cell = {
                "page":
                    page_no,

                "group":
                    page_to_group[
                        page_no
                    ],

                "course_slice":
                    page_to_slice[
                        page_no
                    ],

                "college_code":
                    row[
                        "college_code"
                    ],

                "category":
                    "GM",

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

                "row_y_delta":
                    abs(
                        row[
                            "y"
                        ]
                        -
                        number_y
                    ),
            }


            cells.append(
                cell
            )

            page_cells.append(
                cell
            )

            page_x1[
                page_no
            ].append(
                cell[
                    "x1"
                ]
            )


        page_cell_counts[
            page_no
        ] = len(
            page_cells
        )


print(
    "\n========== PDF CUTOFF CELL AUDIT =========="
)


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    print(
        "PAGE={:02d} GROUP={} SLICE={} "
        "NONEMPTY_CUTOFF_CELLS={}".format(
            page_no,
            page_to_group[
                page_no
            ],
            page_to_slice[
                page_no
            ],
            page_cell_counts[
                page_no
            ],
        )
    )


# ==================================================
# NUMERIC RECONCILIATION
# ==================================================

pdf_counter = Counter(
    (
        cell[
            "college_code"
        ],
        cell[
            "closing_rank"
        ],
    )
    for cell in cells
)


pdf_duplicate_keys = sum(
    count - 1
    for count in pdf_counter.values()
    if count > 1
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


matched = (
    EXPECTED_ROWS
    -
    len(missing)
)


print(
    "\n========== NUMERIC RECONCILIATION =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_ROWS
)

print(
    "PDF_NONEMPTY_CUTOFF_CELLS:",
    len(cells)
)

print(
    "MATCHED_RECORDS:",
    matched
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
    "PDF_DUPLICATE_NUMERIC_KEYS:",
    pdf_duplicate_keys
)


if missing:

    print(
        "MISSING_EXAMPLES:"
    )

    for item in missing[:25]:
        print(
            item
        )


if extra:

    print(
        "EXTRA_EXAMPLES:"
    )

    for item in extra[:25]:
        print(
            item
        )


numeric_pass = (
    len(cells)
    ==
    EXPECTED_ROWS
    and
    matched
    ==
    EXPECTED_ROWS
    and
    len(missing)
    ==
    0
    and
    len(extra)
    ==
    0
    and
    pdf_duplicate_keys
    ==
    0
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
        "2022 R2 official PDF numeric reconciliation failed."
    )


# ==================================================
# PAGE-SPECIFIC PHYSICAL COURSE COLUMNS
# ==================================================

page_columns = {}


print(
    "\n========== PAGE-SPECIFIC COURSE COLUMNS =========="
)


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    clusters = cluster_values(
        page_x1[
            page_no
        ],
        COLUMN_CLUSTER_TOLERANCE
    )


    columns = []


    for index, cluster in enumerate(
        clusters,
        1
    ):

        columns.append({
            "page":
                page_no,

            "group":
                page_to_group[
                    page_no
                ],

            "course_slice":
                page_to_slice[
                    page_no
                ],

            "physical_column":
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


    page_columns[
        page_no
    ] = columns


    print(
        "PAGE={} GROUP={} SLICE={} "
        "DISCOVERED_COLUMNS={}".format(
            page_no,
            page_to_group[
                page_no
            ],
            page_to_slice[
                page_no
            ],
            len(columns),
        )
    )


    for column in columns:

        print(
            "  COLUMN={:02d} CENTER_X1={:.2f} "
            "RANGE={:.2f}-{:.2f} CELLS={}".format(
                column[
                    "physical_column"
                ],
                column[
                    "center_x1"
                ],
                column[
                    "min_x1"
                ],
                column[
                    "max_x1"
                ],
                column[
                    "cells"
                ],
            )
        )


total_physical_locations = sum(
    len(
        page_columns[
            page_no
        ]
    )
    for page_no in range(
        1,
        EXPECTED_PAGES + 1
    )
)


print(
    "TOTAL_PAGE_PHYSICAL_COLUMNS:",
    total_physical_locations
)


# ==================================================
# ASSIGN CELLS TO PAGE-SPECIFIC COLUMN
# ==================================================

unassigned = []


for cell in cells:

    candidates = []


    for column in page_columns[
        cell[
            "page"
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


        if (
            delta
            <=
            COLUMN_CLUSTER_TOLERANCE
        ):

            candidates.append(
                (
                    delta,
                    column,
                )
            )


    if not candidates:

        unassigned.append(
            cell
        )

        continue


    candidates.sort(
        key=lambda item:
            item[0]
    )


    best_delta = (
        candidates[
            0
        ][0]
    )

    best_column = (
        candidates[
            0
        ][1]
    )


    cell[
        "physical_column"
    ] = (
        best_column[
            "physical_column"
        ]
    )

    cell[
        "column_center_x1"
    ] = (
        best_column[
            "center_x1"
        ]
    )

    cell[
        "column_x_delta"
    ] = (
        best_delta
    )


print(
    "UNASSIGNED_CELLS:",
    len(unassigned)
)


if unassigned:

    for cell in unassigned[:25]:
        print(
            "UNASSIGNED:",
            cell
        )

    raise RuntimeError(
        "One or more cutoff cells could not be "
        "assigned to a page-specific course column."
    )


# ==================================================
# APPROXIMATE OFFICIAL HEADER LABELS
#
# Labels are evidence only.
# Semantic truth is established by numeric
# equivalence to the locked CSV rows.
# ==================================================

header_labels = {}


with pdfplumber.open(
    pdf_path
) as doc:

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        header_words = [
            word
            for word in words
            if (
                45.0
                <=
                float(
                    word[
                        "top"
                    ]
                )
                <=
                130.0
                and
                float(
                    word[
                        "x0"
                    ]
                )
                >=
                DATA_X_MIN
            )
        ]


        columns = page_columns[
            page_no
        ]


        # Numerical cells are generally right aligned.
        # Offset gives an approximate text-column center.
        centers = [
            column[
                "center_x1"
            ]
            -
            8.0
            for column in columns
        ]


        for index, column in enumerate(
            columns
        ):

            center = centers[
                index
            ]


            if index == 0:

                if len(
                    centers
                ) > 1:

                    left = (
                        center
                        -
                        (
                            centers[
                                1
                            ]
                            -
                            center
                        )
                        /
                        2.0
                    )

                else:

                    left = (
                        center
                        -
                        25.0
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
                len(centers)
            ):

                if index > 0:

                    right = (
                        center
                        +
                        (
                            center
                            -
                            centers[
                                index - 1
                            ]
                        )
                        /
                        2.0
                    )

                else:

                    right = (
                        center
                        +
                        25.0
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
                                word[
                                    "x0"
                                ]
                            )
                            +
                            float(
                                word[
                                    "x1"
                                ]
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
                        word[
                            "top"
                        ]
                    ),
                    float(
                        word[
                            "x0"
                        ]
                    ),
                )
            )


            label = norm(
                " ".join(
                    word[
                        "text"
                    ]
                    for word
                    in selected
                )
            )


            location = (
                page_to_group[
                    page_no
                ],
                page_to_slice[
                    page_no
                ],
                column[
                    "physical_column"
                ],
            )


            header_labels[
                location
            ] = label


# ==================================================
# PAGE/GROUP/SLICE/COLUMN -> CSV BRANCH
# ==================================================

crosswalk = defaultdict(
    lambda: {
        "branch_codes":
            set(),

        "branch_names":
            set(),

        "records":
            0,

        "x_deltas":
            [],
    }
)


# branch -> group -> locations
branch_group_locations = defaultdict(
    lambda:
        defaultdict(
            set
        )
)


location_centers = {}

equivalence_rows = []


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    for column in page_columns[
        page_no
    ]:

        location = (
            column[
                "group"
            ],
            column[
                "course_slice"
            ],
            column[
                "physical_column"
            ],
        )

        location_centers[
            location
        ] = (
            column[
                "center_x1"
            ]
        )


for cell in cells:

    key = (
        cell[
            "college_code"
        ],
        cell[
            "closing_rank"
        ],
    )


    source = csv_by_key[
        key
    ]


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
            "group"
        ],
        cell[
            "course_slice"
        ],
        cell[
            "physical_column"
        ],
    )


    crosswalk[
        location
    ][
        "branch_codes"
    ].add(
        branch_code
    )


    crosswalk[
        location
    ][
        "branch_names"
    ].add(
        branch_name
    )


    crosswalk[
        location
    ][
        "records"
    ] += 1


    crosswalk[
        location
    ][
        "x_deltas"
    ].append(
        cell[
            "column_x_delta"
        ]
    )


    branch_group_locations[
        branch_code
    ][
        cell[
            "group"
        ]
    ].add(
        location
    )


    equivalence_rows.append({
        "page":
            cell[
                "page"
            ],

        "group":
            cell[
                "group"
            ],

        "course_slice":
            cell[
                "course_slice"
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

        "category":
            "GM",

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

mapped_branch_codes = set()


print(
    "\n========== PHYSICAL COLUMN -> CSV BRANCH =========="
)


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    group_id = page_to_group[
        page_no
    ]

    course_slice = page_to_slice[
        page_no
    ]


    for column in page_columns[
        page_no
    ]:

        location = (
            group_id,
            course_slice,
            column[
                "physical_column"
            ],
        )


        item = crosswalk[
            location
        ]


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


        if status == "PASS":
            mapped_branch_codes.add(
                codes[0]
            )


        result = {
            "page":
                page_no,

            "group":
                group_id,

            "course_slice":
                course_slice,

            "physical_column":
                column[
                    "physical_column"
                ],

            "column_center_x1":
                round(
                    column[
                        "center_x1"
                    ],
                    3
                ),

            "official_header":
                header_labels.get(
                    location,
                    ""
                ),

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

            "max_x_delta":
                (
                    round(
                        max(
                            item[
                                "x_deltas"
                            ]
                        ),
                        3
                    )
                    if item[
                        "x_deltas"
                    ]
                    else ""
                ),

            "status":
                status,
        }


        crosswalk_rows.append(
            result
        )


        print(
            "GROUP={} SLICE={} PAGE={} "
            "COLUMN={:02d} HEADER={!r} -> "
            "{} | {} | RECORDS={} | {}".format(
                group_id,
                course_slice,
                page_no,
                column[
                    "physical_column"
                ],
                result[
                    "official_header"
                ],
                result[
                    "internal_branch_codes"
                ],
                result[
                    "internal_branch_names"
                ],
                result[
                    "records"
                ],
                status,
            )
        )


        if status != "PASS":

            physical_conflicts.append(
                result
            )


# ==================================================
# SAME-GROUP DUPLICATE BRANCH PLACEMENTS
# ==================================================

same_group_duplicates = []


for branch_code in sorted(
    branch_group_locations
):

    groups_for_branch = (
        branch_group_locations[
            branch_code
        ]
    )


    for group_id in sorted(
        groups_for_branch
    ):

        locations = sorted(
            groups_for_branch[
                group_id
            ]
        )


        if len(
            locations
        ) > 1:

            same_group_duplicates.append({
                "branch_code":
                    branch_code,

                "group":
                    group_id,

                "locations":
                    locations,
            })


# ==================================================
# CROSS-GROUP ALIGNMENT
#
# If a branch exists in BOTH college groups,
# require:
#   1. same course-slice
#   2. approximately same physical X
#
# Physical column NUMBER itself is not compared.
# ==================================================

CROSS_GROUP_X_TOLERANCE = 8.0

cross_group_alignment_errors = []

cross_group_alignment_rows = []


for branch_code in sorted(
    branch_group_locations
):

    by_group = (
        branch_group_locations[
            branch_code
        ]
    )


    if (
        1 not in by_group
        or
        2 not in by_group
    ):
        continue


    locations1 = sorted(
        by_group[1]
    )

    locations2 = sorted(
        by_group[2]
    )


    # Same-group duplicates are already separately
    # reported. Do not invent an alignment match
    # when either side is ambiguous.
    if (
        len(locations1)
        !=
        1
        or
        len(locations2)
        !=
        1
    ):

        cross_group_alignment_errors.append({
            "branch_code":
                branch_code,

            "reason":
                "AMBIGUOUS_GROUP_LOCATION",

            "group1_locations":
                locations1,

            "group2_locations":
                locations2,
        })

        continue


    loc1 = locations1[0]
    loc2 = locations2[0]


    slice1 = loc1[1]
    slice2 = loc2[1]


    center1 = location_centers[
        loc1
    ]

    center2 = location_centers[
        loc2
    ]


    x_delta = abs(
        center1
        -
        center2
    )


    aligned = (
        slice1
        ==
        slice2
        and
        x_delta
        <=
        CROSS_GROUP_X_TOLERANCE
    )


    alignment_row = {
        "branch_code":
            branch_code,

        "group1_slice":
            slice1,

        "group2_slice":
            slice2,

        "group1_center_x1":
            round(
                center1,
                3
            ),

        "group2_center_x1":
            round(
                center2,
                3
            ),

        "x_delta":
            round(
                x_delta,
                3
            ),

        "status":
            (
                "PASS"
                if aligned
                else
                "REVIEW"
            ),
    }


    cross_group_alignment_rows.append(
        alignment_row
    )


    if not aligned:

        cross_group_alignment_errors.append(
            alignment_row
        )


missing_branch_codes = sorted(
    set(
        unique_branches
    )
    -
    mapped_branch_codes
)


print(
    "\n========== SEMANTIC CROSSWALK SUMMARY =========="
)

print(
    "MAPPED_BRANCH_CODES:",
    len(mapped_branch_codes)
)

print(
    "PHYSICAL_COLUMN_CONFLICTS:",
    len(physical_conflicts)
)

print(
    "SAME_GROUP_BRANCH_DUPLICATES:",
    len(same_group_duplicates)
)

print(
    "CROSS_GROUP_ALIGNMENT_CHECKED:",
    len(cross_group_alignment_rows)
)

print(
    "CROSS_GROUP_ALIGNMENT_ERRORS:",
    len(cross_group_alignment_errors)
)

print(
    "UNMAPPED_BRANCH_CODES:",
    len(missing_branch_codes)
)


if physical_conflicts:

    print(
        "PHYSICAL_CONFLICT_EXAMPLES:"
    )

    for item in physical_conflicts[:20]:
        print(
            item
        )


if same_group_duplicates:

    print(
        "SAME_GROUP_DUPLICATE_EXAMPLES:"
    )

    for item in same_group_duplicates[:20]:
        print(
            item
        )


if cross_group_alignment_errors:

    print(
        "CROSS_GROUP_ALIGNMENT_ERROR_EXAMPLES:"
    )

    for item in cross_group_alignment_errors[:20]:
        print(
            item
        )


if missing_branch_codes:

    print(
        "UNMAPPED_BRANCH_LIST:",
        "|".join(
            missing_branch_codes
        )
    )


semantic_pass = (
    structure_pass
    and
    numeric_pass
    and
    len(unassigned)
    ==
    0
    and
    len(mapped_branch_codes)
    ==
    EXPECTED_BRANCHES
    and
    len(physical_conflicts)
    ==
    0
    and
    len(same_group_duplicates)
    ==
    0
    and
    len(cross_group_alignment_errors)
    ==
    0
    and
    len(missing_branch_codes)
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
# V3 EVIDENCE FILES
# ==================================================

stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


crosswalk_path = (
    verify_dir /
    (
        "comedk-2022-r2-course-crosswalk-v3-"
        +
        stamp
        +
        ".csv"
    )
)


with crosswalk_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "group",
        "course_slice",
        "physical_column",
        "column_center_x1",
        "official_header",
        "internal_branch_codes",
        "internal_branch_names",
        "records",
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
        "comedk-2022-r2-cell-equivalence-v3-"
        +
        stamp
        +
        ".csv"
    )
)


with equivalence_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    writer = csv.DictWriter(
        f,
        fieldnames=list(
            equivalence_rows[
                0
            ].keys()
        )
    )

    writer.writeheader()

    writer.writerows(
        equivalence_rows
    )


alignment_path = (
    verify_dir /
    (
        "comedk-2022-r2-cross-group-alignment-v3-"
        +
        stamp
        +
        ".csv"
    )
)


with alignment_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "branch_code",
        "group1_slice",
        "group2_slice",
        "group1_center_x1",
        "group2_center_x1",
        "x_delta",
        "status",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        cross_group_alignment_rows
    )


summary_path = (
    verify_dir /
    (
        "comedk-2022-r2-verification-summary-v3-"
        +
        stamp
        +
        ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2022 Round 2",

    "official_round_description":
        "Round 2 Phase 2 - General Merit seats",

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

    "csv_unique_colleges":
        EXPECTED_COLLEGES,

    "csv_unique_branch_codes":
        EXPECTED_BRANCHES,

    "pdf_identity":
        "PASS",

    "discovered_college_groups":
        len(groups),

    "group_1_pages":
        group1_pages,

    "group_1_colleges":
        len(
            group1_colleges
        ),

    "group_2_pages":
        group2_pages,

    "group_2_colleges":
        len(
            group2_colleges
        ),

    "group_college_intersection":
        len(
            intersection
        ),

    "group_college_union":
        len(
            union
        ),

    "college_group_structure":
        (
            "PASS"
            if structure_pass
            else
            "NEEDS_REVIEW"
        ),

    "pdf_nonempty_cutoff_cells":
        len(cells),

    "matched_records":
        matched,

    "csv_missing_from_pdf":
        len(missing),

    "pdf_extra_records":
        len(extra),

    "pdf_duplicate_numeric_keys":
        pdf_duplicate_keys,

    "numeric_reconciliation":
        (
            "PASS"
            if numeric_pass
            else
            "NEEDS_REVIEW"
        ),

    "total_page_physical_columns":
        total_physical_locations,

    "mapped_branch_codes":
        len(
            mapped_branch_codes
        ),

    "physical_column_conflicts":
        len(
            physical_conflicts
        ),

    "same_group_branch_duplicates":
        len(
            same_group_duplicates
        ),

    "cross_group_alignment_checked":
        len(
            cross_group_alignment_rows
        ),

    "cross_group_alignment_errors":
        len(
            cross_group_alignment_errors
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

    "cross_group_alignment_evidence":
        str(
            alignment_path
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
    "\n========== FINAL 2022 R2 V3 SUMMARY =========="
)

print(
    "DISCOVERED_COLLEGE_GROUPS:",
    len(groups)
)

print(
    "GROUP_1_COLLEGES:",
    len(
        group1_colleges
    )
)

print(
    "GROUP_2_COLLEGES:",
    len(
        group2_colleges
    )
)

print(
    "GROUP_COLLEGE_INTERSECTION:",
    len(
        intersection
    )
)

print(
    "GROUP_COLLEGE_UNION:",
    len(
        union
    )
)

print(
    "COLLEGE_GROUP_STRUCTURE:",
    (
        "PASS"
        if structure_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "PDF_NONEMPTY_CUTOFF_CELLS:",
    len(cells)
)

print(
    "MATCHED_RECORDS:",
    matched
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
    "PDF_DUPLICATE_NUMERIC_KEYS:",
    pdf_duplicate_keys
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
    "SAME_GROUP_BRANCH_DUPLICATES:",
    len(
        same_group_duplicates
    )
)

print(
    "CROSS_GROUP_ALIGNMENT_ERRORS:",
    len(
        cross_group_alignment_errors
    )
)

print(
    "UNMAPPED_BRANCH_CODES:",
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
    "CROSS_GROUP_ALIGNMENT_EVIDENCE:",
    alignment_path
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
        "COMEDK 2022 R2 V3 semantic validation requires review."
    )