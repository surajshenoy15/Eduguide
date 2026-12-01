import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2024_Round3.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round3-official-20240909.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


numeric_files = sorted(
    verify_dir.glob(
        "comedk-2024-r3-pdf-numeric-records-v1-*.csv"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

if not numeric_files:
    raise RuntimeError(
        "Round 3 numeric evidence missing."
    )

numeric_path = numeric_files[0]


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:
    csv_rows = list(
        csv.DictReader(f)
    )


with numeric_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:
    pdf_rows = list(
        csv.DictReader(f)
    )


def norm(value):
    return " ".join(
        str(value or "")
        .strip()
        .split()
    )


def key(row):
    return (
        norm(
            row["college_code"]
        ).upper(),

        norm(
            row["category"]
        ).upper(),

        int(
            row["closing_rank"]
        ),
    )


csv_keys = Counter(
    key(row)
    for row in csv_rows
)

pdf_keys = Counter(
    key(row)
    for row in pdf_rows
)


extra_keys = (
    pdf_keys
    -
    csv_keys
)


extra_rows = [
    row
    for row in pdf_rows
    if extra_keys[
        key(row)
    ] > 0
]


# Consume multiplicities exactly.
remaining = extra_keys.copy()

filtered_extras = []

for row in extra_rows:

    k = key(row)

    if remaining[k] > 0:

        filtered_extras.append(
            row
        )

        remaining[k] -= 1


extra_rows = filtered_extras


print(
    "\n========================================"
)

print(
    " COMEDK 2024 R3 EXTRA-RANK DIAGNOSTIC"
)

print(
    "========================================"
)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "PDF_EXTRACTED_RECORDS:",
    len(pdf_rows)
)

print(
    "EXTRA_RECORDS:",
    len(extra_rows)
)

print(
    "CSV_PLUS_EXTRAS:",
    len(csv_rows)
    +
    len(extra_rows)
)

print(
    "NUMERIC_EVIDENCE:",
    numeric_path
)


# --------------------------------------------------
# Determine official-code mappings from rows that
# already match the CSV.
# --------------------------------------------------

csv_by_key = {
    key(row):
        row
    for row in csv_rows
}


known_mapping = defaultdict(
    lambda: {
        "internal_codes":
            set(),

        "internal_names":
            set(),

        "matched":
            0,
    }
)


matched_pdf_rows = []


for row in pdf_rows:

    k = key(row)

    if k not in csv_by_key:
        continue

    matched_pdf_rows.append(
        row
    )

    csv_row = csv_by_key[
        k
    ]

    official = norm(
        row[
            "official_course_code"
        ]
    )

    known_mapping[
        official
    ][
        "internal_codes"
    ].add(
        norm(
            csv_row[
                "branch_code"
            ]
        )
    )

    known_mapping[
        official
    ][
        "internal_names"
    ].add(
        norm(
            csv_row[
                "branch"
            ]
        )
    )

    known_mapping[
        official
    ][
        "matched"
    ] += 1


# --------------------------------------------------
# Group extras by official course column.
# --------------------------------------------------

extra_by_code = defaultdict(
    list
)


for row in extra_rows:

    extra_by_code[
        norm(
            row[
                "official_course_code"
            ]
        )
    ].append(
        row
    )


print(
    "\n========== EXTRAS BY OFFICIAL COURSE CODE =========="
)


for official in sorted(
    extra_by_code
):

    items = extra_by_code[
        official
    ]

    mapping = known_mapping.get(
        official
    )

    if mapping:

        internal_codes = "|".join(
            sorted(
                mapping[
                    "internal_codes"
                ]
            )
        )

        internal_names = "|".join(
            sorted(
                mapping[
                    "internal_names"
                ]
            )
        )

        matched_count = (
            mapping[
                "matched"
            ]
        )

    else:

        internal_codes = ""
        internal_names = ""
        matched_count = 0


    margins = [
        float(
            item[
                "nearest_margin"
            ]
        )
        for item in items
    ]

    deltas = [
        float(
            item[
                "nearest_delta"
            ]
        )
        for item in items
    ]


    print(
        "{} | EXTRA={} | CSV_MATCHED={} | "
        "INTERNAL_CODE={} | BRANCH={} | "
        "MIN_MARGIN={:.3f} | MAX_DELTA={:.3f}".format(
            official,
            len(items),
            matched_count,
            internal_codes or "UNMAPPED",
            internal_names or "UNMAPPED",
            min(margins),
            max(deltas),
        )
    )


print(
    "\nEXTRA_OFFICIAL_CODES:",
    len(
        extra_by_code
    )
)


extra_only_codes = sorted(
    set(
        extra_by_code
    )
    -
    set(
        known_mapping
    )
)


print(
    "EXTRA_ONLY_OFFICIAL_CODES:",
    (
        "|".join(
            extra_only_codes
        )
        if extra_only_codes
        else "NONE"
    )
)


# --------------------------------------------------
# Extra records by college.
# --------------------------------------------------

extra_colleges = Counter(
    row[
        "college_code"
    ]
    for row in extra_rows
)


print(
    "\n========== COLLEGES WITH MOST EXTRAS =========="
)


for college, count in (
    extra_colleges
    .most_common(
        25
    )
):

    print(
        "{}={}".format(
            college,
            count
        )
    )


print(
    "UNIQUE_EXTRA_COLLEGES:",
    len(
        extra_colleges
    )
)


# --------------------------------------------------
# Geometry strength.
# --------------------------------------------------

margins = [
    float(
        row[
            "nearest_margin"
        ]
    )
    for row in extra_rows
]


deltas = [
    float(
        row[
            "nearest_delta"
        ]
    )
    for row in extra_rows
]


strong = [
    row
    for row in extra_rows
    if (
        float(
            row[
                "nearest_margin"
            ]
        ) >= 20.0
        and
        float(
            row[
                "nearest_delta"
            ]
        ) <= 25.0
    )
]


print(
    "\n========== GEOMETRY QUALITY =========="
)

print(
    "EXTRA_MIN_MARGIN:",
    round(
        min(margins),
        3
    )
)

print(
    "EXTRA_MEDIAN_MARGIN:",
    round(
        sorted(
            margins
        )[
            len(margins) // 2
        ],
        3
    )
)

print(
    "EXTRA_MAX_NEAREST_DELTA:",
    round(
        max(deltas),
        3
    )
)

print(
    "STRONGLY_ALIGNED_EXTRAS:",
    len(strong)
)

print(
    "STRONGLY_ALIGNED_PERCENT:",
    round(
        100.0
        *
        len(strong)
        /
        len(extra_rows),
        2
    )
)


# --------------------------------------------------
# Print first 25 extras.
# --------------------------------------------------

print(
    "\n========== EXTRA RECORD EXAMPLES =========="
)


for row in extra_rows[:25]:

    print(
        "PAGE={} COLLEGE={} COURSE={} RANK={} "
        "X0={} TOP={} DELTA={} MARGIN={}".format(
            row[
                "page"
            ],
            row[
                "college_code"
            ],
            row[
                "official_course_code"
            ],
            row[
                "closing_rank"
            ],
            row[
                "rank_x0"
            ],
            row[
                "rank_top"
            ],
            row[
                "nearest_delta"
            ],
            row[
                "nearest_margin"
            ],
        )
    )


# --------------------------------------------------
# Direct PDF row-context inspection.
#
# For the first 15 extras, show every word on the
# same physical row. This lets us confirm whether the
# number appears in a genuine GM cutoff row.
# --------------------------------------------------

print(
    "\n========== DIRECT PDF ROW CONTEXT =========="
)


with pdfplumber.open(
    pdf_path
) as doc:

    for index, row in enumerate(
        extra_rows[:15],
        1
    ):

        page_no = int(
            row[
                "page"
            ]
        )

        target_top = float(
            row[
                "rank_top"
            ]
        )

        words = (
            doc.pages[
                page_no - 1
            ]
            .extract_words()
        )

        same_row = [
            word
            for word in words
            if abs(
                float(
                    word[
                        "top"
                    ]
                )
                -
                target_top
            ) <= 2.5
        ]

        same_row = sorted(
            same_row,
            key=lambda word:
                float(
                    word[
                        "x0"
                    ]
                )
        )

        context = " | ".join(
            "{}@{:.1f}".format(
                word[
                    "text"
                ],
                float(
                    word[
                        "x0"
                    ]
                )
            )
            for word in same_row
        )


        print(
            "\nEXTRA_SAMPLE={}".format(
                index
            )
        )

        print(
            "PAGE={} COLLEGE={} COURSE={} RANK={}".format(
                page_no,
                row[
                    "college_code"
                ],
                row[
                    "official_course_code"
                ],
                row[
                    "closing_rank"
                ],
            )
        )

        print(
            "ROW_CONTEXT:",
            context
        )


# --------------------------------------------------
# Decision indicators.
# --------------------------------------------------

all_strong = (
    len(strong)
    ==
    len(extra_rows)
)


print(
    "\n========== DIAGNOSTIC SUMMARY =========="
)

print(
    "CSV_ALL_FOUND_IN_PDF:",
    (
        "YES"
        if not (
            csv_keys
            -
            pdf_keys
        )
        else
        "NO"
    )
)

print(
    "EXTRA_COUNT:",
    len(
        extra_rows
    )
)

print(
    "POTENTIAL_TRUE_OFFICIAL_RECORDS:",
    (
        "YES"
        if all_strong
        else
        "REQUIRES_ROW_REVIEW"
    )
)

print(
    "SOURCE_CSV_MODIFIED: NO"
)

print(
    "DATABASE_WRITES: NONE"
)

print(
    "PUBLICATION: NONE"
)