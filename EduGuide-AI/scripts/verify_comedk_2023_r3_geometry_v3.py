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

ROW_Y_TOLERANCE = 3.0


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

csv_sha = sha256(
    csv_path
)

pdf_sha = sha256(
    pdf_path
)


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
        "Expected exactly 455 CSV rows."
    )


categories = Counter(
    norm(row["category"]).upper()
    for row in csv_rows
)


if categories != Counter({
    "GM": EXPECTED_RECORDS
}):
    raise RuntimeError(
        "Expected all 455 CSV rows to be GM."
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
        "CSV contains duplicate numeric keys."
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
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicate_keys
)


# ==================================================
# PHYSICAL TABLE GEOMETRY
# ==================================================

with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected {EXPECTED_PAGES} PDF pages, "
            f"found {len(doc.pages)}."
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
        key=lambda word: (
            float(word["top"]),
            float(word["x0"]),
        )
    )[0]


    cutoff_header = sorted(
        cutoff_headers,
        key=lambda word: (
            float(word["top"]),
            float(word["x0"]),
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
        "\n========== TABLE GEOMETRY =========="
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

    print(
        "ROW_Y_TOLERANCE:",
        ROW_Y_TOLERANCE
    )


    records = []

    rejected_numeric_tokens = []

    ambiguous_college = []

    ambiguous_course = []

    page_stats = []


    # ==================================================
    # SAME-ROW ANCHOR EXTRACTION
    #
    # No top/header boundary is used.
    #
    # Valid cutoff row requires:
    #
    #   E###               <left>
    #   XX-Course...       <middle>
    #   12345              <right>
    #
    # all physically aligned on the same row.
    # ==================================================

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = (
            page.extract_words()
        )


        college_words = [
            word
            for word in words
            if (
                re.fullmatch(
                    r"E\d{3}",
                    word["text"].strip()
                )
                and
                float(
                    word["x0"]
                )
                <
                COURSE_X_MIN
            )
        ]


        course_words = []


        for word in words:

            if not (
                COURSE_X_MIN
                <=
                float(
                    word["x0"]
                )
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


            course_words.append(
                (
                    match.group(1).upper(),
                    word,
                )
            )


        rank_words = [
            word
            for word in words
            if (
                re.fullmatch(
                    r"\d+",
                    word["text"].strip()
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
                - 15.0
            )
        ]


        rank_words.sort(
            key=lambda word: (
                cy(word),
                float(word["x0"]),
            )
        )


        accepted = 0
        rejected = 0


        for rank_word in rank_words:

            rank_y = cy(
                rank_word
            )

            rank = int(
                rank_word["text"]
            )


            # ------------------------------------------
            # Same-row college anchor
            # ------------------------------------------

            college_candidates = sorted(
                (
                    abs(
                        cy(word)
                        -
                        rank_y
                    ),
                    word[
                        "text"
                    ].strip().upper(),
                    word,
                )
                for word in college_words
                if abs(
                    cy(word)
                    -
                    rank_y
                )
                <=
                ROW_Y_TOLERANCE
            )


            # ------------------------------------------
            # Same-row course anchor
            # ------------------------------------------

            course_candidates = sorted(
                (
                    abs(
                        cy(word)
                        -
                        rank_y
                    ),
                    code,
                    word,
                )
                for code, word
                in course_words
                if abs(
                    cy(word)
                    -
                    rank_y
                )
                <=
                ROW_Y_TOLERANCE
            )


            if (
                not college_candidates
                or
                not course_candidates
            ):

                rejected += 1

                rejected_numeric_tokens.append({
                    "page":
                        page_no,

                    "rank":
                        rank,

                    "rank_x0":
                        float(
                            rank_word["x0"]
                        ),

                    "rank_y":
                        rank_y,

                    "college_candidates":
                        len(
                            college_candidates
                        ),

                    "course_candidates":
                        len(
                            course_candidates
                        ),
                })

                continue


            best_college_distance = (
                college_candidates[0][0]
            )


            nearest_colleges = [
                item
                for item
                in college_candidates
                if abs(
                    item[0]
                    -
                    best_college_distance
                )
                <
                0.25
            ]


            college_codes = {
                item[1]
                for item
                in nearest_colleges
            }


            if len(
                college_codes
            ) != 1:

                ambiguous_college.append({
                    "page":
                        page_no,

                    "rank":
                        rank,

                    "candidates":
                        sorted(
                            college_codes
                        ),
                })

                continue


            college_code = (
                nearest_colleges[
                    0
                ][1]
            )


            best_course_distance = (
                course_candidates[0][0]
            )


            nearest_courses = [
                item
                for item
                in course_candidates
                if abs(
                    item[0]
                    -
                    best_course_distance
                )
                <
                0.25
            ]


            course_codes = {
                item[1]
                for item
                in nearest_courses
            }


            if len(
                course_codes
            ) != 1:

                ambiguous_course.append({
                    "page":
                        page_no,

                    "college_code":
                        college_code,

                    "rank":
                        rank,

                    "candidates":
                        sorted(
                            course_codes
                        ),
                })

                continue


            official_course_code = (
                nearest_courses[
                    0
                ][1]
            )


            records.append({
                "page":
                    page_no,

                "college_code":
                    college_code,

                "category":
                    "GM",

                "closing_rank":
                    rank,

                "official_course_code":
                    official_course_code,

                "college_y_delta":
                    best_college_distance,

                "course_y_delta":
                    best_course_distance,

                "rank_x0":
                    float(
                        rank_word["x0"]
                    ),

                "rank_y":
                    rank_y,
            })


            accepted += 1


        page_stats.append({
            "page":
                page_no,

            "numeric_tokens_in_cutoff_region":
                len(
                    rank_words
                ),

            "accepted_rows":
                accepted,

            "rejected_non_rows":
                rejected,
        })


print(
    "\n========== PAGE PHYSICAL ROW AUDIT =========="
)


for item in page_stats:

    print(
        "PAGE={:02d} CUTOFF_REGION_NUMBERS={} "
        "ACCEPTED_ROWS={} REJECTED_NON_ROWS={}".format(
            item["page"],
            item[
                "numeric_tokens_in_cutoff_region"
            ],
            item[
                "accepted_rows"
            ],
            item[
                "rejected_non_rows"
            ],
        )
    )


print(
    "\n========== PHYSICAL EXTRACTION =========="
)

print(
    "PDF_PHYSICAL_RECORDS:",
    len(
        records
    )
)

print(
    "REJECTED_NON_ROW_NUMERIC_TOKENS:",
    len(
        rejected_numeric_tokens
    )
)

print(
    "AMBIGUOUS_COLLEGE_ROWS:",
    len(
        ambiguous_college
    )
)

print(
    "AMBIGUOUS_COURSE_ROWS:",
    len(
        ambiguous_course
    )
)


if ambiguous_college:

    print(
        "\nAMBIGUOUS COLLEGE EXAMPLES:"
    )

    for item in (
        ambiguous_college[:20]
    ):

        print(
            json.dumps(
                item
            )
        )


if ambiguous_course:

    print(
        "\nAMBIGUOUS COURSE EXAMPLES:"
    )

    for item in (
        ambiguous_course[:20]
    ):

        print(
            json.dumps(
                item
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
    and
    len(
        ambiguous_college
    )
    ==
    0
    and
    len(
        ambiguous_course
    )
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
# GEOMETRY QUALITY
# ==================================================

college_deltas = [
    row[
        "college_y_delta"
    ]
    for row in records
]


course_deltas = [
    row[
        "course_y_delta"
    ]
    for row in records
]


print(
    "\n========== GEOMETRY QUALITY =========="
)


if college_deltas:

    print(
        "MAX_COLLEGE_Y_DELTA:",
        round(
            max(
                college_deltas
            ),
            3
        )
    )

    print(
        "MEDIAN_COLLEGE_Y_DELTA:",
        round(
            statistics.median(
                college_deltas
            ),
            3
        )
    )


if course_deltas:

    print(
        "MAX_COURSE_Y_DELTA:",
        round(
            max(
                course_deltas
            ),
            3
        )
    )

    print(
        "MEDIAN_COURSE_Y_DELTA:",
        round(
            statistics.median(
                course_deltas
            ),
            3
        )
    )


geometry_pass = (
    numeric_pass
    and
    max(
        college_deltas
        or [999]
    )
    <=
    ROW_Y_TOLERANCE
    and
    max(
        course_deltas
        or [999]
    )
    <=
    ROW_Y_TOLERANCE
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
# COURSE CROSSWALK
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

    item = crosswalk[
        official_code
    ]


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
# EVIDENCE FILES
# ==================================================

stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


physical_path = (
    verify_dir /
    (
        "comedk-2023-r3-physical-records-v3-"
        + stamp
        + ".csv"
    )
)


with physical_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "college_code",
        "category",
        "closing_rank",
        "official_course_code",
        "college_y_delta",
        "course_y_delta",
        "rank_x0",
        "rank_y",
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
        "comedk-2023-r3-row-equivalence-v3-"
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
        "comedk-2023-r3-course-crosswalk-v3-"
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
        "comedk-2023-r3-final-verification-v3-"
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
        "physical_row_table_same_y_anchor",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        EXPECTED_RECORDS,

    "pdf_physical_records":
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

    "ambiguous_college_rows":
        len(
            ambiguous_college
        ),

    "ambiguous_course_rows":
        len(
            ambiguous_course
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

    "database_writes":
        0,

    "source_csv_modified":
        False,

    "source_pdf_modified":
        False,

    "publication":
        "NONE",

    "final_verdict":
        "NEEDS_REVIEW",

    "physical_records_evidence":
        str(
            physical_path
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
    "\n========== FINAL 2023 R3 V3 SUMMARY =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_RECORDS
)

print(
    "PDF_PHYSICAL_RECORDS:",
    len(
        records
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
    "PHYSICAL_EVIDENCE:",
    physical_path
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


if not numeric_pass:

    raise RuntimeError(
        "2023 R3 V3 numeric reconciliation failed."
    )


if not geometry_pass:

    raise RuntimeError(
        "2023 R3 V3 geometry reconciliation failed."
    )


if not semantic_pass:

    raise RuntimeError(
        "2023 R3 V3 semantic validation failed."
    )