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
    "data/historical/COMEDK_2025_Round1.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2025-round1-official-20250728.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


EXPECTED_CSV_SHA = (
    "c9eee74eda5dd2692ce585faa8f41c5d"
    "4310d037cc01f13f2116f66ce430a577"
)

EXPECTED_PDF_SHA = (
    "92672f11486570efab5c49f4d5dce13e"
    "1f23f73c0a1b6427842b168b47085c5d"
)

EXPECTED_RECORDS = 1102
EXPECTED_GM = 824
EXPECTED_KKR = 278
EXPECTED_PAGES = 160


# Physical layout proven by the previous
# 16-page block header diagnostic.
BLOCKS = [
    (1,   16,  ["AD","AE","AG","AI","AL","AR","AS"]),
    (17,  32,  ["AU","AVE","BD","BDC","BFD","BID","BLD"]),
    (33,  48,  ["BM","BP","BT","CA","CAD","CB","CBD"]),
    (49,  64,  ["CC","CCA","CCS","CD","CE","CG","CH"]),
    (65,  80,  ["CI","CIT","CK","CM","CN","CO","CR"]),
    (81,  96,  ["CSB","CS","CSD","CV","CX","CY","DS"]),
    (97, 112,  ["ECE","EC","ECV","EE","EI","ES","ET"]),
    (113,128,  ["IAR","IC","IDA","IM","INT","IP","IS"]),
    (129,144,  ["IST","MAE","MD","ME","MR","MT","RA"]),
    (145,160,  ["RI","ROB","UE","VL","TX","VLS"]),
]


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def norm(value):
    return " ".join(
        str(value or "")
        .strip()
        .split()
    )


def center_x(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def numeric_key(row):
    return (
        norm(row["college_code"]).upper(),
        norm(row["category"]).upper(),
        int(row["closing_rank"]),
    )


def block_for_page(page_no):

    for start, end, codes in BLOCKS:

        if start <= page_no <= end:
            return codes

    raise RuntimeError(
        "No layout block for page "
        + str(page_no)
    )


# --------------------------------------------------
# SOURCE INTEGRITY
# --------------------------------------------------

if sha256(csv_path) != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if sha256(pdf_path) != EXPECTED_PDF_SHA:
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
        f"Expected {EXPECTED_RECORDS} CSV rows."
    )


category_counts = Counter(
    norm(row["category"]).upper()
    for row in csv_rows
)


if category_counts != Counter({
    "GM": EXPECTED_GM,
    "KKR": EXPECTED_KKR,
}):
    raise RuntimeError(
        "Unexpected CSV category distribution: "
        + repr(category_counts)
    )


csv_counter = Counter(
    numeric_key(row)
    for row in csv_rows
)


csv_duplicates = sum(
    count - 1
    for count in csv_counter.values()
    if count > 1
)


if csv_duplicates:
    raise RuntimeError(
        "CSV numeric keys are not unique."
    )


csv_by_key = {
    numeric_key(row): row
    for row in csv_rows
}


all_official_codes = []

for _, _, codes in BLOCKS:
    all_official_codes.extend(codes)


if (
    len(all_official_codes) != 69
    or
    len(set(all_official_codes)) != 69
):
    raise RuntimeError(
        "Expected 69 unique official course codes."
    )


print(
    "\n========== SOURCE LOCK =========="
)

print(
    "CSV_SHA256:",
    EXPECTED_CSV_SHA
)

print(
    "PDF_SHA256:",
    EXPECTED_PDF_SHA
)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "CSV_GM:",
    category_counts["GM"]
)

print(
    "CSV_KKR:",
    category_counts["KKR"]
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicates
)

print(
    "OFFICIAL_LAYOUT_CODES:",
    len(all_official_codes)
)


# --------------------------------------------------
# HEADER DETECTION
# --------------------------------------------------

def detect_headers(words, expected_codes):

    header_words = [
        word
        for word in words
        if float(word["top"]) <= 180.0
    ]

    result = {}

    for code in expected_codes:

        candidates = []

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

                candidates.append(
                    word
                )

                continue


            if text != code:
                continue


            # Split representation:
            # IAR   -
            # IDA   -
            for following in header_words[
                index + 1:
                index + 8
            ]:

                if abs(
                    float(following["top"])
                    -
                    float(word["top"])
                ) > 5.0:
                    continue

                gap = (
                    float(following["x0"])
                    -
                    float(word["x1"])
                )

                if not (
                    -3.0 <= gap <= 18.0
                ):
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

                    candidates.append(
                        word
                    )

                    break


        if not candidates:
            continue


        chosen = sorted(
            candidates,
            key=lambda w: (
                float(w["top"]),
                float(w["x0"]),
            )
        )[0]


        result[code] = {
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


    return result


page_words = {}
page_headers = {}

header_issues = []

header_evidence = []


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != EXPECTED_PAGES:
        raise RuntimeError(
            f"Expected {EXPECTED_PAGES} PDF pages."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        page_words[
            page_no
        ] = words


        expected_codes = block_for_page(
            page_no
        )

        headers = detect_headers(
            words,
            expected_codes
        )

        page_headers[
            page_no
        ] = headers


        missing_headers = [
            code
            for code in expected_codes
            if code not in headers
        ]


        if missing_headers:

            header_issues.append({
                "page":
                    page_no,

                "expected":
                    expected_codes,

                "found":
                    list(headers),

                "missing":
                    missing_headers,
            })


        physical = sorted(
            headers.items(),
            key=lambda pair:
                pair[1]["center"]
        )


        observed_order = [
            code
            for code, _
            in physical
        ]


        if (
            len(headers)
            ==
            len(expected_codes)
            and
            observed_order
            !=
            expected_codes
        ):

            header_issues.append({
                "page":
                    page_no,

                "reason":
                    "PHYSICAL_ORDER_MISMATCH",

                "expected":
                    expected_codes,

                "observed":
                    observed_order,
            })


        for code, item in physical:

            header_evidence.append({
                "page":
                    page_no,

                "official_code":
                    code,

                "x0":
                    item["x0"],

                "x1":
                    item["x1"],

                "center":
                    item["center"],

                "top":
                    item["top"],

                "text":
                    item["text"],
            })


print(
    "\n========== HEADER RECONCILIATION =========="
)

print(
    "PDF_PAGES:",
    EXPECTED_PAGES
)

print(
    "HEADER_ISSUES:",
    len(header_issues)
)

print(
    "OFFICIAL_COURSE_CODES:",
    len(all_official_codes)
)


header_pass = (
    len(header_issues) == 0
)


print(
    "HEADER_RECONCILIATION:",
    (
        "PASS"
        if header_pass
        else
        "NEEDS_REVIEW"
    )
)


if not header_pass:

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
        "Header reconciliation failed."
    )


# --------------------------------------------------
# PDF NUMERIC EXTRACTION
#
# Anchor every physical GM / KKR row.
# --------------------------------------------------

numeric_rows = []

unresolved_category_rows = []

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


    # College codes on actual table rows.
    college_words = []

    for word in words:

        top = float(
            word["top"]
        )

        if not (
            150.0
            <= top
            <= 570.0
        ):
            continue

        text = (
            word["text"]
            .strip()
        )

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


    category_words = [
        word
        for word in words
        if (
            word["text"].strip()
            in {
                "GM",
                "KKR",
            }
            and
            150.0
            <= float(word["top"])
            <= 570.0
        )
    ]


    for category_word in category_words:

        category = (
            category_word[
                "text"
            ]
            .strip()
        )

        row_top = float(
            category_word["top"]
        )


        # Find college code on same physical row.
        college_candidates = [
            (
                abs(
                    float(word["top"])
                    -
                    row_top
                ),
                code,
                word,
            )
            for code, word
            in college_words
            if abs(
                float(word["top"])
                -
                row_top
            ) <= 5.5
        ]


        if not college_candidates:

            unresolved_category_rows.append({
                "page":
                    page_no,

                "category":
                    category,

                "row_top":
                    row_top,

                "reason":
                    "COLLEGE_CODE_NOT_FOUND",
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


        # Any numeric word on the same physical row
        # and to the right of the category label is
        # a cutoff candidate.
        rank_words = []

        category_right = float(
            category_word["x1"]
        )


        for word in words:

            text_value = (
                word["text"]
                .strip()
            )

            if not re.fullmatch(
                r"\d+",
                text_value
            ):
                continue


            if abs(
                float(word["top"])
                -
                row_top
            ) > 5.5:
                continue


            if float(word["x0"]) < (
                category_right
                +
                8.0
            ):
                continue


            rank_words.append(
                word
            )


        for rank_word in rank_words:

            rank_center = center_x(
                rank_word
            )


            distances = sorted(
                (
                    abs(
                        rank_center
                        -
                        header[
                            "center"
                        ]
                    ),
                    code,
                    header[
                        "center"
                    ],
                )
                for code, header
                in headers.items()
            )


            best_delta, best_code, best_x = (
                distances[0]
            )

            second_delta = (
                distances[1][0]
                if len(distances) > 1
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
                    category,

                "closing_rank":
                    int(
                        rank_word[
                            "text"
                        ]
                    ),

                "official_course_code":
                    best_code,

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

                "rank_top":
                    float(
                        rank_word[
                            "top"
                        ]
                    ),

                "header_center":
                    best_x,

                "nearest_delta":
                    best_delta,

                "second_delta":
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

                    "category":
                        category,

                    "closing_rank":
                        record[
                            "closing_rank"
                        ],

                    "official_course_code":
                        best_code,

                    "nearest_margin":
                        margin,
                })


# --------------------------------------------------
# Remove exact extraction duplicates.
# --------------------------------------------------

dedup = {}

for row in numeric_rows:

    key = (
        row["page"],
        row["college_code"],
        row["category"],
        row["closing_rank"],
        round(
            row["rank_x0"],
            3
        ),
        round(
            row["rank_top"],
            3
        ),
    )

    dedup[key] = row


numeric_rows = list(
    dedup.values()
)


pdf_counter = Counter(
    (
        row["college_code"],
        row["category"],
        row["closing_rank"],
    )
    for row in numeric_rows
)


pdf_duplicate_numeric_keys = sum(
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
    len(missing)
)


pdf_categories = Counter(
    row["category"]
    for row in numeric_rows
)


print(
    "\n========== NUMERIC RECONCILIATION =========="
)

print(
    "PDF_EXTRACTED_RECORDS:",
    len(numeric_rows)
)

print(
    "PDF_GM:",
    pdf_categories["GM"]
)

print(
    "PDF_KKR:",
    pdf_categories["KKR"]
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
    pdf_duplicate_numeric_keys
)

print(
    "UNRESOLVED_CATEGORY_ROWS:",
    len(
        unresolved_category_rows
    )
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


if unresolved_category_rows:

    print(
        "\nUNRESOLVED ROW EXAMPLES:"
    )

    for item in (
        unresolved_category_rows[:25]
    ):

        print(
            json.dumps(
                item
            )
        )


numeric_pass = (
    len(numeric_rows)
        == EXPECTED_RECORDS
    and
    pdf_categories["GM"]
        == EXPECTED_GM
    and
    pdf_categories["KKR"]
        == EXPECTED_KKR
    and
    matched
        == EXPECTED_RECORDS
    and
    len(missing)
        == 0
    and
    len(extra)
        == 0
    and
    pdf_duplicate_numeric_keys
        == 0
    and
    len(
        unresolved_category_rows
    )
        == 0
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
# CROSSWALK + GEOMETRY
# --------------------------------------------------

crosswalk = defaultdict(
    lambda: {
        "codes":
            set(),

        "names":
            set(),

        "records":
            0,

        "gm":
            0,

        "kkr":
            0,
    }
)


column_rows = []


if numeric_pass:

    for row in numeric_rows:

        key = (
            row["college_code"],
            row["category"],
            row["closing_rank"],
        )

        csv_row = csv_by_key[
            key
        ]


        official = (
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


        item = crosswalk[
            official
        ]

        item[
            "codes"
        ].add(
            internal_code
        )

        item[
            "names"
        ].add(
            internal_name
        )

        item[
            "records"
        ] += 1

        item[
            row[
                "category"
            ].lower()
        ] += 1


        column_rows.append({
            **row,

            "internal_branch_code":
                internal_code,

            "internal_branch_name":
                internal_name,
        })


crosswalk_rows = []

crosswalk_conflicts = []


print(
    "\n========== OFFICIAL -> INTERNAL CROSSWALK =========="
)


for official in all_official_codes:

    item = crosswalk.get(
        official
    )


    if not item:

        result = {
            "official_code":
                official,

            "internal_codes":
                "",

            "internal_names":
                "",

            "records":
                0,

            "gm":
                0,

            "kkr":
                0,

            "status":
                "NO_RECORDS",
        }

        crosswalk_rows.append(
            result
        )

        print(
            official
            +
            " -> NO_RECORDS"
        )

        continue


    codes = sorted(
        item["codes"]
    )

    names = sorted(
        item["names"]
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
            official,

        "internal_codes":
            "|".join(codes),

        "internal_names":
            "|".join(names),

        "records":
            item["records"],

        "gm":
            item["gm"],

        "kkr":
            item["kkr"],

        "status":
            status,
    }


    crosswalk_rows.append(
        result
    )


    print(
        "{} -> {} | {} | RECORDS={} GM={} KKR={} | {}".format(
            official,
            "|".join(codes),
            "|".join(names),
            item["records"],
            item["gm"],
            item["kkr"],
            status,
        )
    )


    if status == "REVIEW":

        crosswalk_conflicts.append(
            result
        )


margins = sorted(
    row["nearest_margin"]
    for row in column_rows
)


deltas = sorted(
    row["nearest_delta"]
    for row in column_rows
)


print(
    "CROSSWALK_ENTRIES:",
    len(crosswalk_rows)
)

print(
    "CROSSWALK_CONFLICTS:",
    len(
        crosswalk_conflicts
    )
)

print(
    "GEOMETRY_ISSUES:",
    len(
        geometry_issues
    )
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
            statistics.median(
                margins
            ),
            3
        )
    )

    print(
        "MAX_NEAREST_DELTA:",
        round(
            max(deltas),
            3
        )
    )


geometry_pass = (
    numeric_pass
    and
    len(column_rows)
        == EXPECTED_RECORDS
    and
    len(geometry_issues)
        == 0
)


semantic_pass = (
    geometry_pass
    and
    len(
        crosswalk_conflicts
    )
        == 0
)


# --------------------------------------------------
# EVIDENCE
# --------------------------------------------------

stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


header_path = (
    verify_dir /
    (
        "comedk-2025-r1-header-evidence-v1-"
        + stamp
        + ".csv"
    )
)


with header_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "official_code",
        "x0",
        "x1",
        "center",
        "top",
        "text",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()
    writer.writerows(
        header_evidence
    )


numeric_path = (
    verify_dir /
    (
        "comedk-2025-r1-pdf-numeric-records-v1-"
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
        "official_course_code",
        "rank_x0",
        "rank_x1",
        "rank_top",
        "header_center",
        "nearest_delta",
        "second_delta",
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
        "comedk-2025-r1-column-evidence-v1-"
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
        "header_center",
        "nearest_delta",
        "second_delta",
        "nearest_margin",
        "ambiguous",
        "internal_branch_code",
        "internal_branch_name",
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
        "comedk-2025-r1-course-crosswalk-v1-"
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
        "gm",
        "kkr",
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
        "comedk-2025-r1-verification-summary-v1-"
        + stamp
        + ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2025 Round 1",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "official_pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        len(csv_rows),

    "csv_gm":
        category_counts["GM"],

    "csv_kkr":
        category_counts["KKR"],

    "official_course_codes":
        len(all_official_codes),

    "header_issues":
        len(header_issues),

    "header_reconciliation":
        (
            "PASS"
            if header_pass
            else
            "NEEDS_REVIEW"
        ),

    "pdf_extracted_records":
        len(numeric_rows),

    "pdf_gm":
        pdf_categories["GM"],

    "pdf_kkr":
        pdf_categories["KKR"],

    "matched_records":
        matched,

    "csv_missing_from_pdf":
        len(missing),

    "pdf_extra_records":
        len(extra),

    "unresolved_category_rows":
        len(
            unresolved_category_rows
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

    "header_evidence":
        str(
            header_path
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

    "publication":
        "NONE",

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
    "\n========== FINAL 2025 R1 SUMMARY =========="
)

print(
    "HEADER_RECONCILIATION:",
    (
        "PASS"
        if header_pass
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
    "HEADER_EVIDENCE:",
    header_path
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
        "2025 Round 1 numeric reconciliation failed."
    )

if not geometry_pass:
    raise RuntimeError(
        "2025 Round 1 geometry reconciliation failed."
    )

if not semantic_pass:
    raise RuntimeError(
        "2025 Round 1 semantic validation requires review."
    )