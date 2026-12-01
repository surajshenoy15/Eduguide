import csv
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/verification/COMEDK_2024_Round3_corrected_candidate_v1.csv"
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

expected_csv_sha = (
    "96d9673d16045b269368a3d52e6454b9"
    "542b618b79fbb08f745a7e2ba5d17d7b"
)

expected_pdf_sha = (
    "43b3315010855e05a5742ecdce4d5cff"
    "e8a51c42f1c48bf475450d676ac8cc66"
)

EXPECTED_RECORDS = 339
EXPECTED_PAGES = 45


# Official COMEDK 2024 course-code universe.
# Layout grouping itself is NOT assumed.
OFFICIAL_CODES = [
    "AD", "AE", "AG", "AI", "AL", "AR", "AS",
    "AU", "AVE", "BD", "BM", "BP", "BT", "CA",
    "CB", "CBD", "CC", "CCA", "CCS", "CD", "CE",
    "CG", "CH", "CI", "CK", "CM", "CNW", "CO",
    "COS", "CS", "CSD", "CST", "CU", "CV", "CY",
    "DS", "ECE", "EC", "EE", "EIE", "EI", "ES",
    "ET", "IAR", "IC", "IDA", "IM", "INT", "IP",
    "IS", "IST", "MAE", "MD", "ME", "MR", "MT",
    "PTE", "RA", "RI", "TX", "UE", "VL", "VLS",
]


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def center_x(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def norm(value):
    return " ".join(
        str(value or "")
        .strip()
        .split()
    )


def numeric_key(row):
    return (
        norm(row["college_code"]).upper(),
        norm(row["category"]).upper(),
        int(row["closing_rank"]),
    )


# --------------------------------------------------
# Source integrity
# --------------------------------------------------

if sha256(csv_path) != expected_csv_sha:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if sha256(pdf_path) != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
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
        "Expected 339 CSV rows."
    )


categories = sorted({
    norm(row["category"]).upper()
    for row in csv_rows
})

if categories != ["GM"]:
    raise RuntimeError(
        "Expected Round 3 CSV to contain GM only."
    )


csv_keys = [
    numeric_key(row)
    for row in csv_rows
]

csv_key_counter = Counter(
    csv_keys
)

csv_duplicate_keys = sum(
    count - 1
    for count in csv_key_counter.values()
    if count > 1
)


print(
    "\n========== SOURCE LOCK =========="
)

print(
    "CSV_SHA256:",
    expected_csv_sha
)

print(
    "PDF_SHA256:",
    expected_pdf_sha
)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicate_keys
)


if csv_duplicate_keys:
    raise RuntimeError(
        "Duplicate CSV numeric keys require separate review."
    )


csv_by_key = {
    numeric_key(row): row
    for row in csv_rows
}


# --------------------------------------------------
# Header detection
# --------------------------------------------------

def detect_headers(words):

    header_words = [
        word
        for word in words
        if float(word["top"]) <= 350.0
    ]

    found = {}

    for code in OFFICIAL_CODES:

        direct = []
        split = []

        for index, word in enumerate(
            header_words
        ):

            text = (
                word["text"]
                .strip()
            )

            if (
                text.startswith(code + "-")
                or
                text.startswith(code + "–")
            ):

                direct.append(
                    word
                )

                continue

            if text != code:
                continue

            for following in header_words[
                index + 1:
                index + 6
            ]:

                if abs(
                    float(following["top"])
                    -
                    float(word["top"])
                ) > 4.0:
                    continue

                gap = (
                    float(following["x0"])
                    -
                    float(word["x1"])
                )

                if gap < -2.0:
                    continue

                if gap > 14.0:
                    continue

                next_text = (
                    following["text"]
                    .strip()
                )

                if (
                    next_text == "-"
                    or
                    next_text == "–"
                    or
                    next_text.startswith("-")
                    or
                    next_text.startswith("–")
                ):

                    split.append(
                        word
                    )

                    break

        candidates = (
            direct
            if direct
            else split
        )

        if not candidates:
            continue

        chosen = sorted(
            candidates,
            key=lambda word: (
                float(word["top"]),
                float(word["x0"]),
            )
        )[0]

        found[code] = {
            "x0":
                float(chosen["x0"]),

            "x1":
                float(chosen["x1"]),

            "center":
                center_x(chosen),

            "top":
                float(chosen["top"]),

            "text":
                chosen["text"].strip(),
        }

    physical = sorted(
        found,
        key=lambda code:
            found[code]["x0"]
    )

    return found, physical


page_headers = {}
page_layouts = {}
header_issues = []
page_words = {}


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            "Expected 45-page official PDF."
        )

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        page_words[
            page_no
        ] = words

        headers, physical = (
            detect_headers(
                words
            )
        )

        page_headers[
            page_no
        ] = headers

        page_layouts[
            page_no
        ] = tuple(
            physical
        )

        if len(physical) != 7:

            header_issues.append({
                "page":
                    page_no,

                "reason":
                    "EXPECTED_7_HEADERS",

                "observed_count":
                    len(physical),

                "observed":
                    physical,
            })


# --------------------------------------------------
# Discover contiguous physical layout blocks
# --------------------------------------------------

blocks = []

block_start = 1
previous = page_layouts[1]

for page_no in range(
    2,
    EXPECTED_PAGES + 1
):

    current = page_layouts[
        page_no
    ]

    if current != previous:

        blocks.append({
            "start":
                block_start,

            "end":
                page_no - 1,

            "codes":
                list(previous),
        })

        block_start = page_no
        previous = current


blocks.append({
    "start":
        block_start,

    "end":
        EXPECTED_PAGES,

    "codes":
        list(previous),
})


all_layout_codes = []

for block in blocks:
    all_layout_codes.extend(
        block["codes"]
    )


layout_duplicate_codes = [
    code
    for code, count
    in Counter(
        all_layout_codes
    ).items()
    if count > 1
]


layout_missing_codes = sorted(
    set(OFFICIAL_CODES)
    -
    set(all_layout_codes)
)


layout_extra_codes = sorted(
    set(all_layout_codes)
    -
    set(OFFICIAL_CODES)
)


print(
    "\n========== DISCOVERED ROUND 3 LAYOUT =========="
)

for index, block in enumerate(
    blocks,
    1
):

    print(
        "BLOCK={} PAGES={}-{} PAGE_COUNT={} HEADERS={}".format(
            index,
            block["start"],
            block["end"],
            (
                block["end"]
                -
                block["start"]
                +
                1
            ),
            "|".join(
                block["codes"]
            ),
        )
    )


print(
    "LAYOUT_BLOCKS:",
    len(blocks)
)

print(
    "TOTAL_LAYOUT_COLUMNS:",
    len(all_layout_codes)
)

print(
    "UNIQUE_OFFICIAL_COLUMNS:",
    len(
        set(all_layout_codes)
    )
)

print(
    "HEADER_ISSUES:",
    len(header_issues)
)

print(
    "DUPLICATE_LAYOUT_CODES:",
    len(layout_duplicate_codes)
)

print(
    "MISSING_OFFICIAL_CODES:",
    len(layout_missing_codes)
)

print(
    "EXTRA_OFFICIAL_CODES:",
    len(layout_extra_codes)
)


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


layout_path = (
    verify_dir /
    (
        "comedk-2024-r3-layout-v2-"
        + stamp
        + ".json"
    )
)


layout_report = {
    "dataset":
        "COMEDK 2024 Round 3",

    "csv_sha256":
        expected_csv_sha,

    "official_pdf_sha256":
        expected_pdf_sha,

    "official_pdf_pages":
        EXPECTED_PAGES,

    "blocks":
        blocks,

    "header_issues":
        header_issues,

    "layout_duplicate_codes":
        layout_duplicate_codes,

    "layout_missing_codes":
        layout_missing_codes,

    "layout_extra_codes":
        layout_extra_codes,

    "database_writes":
        0,

    "source_modified":
        False,

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
}


with layout_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        layout_report,
        f,
        indent=2,
        ensure_ascii=False
    )


print(
    "LAYOUT_EVIDENCE:",
    layout_path
)


# Strong structural expectation:
# 45 pages should resolve into nine 5-page blocks
# spanning all 63 official course codes exactly once.

layout_pass = (
    len(header_issues) == 0
    and
    len(blocks) == 9
    and
    all(
        (
            block["end"]
            -
            block["start"]
            +
            1
        ) == 5
        for block in blocks
    )
    and
    len(all_layout_codes) == 63
    and
    len(set(all_layout_codes)) == 63
    and
    len(layout_duplicate_codes) == 0
    and
    len(layout_missing_codes) == 0
    and
    len(layout_extra_codes) == 0
)


print(
    "LAYOUT_RECONCILIATION:",
    (
        "PASS"
        if layout_pass
        else
        "NEEDS_REVIEW"
    )
)


if not layout_pass:

    if header_issues:

        print(
            "\nHEADER ISSUE EXAMPLES:"
        )

        for item in header_issues[:20]:
            print(
                json.dumps(
                    item,
                    ensure_ascii=False
                )
            )

    raise RuntimeError(
        "Round 3 layout discovery requires review."
    )


# --------------------------------------------------
# Numeric extraction
#
# We anchor on actual GM category rows, then locate
# the college code and numeric ranks on that same row.
# --------------------------------------------------

numeric_rows = []

unresolved_gm = []

geometry_issues = []


for page_no in range(
    1,
    EXPECTED_PAGES + 1
):

    words = page_words[
        page_no
    ]

    headers = page_headers[
        page_no
    ]

    if len(headers) != 7:
        raise RuntimeError(
            "Unexpected header count during numeric extraction."
        )

    college_words = []

    for word in words:

        text = (
            word["text"]
            .strip()
        )

        top = float(
            word["top"]
        )

        if not (
            120.0
            <= top
            <= 570.0
        ):
            continue

        match = re.match(
            r"^(E\d{3})",
            text
        )

        if not match:
            continue

        if float(word["x0"]) > 180.0:
            continue

        college_words.append(
            (
                match.group(1),
                word
            )
        )


    gm_words = [
        word
        for word in words
        if (
            word["text"].strip() == "GM"
            and
            120.0
            <= float(word["top"])
            <= 570.0
        )
    ]


    minimum_header_x = min(
        item["x0"]
        for item in headers.values()
    )


    for gm in gm_words:

        gm_top = float(
            gm["top"]
        )

        college_candidates = [
            (
                abs(
                    float(word["top"])
                    -
                    gm_top
                ),
                college_code,
                word
            )
            for college_code, word
            in college_words
            if abs(
                float(word["top"])
                -
                gm_top
            ) <= 5.0
        ]


        if not college_candidates:

            unresolved_gm.append({
                "page":
                    page_no,

                "gm_top":
                    gm_top,

                "reason":
                    "COLLEGE_CODE_NOT_FOUND_ON_GM_ROW",
            })

            continue


        college_candidates.sort(
            key=lambda item: (
                item[0],
                float(
                    item[2]["x0"]
                ),
            )
        )


        college_code = (
            college_candidates[0][1]
        )


        rank_words = []

        for word in words:

            text = (
                word["text"]
                .strip()
            )

            if not re.fullmatch(
                r"\d+",
                text
            ):
                continue

            if abs(
                float(word["top"])
                -
                gm_top
            ) > 5.0:
                continue

            if float(word["x0"]) < (
                minimum_header_x
                -
                35.0
            ):
                continue

            rank_words.append(
                word
            )


        for rank_word in rank_words:

            rank_center = center_x(
                rank_word
            )

            candidates = []

            for code, header in headers.items():

                delta = abs(
                    rank_center
                    -
                    header["center"]
                )

                candidates.append(
                    (
                        delta,
                        code,
                        header["center"],
                    )
                )


            candidates.sort(
                key=lambda item:
                    item[0]
            )


            best_delta, best_code, best_x = (
                candidates[0]
            )


            second_delta = (
                candidates[1][0]
                if len(candidates) > 1
                else 9999.0
            )


            margin = (
                second_delta
                -
                best_delta
            )


            ambiguous = (
                margin < 3.0
            )


            record = {
                "page":
                    page_no,

                "college_code":
                    college_code,

                "category":
                    "GM",

                "closing_rank":
                    int(
                        rank_word["text"]
                    ),

                "rank_x0":
                    float(
                        rank_word["x0"]
                    ),

                "rank_x1":
                    float(
                        rank_word["x1"]
                    ),

                "rank_top":
                    float(
                        rank_word["top"]
                    ),

                "official_course_code":
                    best_code,

                "official_header_anchor_x":
                    best_x,

                "nearest_delta":
                    best_delta,

                "second_nearest_delta":
                    second_delta,

                "nearest_margin":
                    margin,

                "ambiguous":
                    ambiguous,
            }


            numeric_rows.append(
                record
            )


            if ambiguous:

                geometry_issues.append({
                    "page":
                        page_no,

                    "college_code":
                        college_code,

                    "closing_rank":
                        int(
                            rank_word["text"]
                        ),

                    "official_course_code":
                        best_code,

                    "nearest_margin":
                        margin,

                    "reason":
                        "LOW_COLUMN_MARGIN",
                })


# --------------------------------------------------
# Remove exact extraction duplicates only.
# --------------------------------------------------

unique_numeric = {}

for row in numeric_rows:

    extraction_key = (
        row["page"],
        row["college_code"],
        row["closing_rank"],
        round(
            row["rank_x0"],
            3
        ),
    )

    unique_numeric[
        extraction_key
    ] = row


numeric_rows = list(
    unique_numeric.values()
)


pdf_keys = [
    (
        row["college_code"],
        row["category"],
        int(
            row["closing_rank"]
        ),
    )
    for row in numeric_rows
]


pdf_counter = Counter(
    pdf_keys
)


pdf_duplicate_keys = sum(
    count - 1
    for count in pdf_counter.values()
    if count > 1
)


missing = list(
    (
        csv_key_counter
        -
        pdf_counter
    ).elements()
)


extra = list(
    (
        pdf_counter
        -
        csv_key_counter
    ).elements()
)


matched = (
    EXPECTED_RECORDS
    -
    len(missing)
)


print(
    "\n========== NUMERIC RECONCILIATION =========="
)

print(
    "PDF_EXTRACTED_RECORDS:",
    len(numeric_rows)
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
    "UNRESOLVED_GM_ANCHORS:",
    len(unresolved_gm)
)


if missing:

    print(
        "\nMISSING EXAMPLES:"
    )

    for item in missing[:20]:
        print(
            item
        )


if extra:

    print(
        "\nEXTRA EXAMPLES:"
    )

    for item in extra[:20]:
        print(
            item
        )


if unresolved_gm:

    print(
        "\nUNRESOLVED GM EXAMPLES:"
    )

    for item in unresolved_gm[:20]:
        print(
            json.dumps(
                item
            )
        )


numeric_pass = (
    len(csv_rows) == EXPECTED_RECORDS
    and
    len(numeric_rows) == EXPECTED_RECORDS
    and
    matched == EXPECTED_RECORDS
    and
    len(missing) == 0
    and
    len(extra) == 0
    and
    pdf_duplicate_keys == 0
    and
    len(unresolved_gm) == 0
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


# --------------------------------------------------
# Physical official-code -> CSV branch mapping
# --------------------------------------------------

crosswalk = defaultdict(
    lambda: {
        "codes": set(),
        "names": set(),
        "records": 0,
    }
)


column_rows = []


if numeric_pass:

    for row in numeric_rows:

        key = (
            row["college_code"],
            row["category"],
            int(
                row["closing_rank"]
            ),
        )

        csv_row = csv_by_key[
            key
        ]

        official_code = (
            row[
                "official_course_code"
            ]
        )

        internal_code = norm(
            csv_row[
                "branch_code"
            ]
        )

        internal_name = norm(
            csv_row[
                "branch"
            ]
        )


        crosswalk[
            official_code
        ][
            "codes"
        ].add(
            internal_code
        )

        crosswalk[
            official_code
        ][
            "names"
        ].add(
            internal_name
        )

        crosswalk[
            official_code
        ][
            "records"
        ] += 1


        column_rows.append({
            "page":
                row["page"],

            "college_code":
                row["college_code"],

            "category":
                row["category"],

            "closing_rank":
                row["closing_rank"],

            "official_course_code":
                official_code,

            "rank_x0":
                round(
                    row["rank_x0"],
                    6
                ),

            "rank_x1":
                round(
                    row["rank_x1"],
                    6
                ),

            "rank_top":
                round(
                    row["rank_top"],
                    6
                ),

            "official_header_anchor_x":
                round(
                    row[
                        "official_header_anchor_x"
                    ],
                    6
                ),

            "nearest_delta":
                round(
                    row[
                        "nearest_delta"
                    ],
                    6
                ),

            "nearest_margin":
                round(
                    row[
                        "nearest_margin"
                    ],
                    6
                ),

            "internal_branch_code":
                internal_code,

            "internal_branch_name":
                internal_name,

            "ambiguous":
                row["ambiguous"],
        })


crosswalk_rows = []

crosswalk_conflicts = []


print(
    "\n========== OFFICIAL -> INTERNAL CROSSWALK =========="
)


for code in all_layout_codes:

    item = crosswalk.get(
        code
    )

    if not item:

        result = {
            "official_code":
                code,

            "internal_codes":
                "",

            "internal_names":
                "",

            "records":
                0,

            "status":
                "NO_RECORDS",
        }

        crosswalk_rows.append(
            result
        )

        print(
            "{} -> NO_RECORDS".format(
                code
            )
        )

        continue


    codes = sorted(
        item[
            "codes"
        ]
    )

    names = sorted(
        item[
            "names"
        ]
    )


    status = (
        "PASS"
        if (
            len(codes) == 1
            and
            len(names) == 1
        )
        else
        "REVIEW"
    )


    result = {
        "official_code":
            code,

        "internal_codes":
            "|".join(
                codes
            ),

        "internal_names":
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
            code,
            "|".join(codes),
            "|".join(names),
            item["records"],
            status,
        )
    )


    if status == "REVIEW":

        crosswalk_conflicts.append(
            result
        )


print(
    "CROSSWALK_ENTRIES:",
    len(crosswalk_rows)
)

print(
    "CROSSWALK_CONFLICTS:",
    len(crosswalk_conflicts)
)

print(
    "GEOMETRY_ISSUES:",
    len(geometry_issues)
)


margins = sorted(
    row[
        "nearest_margin"
    ]
    for row in column_rows
)


if margins:

    print(
        "MIN_NEAREST_MARGIN:",
        round(
            margins[0],
            3
        )
    )

    print(
        "MEDIAN_NEAREST_MARGIN:",
        round(
            margins[
                len(margins) // 2
            ],
            3
        )
    )


geometry_pass = (
    numeric_pass
    and
    len(column_rows) == EXPECTED_RECORDS
    and
    len(geometry_issues) == 0
)


semantic_pass = (
    geometry_pass
    and
    len(crosswalk_conflicts) == 0
)


# --------------------------------------------------
# Evidence files
# --------------------------------------------------

numeric_path = (
    verify_dir /
    (
        "comedk-2024-r3-pdf-numeric-records-v2-"
        + stamp
        + ".csv"
    )
)


with numeric_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "college_code",
        "category",
        "closing_rank",
        "rank_x0",
        "rank_x1",
        "rank_top",
        "official_course_code",
        "official_header_anchor_x",
        "nearest_delta",
        "second_nearest_delta",
        "nearest_margin",
        "ambiguous",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        numeric_rows
    )


column_path = (
    verify_dir /
    (
        "comedk-2024-r3-column-evidence-v2-"
        + stamp
        + ".csv"
    )
)


with column_path.open(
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
        "rank_x0",
        "rank_x1",
        "rank_top",
        "official_header_anchor_x",
        "nearest_delta",
        "nearest_margin",
        "internal_branch_code",
        "internal_branch_name",
        "ambiguous",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        column_rows
    )


crosswalk_path = (
    verify_dir /
    (
        "comedk-2024-r3-course-crosswalk-v2-"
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
        "official_code",
        "internal_codes",
        "internal_names",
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
        "comedk-2024-r3-verification-summary-v2-"
        + stamp
        + ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2024 Round 3",

    "csv_sha256":
        expected_csv_sha,

    "official_pdf_sha256":
        expected_pdf_sha,

    "official_pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        len(csv_rows),

    "csv_category_counts": {
        category:
            sum(
                1
                for row in csv_rows
                if norm(
                    row["category"]
                ).upper() == category
            )
        for category in categories
    },

    "layout_blocks":
        blocks,

    "layout_reconciliation":
        (
            "PASS"
            if layout_pass
            else
            "NEEDS_REVIEW"
        ),

    "official_course_columns":
        len(
            set(
                all_layout_codes
            )
        ),

    "header_issues":
        len(
            header_issues
        ),

    "pdf_extracted_records":
        len(
            numeric_rows
        ),

    "matched_records":
        matched,

    "csv_missing_from_pdf":
        len(
            missing
        ),

    "pdf_extra_records":
        len(
            extra
        ),

    "unresolved_gm_anchors":
        len(
            unresolved_gm
        ),

    "numeric_reconciliation":
        (
            "PASS"
            if numeric_pass
            else
            "NEEDS_REVIEW"
        ),

    "geometry_issues":
        len(
            geometry_issues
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
            "PENDING_REVIEW"
        ),

    "layout_evidence":
        str(
            layout_path
        ),

    "numeric_evidence":
        str(
            numeric_path
        ),

    "column_evidence":
        str(
            column_path
        ),

    "crosswalk_evidence":
        str(
            crosswalk_path
        ),

    "database_validation":
        "PENDING",

    "database_writes":
        0,

    "source_csv_modified":
        False,

    "source_pdf_modified":
        False,

    "publication_authorized":
        False,

    "final_verdict":
        "NEEDS_REVIEW",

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
    "\n========== FINAL ROUND 3 SUMMARY =========="
)

print(
    "LAYOUT_RECONCILIATION:",
    (
        "PASS"
        if layout_pass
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
        "PENDING_REVIEW"
    )
)

print(
    "NUMERIC_EVIDENCE:",
    numeric_path
)

print(
    "COLUMN_EVIDENCE:",
    column_path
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
    "DATABASE_WRITES: NONE"
)

print(
    "SOURCE_CSV_CHANGES: NONE"
)

print(
    "SOURCE_PDF_CHANGES: NONE"
)

print(
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)


if not numeric_pass:
    raise RuntimeError(
        "Round 3 numeric reconciliation failed."
    )

if not geometry_pass:
    raise RuntimeError(
        "Round 3 geometry reconciliation failed."
    )

if not semantic_pass:
    raise RuntimeError(
        "Round 3 semantic crosswalk requires review."
    )