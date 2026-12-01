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
    "data/historical/COMEDK_2025_Round2.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2025-round2-official-20250812.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


EXPECTED_CSV_SHA = (
    "d1f8966560691fb9ed1b4cd0db6e10b5"
    "07d68618e6430b011abe1992535742b2"
)

EXPECTED_PDF_SHA = (
    "4134cc9addb077e594916c5ab8efb8c8"
    "a5be7feb4f3615262820f7343bdeb841"
)

EXPECTED_RECORDS = 174
EXPECTED_KKR = 174
EXPECTED_PAGES = 70


# Layout proven by adaptive V2 diagnostic.
BLOCKS = [
    (1,  7,  ["AD","AE","AG","AI","AL","AR","AS"]),
    (8,  14, ["AU","AVE","BD","BDC","BFD","BID","BLD"]),
    (15, 21, ["BM","BP","BT","CA","CAD","CB","CBD"]),
    (22, 28, ["CC","CCA","CCS","CD","CE","CG","CH"]),
    (29, 35, ["CI","CIT","CK","CM","CN","CO","CR"]),
    (36, 42, ["CSB","CS","CSD","CV","CX","CY","DS"]),
    (43, 49, ["ECE","EC","ECV","EE","EI","ES"]),
    (50, 56, ["ET","IAR","IC","IDA","IM","INT","IP"]),
    (57, 63, ["IS","IST","MAE","MD","ME","MR","MT"]),
    (64, 70, ["RA","RI","ROB","UE","VL","TX","VLS"]),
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


def layout_for_page(page_no):

    for start, end, codes in BLOCKS:

        if start <= page_no <= end:
            return codes

    raise RuntimeError(
        f"No layout for page {page_no}"
    )


# ==================================================
# SOURCE LOCK
# ==================================================

actual_csv_sha = sha256(
    csv_path
)

actual_pdf_sha = sha256(
    pdf_path
)


if actual_csv_sha != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if actual_pdf_sha != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "PDF checksum mismatch."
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
        f"Expected {EXPECTED_RECORDS} CSV records."
    )


categories = Counter(
    norm(row["category"]).upper()
    for row in csv_rows
)


if categories != Counter({
    "KKR": EXPECTED_KKR
}):
    raise RuntimeError(
        "Unexpected category distribution: "
        + repr(categories)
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


all_official_codes = []

for _, _, codes in BLOCKS:
    all_official_codes.extend(
        codes
    )


if len(all_official_codes) != 69:
    raise RuntimeError(
        "Official layout should contain 69 codes."
    )

if len(set(all_official_codes)) != 69:
    raise RuntimeError(
        "Official layout contains duplicate codes."
    )


print(
    "\n========== SOURCE LOCK =========="
)

print(
    "CSV_SHA256:",
    actual_csv_sha
)

print(
    "PDF_SHA256:",
    actual_pdf_sha
)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "CSV_KKR:",
    categories["KKR"]
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicate_keys
)

print(
    "OFFICIAL_LAYOUT_CODES:",
    len(all_official_codes)
)


# ==================================================
# HEADER EXTRACTION
# ==================================================

def detect_headers(words, expected_codes):

    header_words = [
        word
        for word in words
        if (
            float(word["x0"]) >= 350.0
            and
            float(word["top"]) <= 360.0
        )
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


            for following in header_words[
                index + 1:
                index + 10
            ]:

                if abs(
                    float(following["top"])
                    -
                    float(word["top"])
                ) > 6.0:
                    continue


                gap = (
                    float(following["x0"])
                    -
                    float(word["x1"])
                )


                if not (
                    -3.0 <= gap <= 22.0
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
            key=lambda word: (
                float(word["top"]),
                float(word["x0"]),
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


        expected_codes = layout_for_page(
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

                "missing":
                    missing_headers,

                "found":
                    list(headers),
            })


        observed = [
            code
            for code, _
            in sorted(
                headers.items(),
                key=lambda pair:
                    pair[1]["center"]
            )
        ]


        if (
            len(headers)
            ==
            len(expected_codes)
            and
            observed
            !=
            expected_codes
        ):

            header_issues.append({
                "page":
                    page_no,

                "reason":
                    "ORDER_MISMATCH",

                "expected":
                    expected_codes,

                "observed":
                    observed,
            })


        for code, item in headers.items():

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


header_pass = (
    len(header_issues) == 0
)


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

    for issue in header_issues[:20]:
        print(
            json.dumps(
                issue
            )
        )

    raise RuntimeError(
        "Header reconciliation failed."
    )


# ==================================================
# NUMERIC EXTRACTION
# ==================================================

numeric_rows = []

unresolved_kkr_rows = []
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


    # College codes sit in the left section.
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


    kkr_words = [
        word
        for word in words
        if (
            word["text"].strip()
            ==
            "KKR"
            and
            150.0
            <= float(word["top"])
            <= 570.0
        )
    ]


    for category_word in kkr_words:

        row_top = float(
            category_word[
                "top"
            ]
        )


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

            unresolved_kkr_rows.append({
                "page":
                    page_no,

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


        category_right = float(
            category_word[
                "x1"
            ]
        )


        rank_words = []


        for word in words:

            value = (
                word["text"]
                .strip()
            )


            if not re.fullmatch(
                r"\d+",
                value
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
                        item["center"]
                    ),
                    code,
                    item["center"],
                )
                for code, item
                in headers.items()
            )


            if not distances:
                raise RuntimeError(
                    f"No headers on page {page_no}"
                )


            best_delta, best_code, best_center = (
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
                    "KKR",

                "closing_rank":
                    int(
                        rank_word["text"]
                    ),

                "official_course_code":
                    best_code,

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

                "header_center":
                    best_center,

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

                    "closing_rank":
                        record[
                            "closing_rank"
                        ],

                    "official_course_code":
                        best_code,

                    "nearest_margin":
                        margin,
                })


# Deduplicate only identical physical cells.
physical_dedup = {}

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

    physical_dedup[
        key
    ] = row


numeric_rows = list(
    physical_dedup.values()
)


pdf_counter = Counter(
    (
        row["college_code"],
        row["category"],
        row["closing_rank"],
    )
    for row in numeric_rows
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
    "PDF_KKR:",
    sum(
        1
        for row in numeric_rows
        if row["category"] == "KKR"
    )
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
    "UNRESOLVED_KKR_ROWS:",
    len(
        unresolved_kkr_rows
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


if unresolved_kkr_rows:

    print(
        "\nUNRESOLVED KKR EXAMPLES:"
    )

    for item in (
        unresolved_kkr_rows[:25]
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
    matched
        == EXPECTED_RECORDS
    and
    len(missing)
        == 0
    and
    len(extra)
        == 0
    and
    pdf_duplicate_keys
        == 0
    and
    len(
        unresolved_kkr_rows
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


# ==================================================
# CROSSWALK + GEOMETRY
# ==================================================

crosswalk = defaultdict(
    lambda: {
        "codes":
            set(),

        "names":
            set(),

        "records":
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


        source = csv_by_key[
            key
        ]


        official = (
            row[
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
            official
        ]["codes"].add(
            internal_code
        )

        crosswalk[
            official
        ]["names"].add(
            internal_name
        )

        crosswalk[
            official
        ]["records"] += 1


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

        "status":
            status,
    }


    crosswalk_rows.append(
        result
    )


    print(
        "{} -> {} | {} | RECORDS={} | {}".format(
            official,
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
            min(margins),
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


# ==================================================
# EVIDENCE
# ==================================================

stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


header_path = (
    verify_dir /
    (
        "comedk-2025-r2-header-evidence-v1-"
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
        "comedk-2025-r2-pdf-numeric-records-v1-"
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
        "comedk-2025-r2-column-evidence-v1-"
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
        "comedk-2025-r2-course-crosswalk-v1-"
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
        "comedk-2025-r2-verification-summary-v1-"
        + stamp
        + ".json"
    )
)


summary = {
    "dataset":
        "COMEDK 2025 Round 2",

    "official_notified_date":
        "2025-08-12",

    "csv_sha256":
        EXPECTED_CSV_SHA,

    "official_pdf_sha256":
        EXPECTED_PDF_SHA,

    "official_pdf_pages":
        EXPECTED_PAGES,

    "csv_records":
        len(csv_rows),

    "csv_kkr":
        categories["KKR"],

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

    "matched_records":
        matched,

    "csv_missing_from_pdf":
        len(missing),

    "pdf_extra_records":
        len(extra),

    "pdf_duplicate_numeric_keys":
        pdf_duplicate_keys,

    "unresolved_kkr_rows":
        len(
            unresolved_kkr_rows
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
    "\n========== FINAL 2025 R2 SUMMARY =========="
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
        "2025 Round 2 numeric reconciliation failed."
    )

if not geometry_pass:
    raise RuntimeError(
        "2025 Round 2 geometry reconciliation failed."
    )

if not semantic_pass:
    raise RuntimeError(
        "2025 Round 2 semantic validation requires review."
    )