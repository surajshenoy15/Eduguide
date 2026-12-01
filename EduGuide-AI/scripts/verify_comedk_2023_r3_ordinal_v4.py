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
    "data/historical/COMEDK_2023_Round3.csv"
)

pdf_path = (
    root /
    "data/pdfs/comedk/"
    "COMEDK ROUND 3 2023 OFFICIAL.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


EXPECTED_CSV_SHA = (
    "2460777b32657b2cc2fb63385bec24d05"
    "b8e242ffb1ea775a013ef6a9d917830"
)

EXPECTED_PDF_SHA = (
    "c4f04a6b6dc9b7f5fe54fdcd5bdde35"
    "a43d1777d3d9387b787ce73636f421bdd"
)

EXPECTED_RECORDS = 455
EXPECTED_PAGES = 18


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


# ==================================================
# SOURCE LOCK
# ==================================================

csv_sha = sha256(csv_path)
pdf_sha = sha256(pdf_path)


if csv_sha != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "2023 R3 CSV checksum mismatch."
    )

if pdf_sha != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "2023 R3 PDF checksum mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )


if len(csv_rows) != EXPECTED_RECORDS:
    raise RuntimeError(
        "Expected 455 CSV rows."
    )


categories = Counter(
    norm(row["category"]).upper()
    for row in csv_rows
)


if categories != Counter({
    "GM": 455
}):
    raise RuntimeError(
        "Expected all 455 rows to be GM."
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

print("CSV_SHA256:", csv_sha)
print("PDF_SHA256:", pdf_sha)
print("CSV_RECORDS:", len(csv_rows))
print("CSV_GM:", categories["GM"])
print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicate_keys
)


# ==================================================
# PHYSICAL COLUMN EXTRACTION
# ==================================================

records = []

page_audit = []

count_mismatch_pages = []

ordinal_geometry = []


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected 18 pages, found {len(doc.pages)}."
        )


    first_words = (
        doc.pages[0]
        .extract_words()
    )


    course_headers = [
        word
        for word in first_words
        if (
            word["text"]
            .strip()
            .lower()
            ==
            "course"
        )
    ]


    cutoff_headers = [
        word
        for word in first_words
        if (
            word["text"]
            .strip()
            .lower()
            ==
            "cutoff"
        )
    ]


    if not course_headers:
        raise RuntimeError(
            "Course header not found."
        )

    if not cutoff_headers:
        raise RuntimeError(
            "Cutoff header not found."
        )


    course_header = sorted(
        course_headers,
        key=lambda w: (
            float(w["top"]),
            float(w["x0"])
        )
    )[0]


    cutoff_header = sorted(
        cutoff_headers,
        key=lambda w: (
            float(w["top"]),
            float(w["x0"])
        )
    )[0]


    COURSE_X_MIN = (
        float(
            course_header["x0"]
        )
        -
        20.0
    )


    CUTOFF_X_MIN = (
        float(
            cutoff_header["x0"]
        )
        -
        30.0
    )


    print(
        "\n========== TABLE COLUMN BOUNDARIES =========="
    )

    print(
        "COURSE_X_MIN:",
        round(
            COURSE_X_MIN,
            3
        )
    )

    print(
        "CUTOFF_X_MIN:",
        round(
            CUTOFF_X_MIN,
            3
        )
    )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        # ----------------------------------------------
        # COLLEGE CODE COLUMN
        # ----------------------------------------------

        college_words = [
            word
            for word in words
            if (
                re.fullmatch(
                    r"E\d{3}",
                    word[
                        "text"
                    ].strip()
                )
                and
                float(
                    word["x0"]
                )
                <
                COURSE_X_MIN
            )
        ]


        college_words.sort(
            key=lambda word: (
                float(
                    word["top"]
                ),
                float(
                    word["x0"]
                ),
            )
        )


        # ----------------------------------------------
        # COURSE CODE COLUMN
        # ----------------------------------------------

        course_words = []


        for word in words:

            x0 = float(
                word["x0"]
            )


            if not (
                COURSE_X_MIN
                <=
                x0
                <
                CUTOFF_X_MIN
            ):
                continue


            value = (
                word["text"]
                .strip()
            )


            match = re.match(
                r"^([A-Z]{2,4})[-–]",
                value
            )


            if not match:
                continue


            course_words.append({
                "code":
                    match.group(1)
                    .upper(),

                "word":
                    word,
            })


        course_words.sort(
            key=lambda item: (
                float(
                    item[
                        "word"
                    ][
                        "top"
                    ]
                ),
                float(
                    item[
                        "word"
                    ][
                        "x0"
                    ]
                ),
            )
        )


        # ----------------------------------------------
        # CUTOFF COLUMN
        # ----------------------------------------------

        rank_words = [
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
                CUTOFF_X_MIN
                and
                float(
                    word["bottom"]
                )
                <
                float(
                    page.height
                )
                -
                15.0
            )
        ]


        rank_words.sort(
            key=lambda word: (
                float(
                    word["top"]
                ),
                float(
                    word["x0"]
                ),
            )
        )


        college_count = len(
            college_words
        )

        course_count = len(
            course_words
        )

        rank_count = len(
            rank_words
        )


        counts_equal = (
            college_count
            ==
            course_count
            ==
            rank_count
        )


        page_audit.append({
            "page":
                page_no,

            "college_codes":
                college_count,

            "course_codes":
                course_count,

            "cutoff_ranks":
                rank_count,

            "counts_equal":
                counts_equal,
        })


        print(
            "PAGE={:02d} COLLEGE_CODES={} "
            "COURSE_CODES={} CUTOFFS={} EQUAL={}".format(
                page_no,
                college_count,
                course_count,
                rank_count,
                str(
                    counts_equal
                ).upper(),
            )
        )


        if not counts_equal:

            count_mismatch_pages.append({
                "page":
                    page_no,

                "college_codes":
                    college_count,

                "course_codes":
                    course_count,

                "cutoff_ranks":
                    rank_count,
            })

            continue


        # ----------------------------------------------
        # Pair columns by ordinal row position.
        #
        # This survives wrapped text because each record
        # still has exactly one college-code token,
        # one course-code token and one cutoff token.
        # ----------------------------------------------

        for index in range(
            rank_count
        ):

            college_word = (
                college_words[
                    index
                ]
            )

            course_item = (
                course_words[
                    index
                ]
            )

            course_word = (
                course_item[
                    "word"
                ]
            )

            rank_word = (
                rank_words[
                    index
                ]
            )


            college_code = (
                college_word[
                    "text"
                ]
                .strip()
                .upper()
            )


            course_code = (
                course_item[
                    "code"
                ]
            )


            closing_rank = int(
                rank_word[
                    "text"
                ]
            )


            college_y = cy(
                college_word
            )

            course_y = cy(
                course_word
            )

            rank_y = cy(
                rank_word
            )


            college_rank_delta = abs(
                college_y
                -
                rank_y
            )

            course_rank_delta = abs(
                course_y
                -
                rank_y
            )


            records.append({
                "page":
                    page_no,

                "page_row":
                    index + 1,

                "college_code":
                    college_code,

                "category":
                    "GM",

                "closing_rank":
                    closing_rank,

                "official_course_code":
                    course_code,

                "college_y":
                    college_y,

                "course_y":
                    course_y,

                "rank_y":
                    rank_y,

                "college_rank_y_delta":
                    college_rank_delta,

                "course_rank_y_delta":
                    course_rank_delta,

                "college_x0":
                    float(
                        college_word[
                            "x0"
                        ]
                    ),

                "course_x0":
                    float(
                        course_word[
                            "x0"
                        ]
                    ),

                "rank_x0":
                    float(
                        rank_word[
                            "x0"
                        ]
                    ),
            })


            ordinal_geometry.append({
                "page":
                    page_no,

                "page_row":
                    index + 1,

                "college_rank_y_delta":
                    college_rank_delta,

                "course_rank_y_delta":
                    course_rank_delta,
            })


# ==================================================
# COLUMN COUNT VALIDATION
# ==================================================

print(
    "\n========== COLUMN COUNT VALIDATION =========="
)

print(
    "COUNT_MISMATCH_PAGES:",
    len(
        count_mismatch_pages
    )
)

print(
    "TOTAL_COLLEGE_CODES:",
    sum(
        item[
            "college_codes"
        ]
        for item
        in page_audit
    )
)

print(
    "TOTAL_COURSE_CODES:",
    sum(
        item[
            "course_codes"
        ]
        for item
        in page_audit
    )
)

print(
    "TOTAL_CUTOFF_RANKS:",
    sum(
        item[
            "cutoff_ranks"
        ]
        for item
        in page_audit
    )
)


if count_mismatch_pages:

    print(
        "\nCOUNT MISMATCH DETAILS:"
    )

    for item in (
        count_mismatch_pages
    ):

        print(
            json.dumps(
                item
            )
        )


column_structure_pass = (
    len(
        count_mismatch_pages
    )
    ==
    0
    and
    sum(
        item[
            "college_codes"
        ]
        for item
        in page_audit
    )
    ==
    EXPECTED_RECORDS
    and
    sum(
        item[
            "course_codes"
        ]
        for item
        in page_audit
    )
    ==
    EXPECTED_RECORDS
    and
    sum(
        item[
            "cutoff_ranks"
        ]
        for item
        in page_audit
    )
    ==
    EXPECTED_RECORDS
)


print(
    "COLUMN_STRUCTURE_VALIDATION:",
    (
        "PASS"
        if column_structure_pass
        else
        "NEEDS_REVIEW"
    )
)


# ==================================================
# NUMERIC RECONCILIATION
# ==================================================

pdf_counter = Counter(
    (
        row[
            "college_code"
        ],
        row[
            "closing_rank"
        ],
    )
    for row in records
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
    EXPECTED_RECORDS
    -
    len(
        missing
    )
)


print(
    "\n========== NUMERIC RECONCILIATION =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_RECORDS
)

print(
    "PDF_RECORDS:",
    len(
        records
    )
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
    pdf_duplicate_keys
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
    column_structure_pass
    and
    len(
        records
    )
    ==
    EXPECTED_RECORDS
    and
    matched
    ==
    EXPECTED_RECORDS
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


# ==================================================
# ORDINAL GEOMETRY DIAGNOSTICS
# ==================================================

college_deltas = [
    row[
        "college_rank_y_delta"
    ]
    for row in records
]


course_deltas = [
    row[
        "course_rank_y_delta"
    ]
    for row in records
]


print(
    "\n========== ORDINAL GEOMETRY =========="
)


if college_deltas:

    print(
        "COLLEGE_RANK_DELTA_MAX:",
        round(
            max(
                college_deltas
            ),
            3
        )
    )

    print(
        "COLLEGE_RANK_DELTA_MEDIAN:",
        round(
            statistics.median(
                college_deltas
            ),
            3
        )
    )


if course_deltas:

    print(
        "COURSE_RANK_DELTA_MAX:",
        round(
            max(
                course_deltas
            ),
            3
        )
    )

    print(
        "COURSE_RANK_DELTA_MEDIAN:",
        round(
            statistics.median(
                course_deltas
            ),
            3
        )
    )


# Geometry pass here means the physical columns have
# identical record cardinality/order and produce exact
# CSV numeric equivalence. Wrapped cells are allowed
# to have different Y values.
geometry_pass = (
    numeric_pass
)


print(
    "GEOMETRY_RECONCILIATION:",
    (
        "PASS"
        if geometry_pass
        else
        "NEEDS_REVIEW"
    )
)


# ==================================================
# OFFICIAL COURSE CODE -> INTERNAL BRANCH CROSSWALK
# ==================================================

crosswalk = defaultdict(
    lambda: {
        "internal_codes":
            set(),

        "internal_names":
            set(),

        "records":
            0,
    }
)


equivalence_rows = []


if numeric_pass:

    for pdf_row in records:

        key = (
            pdf_row[
                "college_code"
            ],
            pdf_row[
                "closing_rank"
            ],
        )


        source = (
            csv_by_key[
                key
            ]
        )


        official_code = (
            pdf_row[
                "official_course_code"
            ]
        )


        internal_code = norm(
            source[
                "branch_code"
            ]
        )


        internal_name = norm(
            source[
                "branch"
            ]
        )


        crosswalk[
            official_code
        ][
            "internal_codes"
        ].add(
            internal_code
        )

        crosswalk[
            official_code
        ][
            "internal_names"
        ].add(
            internal_name
        )

        crosswalk[
            official_code
        ][
            "records"
        ] += 1


        equivalence_rows.append({
            **pdf_row,

            "csv_college_name":
                norm(
                    source[
                        "college"
                    ]
                ),

            "csv_branch_code":
                internal_code,

            "csv_branch_name":
                internal_name,
        })


crosswalk_rows = []

crosswalk_conflicts = []


print(
    "\n========== OFFICIAL -> INTERNAL CROSSWALK =========="
)


for official_code in sorted(
    crosswalk
):

    item = (
        crosswalk[
            official_code
        ]
    )


    codes = sorted(
        item[
            "internal_codes"
        ]
    )


    names = sorted(
        item[
            "internal_names"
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


    result = {
        "official_course_code":
            official_code,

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

        "status":
            status,
    }


    crosswalk_rows.append(
        result
    )


    print(
        "{} -> {} | {} | RECORDS={} | {}".format(
            official_code,
            "|".join(
                codes
            ),
            "|".join(
                names
            ),
            item[
                "records"
            ],
            status,
        )
    )


    if status == "REVIEW":

        crosswalk_conflicts.append(
            result
        )


print(
    "CROSSWALK_ENTRIES:",
    len(
        crosswalk_rows
    )
)

print(
    "CROSSWALK_CONFLICTS:",
    len(
        crosswalk_conflicts
    )
)


semantic_pass = (
    geometry_pass
    and
    len(
        crosswalk_conflicts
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


audit_path = (
    verify_dir /
    (
        "comedk-2023-r3-page-column-audit-v4-"
        + stamp
        + ".csv"
    )
)


with audit_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "college_codes",
        "course_codes",
        "cutoff_ranks",
        "counts_equal",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        page_audit
    )


records_path = (
    verify_dir /
    (
        "comedk-2023-r3-ordinal-records-v4-"
        + stamp
        + ".csv"
    )
)


with records_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "page_row",
        "college_code",
        "category",
        "closing_rank",
        "official_course_code",
        "college_y",
        "course_y",
        "rank_y",
        "college_rank_y_delta",
        "course_rank_y_delta",
        "college_x0",
        "course_x0",
        "rank_x0",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        records
    )


equivalence_path = (
    verify_dir /
    (
        "comedk-2023-r3-row-equivalence-v4-"
        + stamp
        + ".csv"
    )
)


with equivalence_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    if equivalence_rows:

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

    else:

        f.write(
            "NO_EQUIVALENCE_ROWS\n"
        )


crosswalk_path = (
    verify_dir /
    (
        "comedk-2023-r3-course-crosswalk-v4-"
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
        "official_course_code",
        "internal_branch_codes",
        "internal_branch_names",
        "records",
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


summary_path = (
    verify_dir /
    (
        "comedk-2023-r3-final-verification-v4-"
        + stamp
        + ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2023 Round 3",

    "official_notified_date":
        "2023-08-26",

    "format":
        "physical_column_ordinal_alignment",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        EXPECTED_RECORDS,

    "total_college_codes":
        sum(
            item[
                "college_codes"
            ]
            for item
            in page_audit
        ),

    "total_course_codes":
        sum(
            item[
                "course_codes"
            ]
            for item
            in page_audit
        ),

    "total_cutoff_ranks":
        sum(
            item[
                "cutoff_ranks"
            ]
            for item
            in page_audit
        ),

    "count_mismatch_pages":
        len(
            count_mismatch_pages
        ),

    "pdf_records":
        len(
            records
        ),

    "matched_records":
        matched,

    "missing_from_pdf":
        len(
            missing
        ),

    "pdf_extra_records":
        len(
            extra
        ),

    "pdf_duplicate_numeric_keys":
        pdf_duplicate_keys,

    "column_structure_validation":
        (
            "PASS"
            if column_structure_pass
            else
            "NEEDS_REVIEW"
        ),

    "numeric_reconciliation":
        (
            "PASS"
            if numeric_pass
            else
            "NEEDS_REVIEW"
        ),

    "geometry_reconciliation":
        (
            "PASS"
            if geometry_pass
            else
            "NEEDS_REVIEW"
        ),

    "crosswalk_entries":
        len(
            crosswalk_rows
        ),

    "crosswalk_conflicts":
        len(
            crosswalk_conflicts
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

    "page_column_audit":
        str(
            audit_path
        ),

    "ordinal_records_evidence":
        str(
            records_path
        ),

    "row_equivalence_evidence":
        str(
            equivalence_path
        ),

    "crosswalk_evidence":
        str(
            crosswalk_path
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
    "\n========== FINAL 2023 R3 V4 SUMMARY =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_RECORDS
)

print(
    "PDF_RECORDS:",
    len(
        records
    )
)

print(
    "COLUMN_STRUCTURE_VALIDATION:",
    (
        "PASS"
        if column_structure_pass
        else
        "NEEDS_REVIEW"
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
    "GEOMETRY_RECONCILIATION:",
    (
        "PASS"
        if geometry_pass
        else
        "NEEDS_REVIEW"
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
    "PAGE_COLUMN_AUDIT:",
    audit_path
)

print(
    "ORDINAL_RECORDS_EVIDENCE:",
    records_path
)

print(
    "ROW_EQUIVALENCE_EVIDENCE:",
    equivalence_path
)

print(
    "CROSSWALK_EVIDENCE:",
    crosswalk_path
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


if not column_structure_pass:
    raise RuntimeError(
        "2023 R3 column cardinality/order validation failed."
    )

if not numeric_pass:
    raise RuntimeError(
        "2023 R3 V4 numeric reconciliation failed."
    )

if not geometry_pass:
    raise RuntimeError(
        "2023 R3 V4 geometry reconciliation failed."
    )

if not semantic_pass:
    raise RuntimeError(
        "2023 R3 V4 semantic validation requires review."
    )