import csv
import hashlib
import re
import statistics
import sys
from collections import Counter, defaultdict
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


EXPECTED_CSV_SHA = (
    "49eb50001682f62d17fedbdcc83ed76a"
    "96c91a83f3f78b54e0e32fc9e1767a0b"
)

EXPECTED_PDF_SHA = (
    "6d817296e0f5c4f61619ab13b5a9e667"
    "17f18dc6b3eb2aabdf765bb6724fc7f5"
)

EXPECTED_CSV_ROWS = 769
EXPECTED_GM = 592
EXPECTED_KKR = 177

EXPECTED_PAGES = 24
EXPECTED_BLOCKS = 4
PAGES_PER_BLOCK = 6
EXPECTED_COLLEGES = 123

ROW_Y_TOLERANCE = 1.75

# Numeric cutoff matrix begins to the right
# of Seat Category around x=245.
DATA_X_MIN = 245.0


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


if len(csv_rows) != EXPECTED_CSV_ROWS:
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
        "Unexpected CSV category distribution: "
        + repr(csv_categories)
    )


csv_numeric = Counter(
    (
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
    for row in csv_rows
)


csv_numeric_dupes = sum(
    count - 1
    for count in csv_numeric.values()
    if count > 1
)


if csv_numeric_dupes:
    raise RuntimeError(
        "CSV numeric keys are not unique."
    )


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
    "CSV_NUMERIC_DUPLICATES:",
    csv_numeric_dupes
)


# ==================================================
# PDF PHYSICAL EXTRACTION
# ==================================================

page_rows = {}

page_cells = {}

page_cell_category_counts = {}

block_anchor_values = defaultdict(
    list
)


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected {EXPECTED_PAGES} pages, "
            f"found {len(doc.pages)}."
        )


    print(
        "\nPDF_PAGES:",
        len(doc.pages)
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


        # ----------------------------------------------
        # Build actual table rows using category Y
        # and corresponding college code.
        # ----------------------------------------------

        rows = []


        for category_word in category_words:

            category_y = cy(
                category_word
            )


            college_candidates = sorted(
                (
                    abs(
                        cy(college_word)
                        -
                        category_y
                    ),
                    college_word,
                )
                for college_word
                in college_words
                if abs(
                    cy(college_word)
                    -
                    category_y
                )
                <=
                ROW_Y_TOLERANCE
            )


            if len(
                college_candidates
            ) != 1:

                raise RuntimeError(
                    "Unable to uniquely associate "
                    f"category row on page {page_no}: "
                    f"{category_word['text']} "
                    f"at y={category_y:.3f}; "
                    f"college_candidates="
                    f"{len(college_candidates)}"
                )


            college_word = (
                college_candidates[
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
                    category_y,
            })


        rows.sort(
            key=lambda item:
                item["y"]
        )


        # ----------------------------------------------
        # Every pure number in the matrix data region
        # must align with exactly one physical GM/HKR
        # row. Each non-empty cell = one cutoff record.
        # ----------------------------------------------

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


        cells = []


        for numeric_word in numeric_words:

            number_y = cy(
                numeric_word
            )


            row_candidates = sorted(
                (
                    abs(
                        row["y"]
                        -
                        number_y
                    ),
                    row,
                )
                for row in rows
                if abs(
                    row["y"]
                    -
                    number_y
                )
                <=
                ROW_Y_TOLERANCE
            )


            # Header/footer numbers are ignored because
            # they do not align to an actual GM/HKR row.
            if not row_candidates:
                continue


            if len(
                row_candidates
            ) != 1:

                raise RuntimeError(
                    "Numeric cell has ambiguous physical "
                    f"row association on page {page_no}: "
                    f"{numeric_word['text']} "
                    f"y={number_y:.3f}"
                )


            row = (
                row_candidates[
                    0
                ][1]
            )


            cell = {
                "page":
                    page_no,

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
                        numeric_word[
                            "text"
                        ]
                    ),

                "x0":
                    float(
                        numeric_word[
                            "x0"
                        ]
                    ),

                # Right edge is much more stable than
                # x0 because rank digit lengths vary.
                "x1":
                    float(
                        numeric_word[
                            "x1"
                        ]
                    ),

                "y":
                    number_y,

                "row_y_delta":
                    row_candidates[
                        0
                    ][0],
            }


            cells.append(
                cell
            )


            block_no = (
                (
                    page_no - 1
                )
                //
                PAGES_PER_BLOCK
            ) + 1


            block_anchor_values[
                block_no
            ].append(
                cell["x1"]
            )


        page_rows[
            page_no
        ] = rows

        page_cells[
            page_no
        ] = cells

        page_cell_category_counts[
            page_no
        ] = Counter(
            cell["category"]
            for cell in cells
        )


# ==================================================
# PAGE ROW AUDIT
# ==================================================

print(
    "\n========== PAGE ROW / CELL AUDIT =========="
)


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    rows = page_rows[
        page_no
    ]

    cells = page_cells[
        page_no
    ]


    raw_categories = Counter(
        row[
            "raw_category"
        ]
        for row in rows
    )


    cell_categories = (
        page_cell_category_counts[
            page_no
        ]
    )


    print(
        "PAGE={:02d} ROWS={} GM_ROWS={} HKR_ROWS={} "
        "CUTOFF_CELLS={} GM_CELLS={} KKR_CELLS={}".format(
            page_no,
            len(rows),
            raw_categories[
                "GM"
            ],
            raw_categories[
                "HKR"
            ],
            len(cells),
            cell_categories[
                "GM"
            ],
            cell_categories[
                "KKR"
            ],
        )
    )


# ==================================================
# FOUR-BLOCK REPETITION VALIDATION
# ==================================================

print(
    "\n========== FOUR-BLOCK STRUCTURE =========="
)


block_summaries = []

block_sequence_errors = []


for block_no in range(
    1,
    EXPECTED_BLOCKS + 1
):

    start_page = (
        (
            block_no - 1
        )
        *
        PAGES_PER_BLOCK
        +
        1
    )

    end_page = (
        start_page
        +
        PAGES_PER_BLOCK
        -
        1
    )


    block_rows = []

    block_cells = []


    for page_no in range(
        start_page,
        end_page + 1
    ):

        block_rows.extend(
            page_rows[
                page_no
            ]
        )

        block_cells.extend(
            page_cells[
                page_no
            ]
        )


    gm_rows = sum(
        1
        for row in block_rows
        if row[
            "raw_category"
        ]
        ==
        "GM"
    )


    hkr_rows = sum(
        1
        for row in block_rows
        if row[
            "raw_category"
        ]
        ==
        "HKR"
    )


    unique_colleges = {
        row[
            "college_code"
        ]
        for row in block_rows
    }


    cell_categories = Counter(
        cell[
            "category"
        ]
        for cell in block_cells
    )


    summary = {
        "block":
            block_no,

        "pages":
            f"{start_page}-{end_page}",

        "rows":
            len(block_rows),

        "gm_rows":
            gm_rows,

        "hkr_rows":
            hkr_rows,

        "unique_colleges":
            len(
                unique_colleges
            ),

        "cells":
            len(
                block_cells
            ),

        "gm_cells":
            cell_categories[
                "GM"
            ],

        "kkr_cells":
            cell_categories[
                "KKR"
            ],
    }


    block_summaries.append(
        summary
    )


    print(
        "BLOCK={} PAGES={} ROWS={} GM_ROWS={} "
        "HKR_ROWS={} UNIQUE_COLLEGES={} "
        "NONEMPTY_CELLS={} GM_CELLS={} KKR_CELLS={}".format(
            summary[
                "block"
            ],
            summary[
                "pages"
            ],
            summary[
                "rows"
            ],
            summary[
                "gm_rows"
            ],
            summary[
                "hkr_rows"
            ],
            summary[
                "unique_colleges"
            ],
            summary[
                "cells"
            ],
            summary[
                "gm_cells"
            ],
            summary[
                "kkr_cells"
            ],
        )
    )


# Compare corresponding pages:
#
#   1 == 7 == 13 == 19
#   2 == 8 == 14 == 20
#   ...
#
# based on ordered college/category rows.

for offset in range(
    PAGES_PER_BLOCK
):

    reference_page = (
        1 + offset
    )


    reference_sequence = [
        (
            row[
                "college_code"
            ],
            row[
                "raw_category"
            ],
        )
        for row in page_rows[
            reference_page
        ]
    ]


    comparison_pages = []


    for block_no in range(
        2,
        EXPECTED_BLOCKS + 1
    ):

        page_no = (
            (
                block_no - 1
            )
            *
            PAGES_PER_BLOCK
            +
            offset
            +
            1
        )


        current_sequence = [
            (
                row[
                    "college_code"
                ],
                row[
                    "raw_category"
                ],
            )
            for row in page_rows[
                page_no
            ]
        ]


        same = (
            current_sequence
            ==
            reference_sequence
        )


        comparison_pages.append(
            f"{page_no}:{'PASS' if same else 'FAIL'}"
        )


        if not same:

            block_sequence_errors.append({
                "reference_page":
                    reference_page,

                "comparison_page":
                    page_no,
            })


    print(
        "PAGE_PATTERN_REFERENCE={} COMPARISONS={}".format(
            reference_page,
            "|".join(
                comparison_pages
            ),
        )
    )


block_structure_pass = (
    len(
        block_sequence_errors
    )
    ==
    0
    and
    all(
        item[
            "rows"
        ]
        ==
        246
        and
        item[
            "gm_rows"
        ]
        ==
        EXPECTED_COLLEGES
        and
        item[
            "hkr_rows"
        ]
        ==
        EXPECTED_COLLEGES
        and
        item[
            "unique_colleges"
        ]
        ==
        EXPECTED_COLLEGES
        for item in block_summaries
    )
)


print(
    "BLOCK_SEQUENCE_ERRORS:",
    len(
        block_sequence_errors
    )
)

print(
    "FOUR_BLOCK_STRUCTURE:",
    (
        "PASS"
        if block_structure_pass
        else
        "NEEDS_REVIEW"
    )
)


# ==================================================
# CUTOFF COLUMN ANCHOR DISCOVERY
# ==================================================

def cluster_values(
    values,
    tolerance=1.5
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


        current_center = (
            statistics.median(
                clusters[-1]
            )
        )


        if abs(
            value
            -
            current_center
        ) <= tolerance:

            clusters[-1].append(
                value
            )

        else:

            clusters.append(
                [value]
            )


    return clusters


print(
    "\n========== MATRIX CUTOFF COLUMN ANCHORS =========="
)


block_anchors = {}


with pdfplumber.open(
    pdf_path
) as doc:

    for block_no in range(
        1,
        EXPECTED_BLOCKS + 1
    ):

        clusters = cluster_values(
            block_anchor_values[
                block_no
            ]
        )


        anchors = [
            {
                "x1":
                    statistics.median(
                        cluster
                    ),

                "cells":
                    len(
                        cluster
                    ),
            }
            for cluster in clusters
        ]


        block_anchors[
            block_no
        ] = anchors


        print(
            "\nBLOCK={} ANCHOR_COUNT={}".format(
                block_no,
                len(
                    anchors
                ),
            )
        )


        first_page_no = (
            (
                block_no - 1
            )
            *
            PAGES_PER_BLOCK
            +
            1
        )


        header_words = [
            word
            for word in (
                doc.pages[
                    first_page_no - 1
                ]
                .extract_words()
            )
            if (
                55.0
                <=
                float(
                    word[
                        "top"
                    ]
                )
                <=
                110.0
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


        anchor_positions = [
            item[
                "x1"
            ]
            for item in anchors
        ]


        for index, anchor in enumerate(
            anchors
        ):

            x = anchor[
                "x1"
            ]


            if index == 0:

                left = (
                    DATA_X_MIN
                )

            else:

                left = (
                    (
                        anchor_positions[
                            index - 1
                        ]
                        +
                        x
                    )
                    /
                    2.0
                )


            if index + 1 == len(
                anchors
            ):

                right = (
                    x
                    +
                    25.0
                )

            else:

                right = (
                    (
                        x
                        +
                        anchor_positions[
                            index + 1
                        ]
                    )
                    /
                    2.0
                )


            label_words = [
                word
                for word
                in header_words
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


            label_words.sort(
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
                    in label_words
                )
            )


            print(
                "ANCHOR={:02d} X1={:.2f} CELLS={} "
                "HEADER={!r}".format(
                    index + 1,
                    x,
                    anchor[
                        "cells"
                    ],
                    label,
                )
            )


# ==================================================
# NUMERIC PDF <-> CSV RECONCILIATION
# ==================================================

all_cells = []


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    all_cells.extend(
        page_cells[
            page_no
        ]
    )


pdf_numeric = Counter(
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
    for cell in all_cells
)


pdf_categories = Counter(
    cell[
        "category"
    ]
    for cell in all_cells
)


pdf_duplicate_numeric_keys = sum(
    count - 1
    for count in pdf_numeric.values()
    if count > 1
)


missing = list(
    (
        csv_numeric
        -
        pdf_numeric
    ).elements()
)


extra = list(
    (
        pdf_numeric
        -
        csv_numeric
    ).elements()
)


matched = (
    EXPECTED_CSV_ROWS
    -
    len(
        missing
    )
)


print(
    "\n========== PDF NUMERIC CELL RECONCILIATION =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_CSV_ROWS
)

print(
    "PDF_NONEMPTY_CUTOFF_CELLS:",
    len(
        all_cells
    )
)

print(
    "PDF_GM_CELLS:",
    pdf_categories[
        "GM"
    ]
)

print(
    "PDF_KKR_CELLS:",
    pdf_categories[
        "KKR"
    ]
)

print(
    "MATCHED_RECORDS:",
    matched
)

print(
    "CSV_MISSING_FROM_PDF:",
    len(
        missing
    )
)

print(
    "PDF_EXTRA_RECORDS:",
    len(
        extra
    )
)

print(
    "PDF_DUPLICATE_NUMERIC_KEYS:",
    pdf_duplicate_numeric_keys
)


if missing:

    print(
        "\nMISSING EXAMPLES:"
    )

    for item in missing[:25]:
        print(item)


if extra:

    print(
        "\nEXTRA EXAMPLES:"
    )

    for item in extra[:25]:
        print(item)


numeric_pass = (
    block_structure_pass
    and
    len(
        all_cells
    )
    ==
    EXPECTED_CSV_ROWS
    and
    pdf_categories
    ==
    Counter({
        "GM": EXPECTED_GM,
        "KKR": EXPECTED_KKR,
    })
    and
    matched
    ==
    EXPECTED_CSV_ROWS
    and
    len(
        missing
    )
    ==
    0
    and
    len(
        extra
    )
    ==
    0
    and
    pdf_duplicate_numeric_keys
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


print(
    "\n========== FINAL MATRIX DIAGNOSTIC =========="
)

print(
    "DETECTED_FORMAT=FOUR_BLOCK_COURSE_MATRIX"
)

print(
    "PDF_CATEGORY_HKR_NORMALIZED_TO_CSV_KKR=YES"
)

print(
    "FOUR_BLOCK_STRUCTURE="
    + (
        "PASS"
        if block_structure_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "PDF_NUMERIC_RECONCILIATION="
    + (
        "PASS"
        if numeric_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "SOURCE_CSV_MODIFIED=NO"
)

print(
    "SOURCE_PDF_MODIFIED=NO"
)

print(
    "DATABASE_WRITES=NONE"
)

print(
    "PUBLICATION=NONE"
)

print(
    "FINAL_VERDICT=NEEDS_REVIEW"
)


if not block_structure_pass:

    raise RuntimeError(
        "2022 R1 four-block matrix structure requires review."
    )


if not numeric_pass:

    raise RuntimeError(
        "2022 R1 PDF numeric-cell reconciliation requires review."
    )