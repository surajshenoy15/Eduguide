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


def cx(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def cy(word):
    return (
        float(word["top"])
        +
        float(word["bottom"])
    ) / 2.0


def numeric_key(row):
    return (
        norm(row["college_code"]).upper(),
        int(row["closing_rank"]),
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
        "2023 R3 official PDF checksum mismatch."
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
        "Expected 455 CSV records."
    )


categories = Counter(
    norm(row["category"]).upper()
    for row in csv_rows
)


if categories != Counter({
    "GM": 455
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
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicate_keys
)


# ==================================================
# DISCOVER TABLE COLUMN GEOMETRY
# ==================================================

with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected 18 PDF pages, found {len(doc.pages)}."
        )


    first_words = (
        doc.pages[0]
        .extract_words()
    )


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


    if not cutoff_headers:
        raise RuntimeError(
            "Unable to locate Cutoff header."
        )

    if not course_headers:
        raise RuntimeError(
            "Unable to locate Course header."
        )


    cutoff_header = sorted(
        cutoff_headers,
        key=lambda word: (
            float(word["top"]),
            float(word["x0"]),
        )
    )[0]


    course_header = sorted(
        course_headers,
        key=lambda word: (
            float(word["top"]),
            float(word["x0"]),
        )
    )[0]


    cutoff_header_x = (
        float(
            cutoff_header["x0"]
        )
    )

    course_header_x = (
        float(
            course_header["x0"]
        )
    )

    header_bottom = max(
        float(
            cutoff_header["bottom"]
        ),
        float(
            course_header["bottom"]
        ),
    )


    # Slightly relaxed physical column boundaries.
    COURSE_X_MIN = (
        course_header_x - 20.0
    )

    CUTOFF_X_MIN = (
        cutoff_header_x - 30.0
    )


    print(
        "\n========== TABLE GEOMETRY =========="
    )

    print(
        "COURSE_HEADER_X:",
        round(
            course_header_x,
            3
        )
    )

    print(
        "CUTOFF_HEADER_X:",
        round(
            cutoff_header_x,
            3
        )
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


    geometry_rows = []

    unassigned_rank_cells = []

    ambiguous_college_cells = []

    ambiguous_course_cells = []

    page_stats = []


    # ==================================================
    # PAGE-BY-PAGE GEOMETRY PARSE
    # ==================================================

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        # Detect repeated table header on each page.
        cutoff_candidates = [
            word
            for word in words
            if (
                word["text"]
                .strip()
                .lower()
                ==
                "cutoff"
            )
        ]


        if cutoff_candidates:

            page_header_bottom = max(
                float(
                    sorted(
                        cutoff_candidates,
                        key=lambda word:
                            float(
                                word["top"]
                            )
                    )[0][
                        "bottom"
                    ]
                ),
                header_bottom,
            )

        else:

            page_header_bottom = (
                header_bottom
            )


        # ----------------------------------------------
        # Closing-rank anchors.
        #
        # Only pure numeric tokens in the physical
        # Cutoff column are considered.
        # ----------------------------------------------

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
                    word["top"]
                )
                >
                page_header_bottom
                + 3.0
                and
                float(
                    word["bottom"]
                )
                <
                float(
                    page.height
                )
                - 25.0
            )
        ]


        rank_words.sort(
            key=lambda word: (
                cy(word),
                float(
                    word["x0"]
                ),
            )
        )


        page_parsed = 0
        page_unassigned = 0
        page_ambiguous_college = 0
        page_ambiguous_course = 0


        for index, rank_word in enumerate(
            rank_words
        ):

            rank_y = cy(
                rank_word
            )


            previous_y = (
                cy(
                    rank_words[
                        index - 1
                    ]
                )
                if index > 0
                else
                page_header_bottom
            )


            next_y = (
                cy(
                    rank_words[
                        index + 1
                    ]
                )
                if (
                    index + 1
                    <
                    len(rank_words)
                )
                else
                float(
                    page.height
                )
                - 25.0
            )


            # Physical row band halfway to adjacent
            # cutoff-rank anchors.
            band_top = (
                (
                    previous_y
                    +
                    rank_y
                )
                / 2.0
                if index > 0
                else
                page_header_bottom
                + 1.0
            )


            band_bottom = (
                (
                    rank_y
                    +
                    next_y
                )
                / 2.0
                if (
                    index + 1
                    <
                    len(rank_words)
                )
                else
                float(
                    page.height
                )
                - 25.0
            )


            # ------------------------------------------
            # College code in left side of same
            # physical row band.
            # ------------------------------------------

            college_candidates = []


            for word in words:

                value = (
                    word["text"]
                    .strip()
                )


                if not re.fullmatch(
                    r"E\d{3}",
                    value
                ):
                    continue


                if float(
                    word["x0"]
                ) >= COURSE_X_MIN:
                    continue


                word_y = cy(
                    word
                )


                if not (
                    band_top
                    <=
                    word_y
                    <=
                    band_bottom
                ):
                    continue


                college_candidates.append(
                    (
                        abs(
                            word_y
                            -
                            rank_y
                        ),
                        float(
                            word["x0"]
                        ),
                        value.upper(),
                        word,
                    )
                )


            college_candidates.sort(
                key=lambda item: (
                    item[0],
                    item[1],
                )
            )


            if not college_candidates:

                page_unassigned += 1

                unassigned_rank_cells.append({
                    "page":
                        page_no,

                    "closing_rank":
                        int(
                            rank_word[
                                "text"
                            ]
                        ),

                    "rank_y":
                        rank_y,

                    "reason":
                        "NO_COLLEGE_CODE_IN_ROW_BAND",
                })

                continue


            best_college_distance = (
                college_candidates[0][0]
            )


            near_colleges = [
                item
                for item in college_candidates
                if abs(
                    item[0]
                    -
                    best_college_distance
                ) < 0.5
            ]


            if len({
                item[2]
                for item in near_colleges
            }) > 1:

                page_ambiguous_college += 1

                ambiguous_college_cells.append({
                    "page":
                        page_no,

                    "rank":
                        int(
                            rank_word[
                                "text"
                            ]
                        ),

                    "college_candidates":
                        [
                            item[2]
                            for item
                            in near_colleges
                        ],
                })

                continue


            college_code = (
                college_candidates[
                    0
                ][2]
            )


            # ------------------------------------------
            # Official course code in middle column.
            # It may sit above the final wrapped line,
            # so use the complete row band.
            # ------------------------------------------

            course_candidates = []


            for word in words:

                if not (
                    float(
                        word["x0"]
                    )
                    >=
                    COURSE_X_MIN
                    and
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


                code = (
                    match.group(1)
                    .upper()
                )


                word_y = cy(
                    word
                )


                if not (
                    band_top
                    <=
                    word_y
                    <=
                    band_bottom
                ):
                    continue


                course_candidates.append(
                    (
                        abs(
                            word_y
                            -
                            rank_y
                        ),
                        float(
                            word["x0"]
                        ),
                        code,
                        value,
                        word_y,
                    )
                )


            course_candidates.sort(
                key=lambda item: (
                    item[0],
                    item[1],
                )
            )


            course_code = None
            course_token = None


            if course_candidates:

                best_course_distance = (
                    course_candidates[
                        0
                    ][0]
                )


                near_courses = [
                    item
                    for item
                    in course_candidates
                    if abs(
                        item[0]
                        -
                        best_course_distance
                    ) < 0.5
                ]


                unique_codes = {
                    item[2]
                    for item
                    in near_courses
                }


                if len(
                    unique_codes
                ) == 1:

                    course_code = (
                        course_candidates[
                            0
                        ][2]
                    )

                    course_token = (
                        course_candidates[
                            0
                        ][3]
                    )

                else:

                    page_ambiguous_course += 1

                    ambiguous_course_cells.append({
                        "page":
                            page_no,

                        "college_code":
                            college_code,

                        "rank":
                            int(
                                rank_word[
                                    "text"
                                ]
                            ),

                        "course_candidates":
                            sorted(
                                unique_codes
                            ),
                    })


            geometry_rows.append({
                "page":
                    page_no,

                "college_code":
                    college_code,

                "category":
                    "GM",

                "closing_rank":
                    int(
                        rank_word[
                            "text"
                        ]
                    ),

                "official_course_code":
                    (
                        course_code
                        or
                        ""
                    ),

                "course_token":
                    (
                        course_token
                        or
                        ""
                    ),

                "rank_x0":
                    float(
                        rank_word[
                            "x0"
                        ]
                    ),

                "rank_x1":
                    float(
                        rank_word[
                            "x1"
                        ]
                    ),

                "rank_y":
                    rank_y,

                "row_band_top":
                    band_top,

                "row_band_bottom":
                    band_bottom,

                "college_y_distance":
                    best_college_distance,

                "course_candidate_count":
                    len(
                        course_candidates
                    ),
            })


            page_parsed += 1


        page_stats.append({
            "page":
                page_no,

            "rank_anchors":
                len(
                    rank_words
                ),

            "parsed":
                page_parsed,

            "unassigned":
                page_unassigned,

            "ambiguous_college":
                page_ambiguous_college,

            "ambiguous_course":
                page_ambiguous_course,
        })


print(
    "\n========== PAGE GEOMETRY AUDIT =========="
)


for item in page_stats:

    print(
        "PAGE={:02d} RANKS={} PARSED={} UNASSIGNED={} "
        "AMBIG_COLLEGE={} AMBIG_COURSE={}".format(
            item[
                "page"
            ],
            item[
                "rank_anchors"
            ],
            item[
                "parsed"
            ],
            item[
                "unassigned"
            ],
            item[
                "ambiguous_college"
            ],
            item[
                "ambiguous_course"
            ],
        )
    )


print(
    "\n========== GEOMETRY EXTRACTION =========="
)

print(
    "GEOMETRY_RECORDS:",
    len(
        geometry_rows
    )
)

print(
    "UNASSIGNED_RANK_CELLS:",
    len(
        unassigned_rank_cells
    )
)

print(
    "AMBIGUOUS_COLLEGE_CELLS:",
    len(
        ambiguous_college_cells
    )
)

print(
    "AMBIGUOUS_COURSE_CELLS:",
    len(
        ambiguous_course_cells
    )
)


if unassigned_rank_cells:

    print(
        "\nUNASSIGNED RANK EXAMPLES:"
    )

    for item in (
        unassigned_rank_cells[:20]
    ):

        print(
            json.dumps(
                item
            )
        )


if ambiguous_college_cells:

    print(
        "\nAMBIGUOUS COLLEGE EXAMPLES:"
    )

    for item in (
        ambiguous_college_cells[:20]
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
    for row in geometry_rows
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
    "PDF_GEOMETRY_RECORDS:",
    len(
        geometry_rows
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
        geometry_rows
    )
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
        unassigned_rank_cells
    )
    ==
    0
    and
    len(
        ambiguous_college_cells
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
# OFFICIAL COURSE CODE -> CSV BRANCH CROSSWALK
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


row_evidence = []

missing_course_codes = []


if numeric_pass:

    for pdf_row in geometry_rows:

        key = (
            pdf_row[
                "college_code"
            ],
            pdf_row[
                "closing_rank"
            ],
        )


        source = csv_by_key[
            key
        ]


        official_code = (
            pdf_row[
                "official_course_code"
            ]
        )


        if not official_code:

            missing_course_codes.append({
                "page":
                    pdf_row[
                        "page"
                    ],

                "college_code":
                    pdf_row[
                        "college_code"
                    ],

                "closing_rank":
                    pdf_row[
                        "closing_rank"
                    ],
            })

            continue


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


        row_evidence.append({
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
    "\n========== COURSE CROSSWALK =========="
)


for official_code in sorted(
    crosswalk
):

    item = crosswalk[
        official_code
    ]


    internal_codes = sorted(
        item[
            "internal_codes"
        ]
    )


    internal_names = sorted(
        item[
            "internal_names"
        ]
    )


    status = (
        "PASS"
        if (
            len(
                internal_codes
            )
            ==
            1
            and
            len(
                internal_names
            )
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
                internal_codes
            ),

        "internal_branch_names":
            "|".join(
                internal_names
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
                internal_codes
            ),
            "|".join(
                internal_names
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

print(
    "MISSING_COURSE_CODES:",
    len(
        missing_course_codes
    )
)


semantic_pass = (
    numeric_pass
    and
    len(
        ambiguous_course_cells
    )
    ==
    0
    and
    len(
        missing_course_codes
    )
    ==
    0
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


geometry_path = (
    verify_dir /
    (
        "comedk-2023-r3-geometry-records-v2-"
        + stamp
        + ".csv"
    )
)


with geometry_path.open(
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
        "course_token",
        "rank_x0",
        "rank_x1",
        "rank_y",
        "row_band_top",
        "row_band_bottom",
        "college_y_distance",
        "course_candidate_count",
    ]


    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        geometry_rows
    )


equivalence_path = (
    verify_dir /
    (
        "comedk-2023-r3-row-equivalence-v2-"
        + stamp
        + ".csv"
    )
)


with equivalence_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    if row_evidence:

        writer = csv.DictWriter(
            f,
            fieldnames=list(
                row_evidence[
                    0
                ].keys()
            )
        )

        writer.writeheader()

        writer.writerows(
            row_evidence
        )

    else:

        f.write(
            "NO_EQUIVALENCE_ROWS\n"
        )


crosswalk_path = (
    verify_dir /
    (
        "comedk-2023-r3-course-crosswalk-v2-"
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
        "comedk-2023-r3-geometry-summary-v2-"
        + stamp
        + ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2023 Round 3",

    "format":
        "physical_row_table",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        EXPECTED_RECORDS,

    "geometry_records":
        len(
            geometry_rows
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

    "unassigned_rank_cells":
        len(
            unassigned_rank_cells
        ),

    "ambiguous_college_cells":
        len(
            ambiguous_college_cells
        ),

    "ambiguous_course_cells":
        len(
            ambiguous_course_cells
        ),

    "numeric_reconciliation":
        (
            "PASS"
            if numeric_pass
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

    "missing_course_codes":
        len(
            missing_course_codes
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

    "geometry_evidence":
        str(
            geometry_path
        ),

    "equivalence_evidence":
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
    "\n========== FINAL 2023 R3 V2 SUMMARY =========="
)

print(
    "CSV_RECORDS:",
    EXPECTED_RECORDS
)

print(
    "PDF_GEOMETRY_RECORDS:",
    len(
        geometry_rows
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
    "SEMANTIC_VALIDATION:",
    (
        "PASS"
        if semantic_pass
        else
        "NEEDS_REVIEW"
    )
)

print(
    "GEOMETRY_EVIDENCE:",
    geometry_path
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
        "2023 R3 geometry numeric reconciliation failed."
    )


if not semantic_pass:

    raise RuntimeError(
        "2023 R3 geometry semantic validation requires review."
    )