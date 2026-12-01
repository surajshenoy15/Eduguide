import csv
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pdfplumber


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2024_Round1.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round1-official-20240712.pdf"
)

verify_dir = (
    root /
    "data/verification"
)

expected_csv_sha = (
    "76e7c8d2f9a938d87b1886648e6bad9c"
    "51098df13122580767d0ee3210fa2436"
)

expected_pdf_sha = (
    "51eee72a21c08e44d80aa8ab8865fd4e"
    "7fe4acd6d2abed23f50918a4401a86db"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def center_y(word):
    return (
        float(word["top"])
        +
        float(word["bottom"])
    ) / 2.0


def numeric_key(
    college_code,
    category,
    rank
):
    return (
        college_code,
        category,
        int(rank)
    )


if not csv_path.is_file():
    raise RuntimeError(
        "COMEDK 2024 Round 1 CSV missing."
    )

if not pdf_path.is_file():
    raise RuntimeError(
        "Official COMEDK 2024 Round 1 PDF missing."
    )


csv_sha = sha256(csv_path)
pdf_sha = sha256(pdf_path)


if csv_sha != expected_csv_sha:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if pdf_sha != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    reader = csv.DictReader(f)
    csv_rows = list(reader)


csv_keys = [
    numeric_key(
        row["college_code"].strip(),
        row["category"].strip(),
        int(row["closing_rank"])
    )
    for row in csv_rows
]


csv_counter = Counter(
    csv_keys
)

csv_duplicates = {
    key: count
    for key, count
    in csv_counter.items()
    if count > 1
}


csv_categories = Counter(
    row["category"].strip()
    for row in csv_rows
)


print(
    "\n========== COMEDK 2024 ROUND 1 NUMERIC V2 =========="
)

print("CSV_SHA256:", csv_sha)
print("PDF_SHA256:", pdf_sha)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "CSV_GM:",
    csv_categories.get(
        "GM",
        0
    )
)

print(
    "CSV_KKR:",
    csv_categories.get(
        "KKR",
        0
    )
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    sum(
        count - 1
        for count
        in csv_duplicates.values()
    )
)


if len(csv_rows) != 1196:
    raise RuntimeError(
        "Expected 1196 CSV records."
    )


college_re = re.compile(
    r"^E\d{3}$"
)

category_re = re.compile(
    r"^(GM|KKR)$"
)

rank_re = re.compile(
    r"^\d{1,6}$"
)


pdf_records = []

page_audit = []

unresolved_row_anchors = []


with pdfplumber.open(pdf_path) as doc:

    if len(doc.pages) != 112:
        raise RuntimeError(
            "Expected 112-page official PDF."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        college_words = [
            word
            for word in words
            if college_re.fullmatch(
                word["text"].strip()
            )
        ]

        # Seat category values are in the right-side
        # category column. Some college names contain
        # tokens such as "GM" (for example E051:
        # "GM Institute of Technology").
        #
        # V1 incorrectly treated such college-name
        # tokens as category anchors when they shared
        # the same Y coordinate as the true category.
        #
        # Restrict GM/KKR anchors to the actual
        # seat-category region of the official PDF.
        category_words = [
            word
            for word in words
            if (
                category_re.fullmatch(
                    word["text"].strip()
                )
                and
                float(word["x0"]) >= 250.0
            )
        ]


        row_anchors = []


        for cat in category_words:

            cat_y = center_y(cat)

            candidates = [
                college
                for college
                in college_words
                if (
                    float(
                        college["x0"]
                    )
                    <
                    float(cat["x0"])
                    and
                    abs(
                        center_y(
                            college
                        )
                        -
                        cat_y
                    )
                    <= 8.0
                )
            ]


            if not candidates:

                unresolved_row_anchors.append({
                    "page": page_no,
                    "category":
                        cat["text"].strip(),
                    "category_y":
                        round(
                            cat_y,
                            2
                        )
                })

                continue


            college = min(
                candidates,
                key=lambda w: (
                    abs(
                        center_y(w)
                        -
                        cat_y
                    ),
                    abs(
                        float(cat["x0"])
                        -
                        float(w["x1"])
                    )
                )
            )


            row_anchors.append({
                "college_code":
                    college["text"].strip(),

                "category":
                    cat["text"].strip(),

                "row_y":
                    (
                        center_y(college)
                        +
                        cat_y
                    ) / 2.0,

                "category_x1":
                    float(
                        cat["x1"]
                    ),
            })


        numeric_words = []

        for word in words:

            text_value = (
                word["text"]
                .strip()
                .replace(",", "")
            )

            if not rank_re.fullmatch(
                text_value
            ):
                continue


            value = int(
                text_value
            )


            if value < 1:
                continue

            if value > 200000:
                continue


            numeric_words.append({
                "text":
                    text_value,

                "rank":
                    value,

                "x0":
                    float(
                        word["x0"]
                    ),

                "x1":
                    float(
                        word["x1"]
                    ),

                "y":
                    center_y(
                        word
                    ),
            })


        assigned = []


        for number in numeric_words:

            candidates = []

            for anchor in row_anchors:

                if (
                    number["x0"]
                    <=
                    anchor[
                        "category_x1"
                    ]
                    + 3.0
                ):
                    continue


                delta = abs(
                    number["y"]
                    -
                    anchor["row_y"]
                )


                if delta <= 9.0:

                    candidates.append(
                        (
                            delta,
                            anchor
                        )
                    )


            if not candidates:
                continue


            candidates.sort(
                key=lambda item:
                    item[0]
            )


            delta, anchor = (
                candidates[0]
            )


            # If two rows are almost equally close,
            # do not guess.
            ambiguous = False

            if len(candidates) > 1:

                if (
                    candidates[1][0]
                    -
                    candidates[0][0]
                    <
                    1.0
                ):
                    ambiguous = True


            if ambiguous:
                continue


            record = {
                "page":
                    page_no,

                "college_code":
                    anchor[
                        "college_code"
                    ],

                "category":
                    anchor[
                        "category"
                    ],

                "closing_rank":
                    number["rank"],

                "rank_x0":
                    round(
                        number["x0"],
                        2
                    ),

                "rank_x1":
                    round(
                        number["x1"],
                        2
                    ),

                "rank_y":
                    round(
                        number["y"],
                        2
                    ),

                "row_y":
                    round(
                        anchor["row_y"],
                        2
                    ),

                "vertical_delta":
                    round(
                        delta,
                        2
                    ),
            }


            assigned.append(
                record
            )


        # Remove duplicate extraction at identical
        # rank coordinates if pdfplumber emitted any.
        unique = {}

        for record in assigned:

            identity = (
                record[
                    "college_code"
                ],

                record[
                    "category"
                ],

                record[
                    "closing_rank"
                ],

                record[
                    "rank_x0"
                ],

                record[
                    "rank_y"
                ],
            )

            unique[
                identity
            ] = record


        assigned = list(
            unique.values()
        )


        pdf_records.extend(
            assigned
        )


        categories = Counter(
            record[
                "category"
            ]
            for record in assigned
        )


        page_audit.append({
            "page":
                page_no,

            "row_anchors":
                len(
                    row_anchors
                ),

            "records":
                len(
                    assigned
                ),

            "gm_records":
                categories.get(
                    "GM",
                    0
                ),

            "kkr_records":
                categories.get(
                    "KKR",
                    0
                ),

            "max_vertical_delta":
                max(
                    (
                        record[
                            "vertical_delta"
                        ]
                        for record
                        in assigned
                    ),
                    default=0
                ),
        })


pdf_keys = [
    numeric_key(
        record[
            "college_code"
        ],
        record[
            "category"
        ],
        record[
            "closing_rank"
        ]
    )
    for record
    in pdf_records
]


pdf_counter = Counter(
    pdf_keys
)


pdf_duplicates = {
    key: count
    for key, count
    in pdf_counter.items()
    if count > 1
}


missing_counter = (
    csv_counter
    -
    pdf_counter
)

extra_counter = (
    pdf_counter
    -
    csv_counter
)


missing_count = sum(
    missing_counter.values()
)

extra_count = sum(
    extra_counter.values()
)


matched_count = (
    len(csv_rows)
    -
    missing_count
)


pdf_categories = Counter(
    record["category"]
    for record
    in pdf_records
)


print(
    "\n========== PAGE EXTRACTION AUDIT =========="
)

for item in page_audit:

    print(
        "PAGE={:03d} ROW_ANCHORS={} "
        "RANKS={} GM={} KKR={} "
        "MAX_DY={:.2f}".format(
            item["page"],
            item[
                "row_anchors"
            ],
            item[
                "records"
            ],
            item[
                "gm_records"
            ],
            item[
                "kkr_records"
            ],
            item[
                "max_vertical_delta"
            ],
        )
    )


print(
    "\n========== NUMERIC RECONCILIATION =========="
)

print(
    "PDF_EXTRACTED_RECORDS:",
    len(pdf_records)
)

print(
    "PDF_GM:",
    pdf_categories.get(
        "GM",
        0
    )
)

print(
    "PDF_KKR:",
    pdf_categories.get(
        "KKR",
        0
    )
)

print(
    "MATCHED_RECORDS:",
    matched_count
)

print(
    "CSV_MISSING_FROM_PDF:",
    missing_count
)

print(
    "PDF_EXTRA_RECORDS:",
    extra_count
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    sum(
        count - 1
        for count
        in csv_duplicates.values()
    )
)

print(
    "PDF_DUPLICATE_NUMERIC_KEYS:",
    sum(
        count - 1
        for count
        in pdf_duplicates.values()
    )
)

print(
    "UNRESOLVED_ROW_ANCHORS:",
    len(
        unresolved_row_anchors
    )
)


if missing_counter:

    print(
        "\n========== MISSING EXAMPLES =========="
    )

    for key, count in list(
        sorted(
            missing_counter.items()
        )
    )[:30]:

        print(
            "MISSING:",
            key,
            "COUNT=",
            count
        )


if extra_counter:

    print(
        "\n========== EXTRA EXAMPLES =========="
    )

    for key, count in list(
        sorted(
            extra_counter.items()
        )
    )[:30]:

        print(
            "EXTRA:",
            key,
            "COUNT=",
            count
        )


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


records_path = (
    verify_dir /
    (
        "comedk-2024-r1-pdf-numeric-records-v2-"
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
        "college_code",
        "category",
        "closing_rank",
        "rank_x0",
        "rank_x1",
        "rank_y",
        "row_y",
        "vertical_delta",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        pdf_records
    )


page_path = (
    verify_dir /
    (
        "comedk-2024-r1-page-audit-v2-"
        + stamp
        + ".csv"
    )
)


with page_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    fields = [
        "page",
        "row_anchors",
        "records",
        "gm_records",
        "kkr_records",
        "max_vertical_delta",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        page_audit
    )


reconciliation_pass = all([
    len(pdf_records)
        == 1196,

    matched_count
        == 1196,

    missing_count
        == 0,

    extra_count
        == 0,

    pdf_categories.get(
        "GM",
        0
    ) == 864,

    pdf_categories.get(
        "KKR",
        0
    ) == 332,

    len(
        unresolved_row_anchors
    ) == 0,

    sum(
        count - 1
        for count
        in csv_duplicates.values()
    ) == 0,

    sum(
        count - 1
        for count
        in pdf_duplicates.values()
    ) == 0,
])


status = (
    "PASS"
    if reconciliation_pass
    else "NEEDS_PARSER_REVIEW"
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "csv_sha256":
        csv_sha,

    "official_pdf_sha256":
        pdf_sha,

    "csv_records":
        len(csv_rows),

    "pdf_extracted_records":
        len(pdf_records),

    "csv_gm":
        csv_categories.get(
            "GM",
            0
        ),

    "csv_kkr":
        csv_categories.get(
            "KKR",
            0
        ),

    "pdf_gm":
        pdf_categories.get(
            "GM",
            0
        ),

    "pdf_kkr":
        pdf_categories.get(
            "KKR",
            0
        ),

    "matched_records":
        matched_count,

    "missing_from_pdf":
        missing_count,

    "extra_from_pdf":
        extra_count,

    "csv_duplicate_numeric_keys":
        sum(
            count - 1
            for count
            in csv_duplicates.values()
        ),

    "pdf_duplicate_numeric_keys":
        sum(
            count - 1
            for count
            in pdf_duplicates.values()
        ),

    "unresolved_row_anchors":
        len(
            unresolved_row_anchors
        ),

    "numeric_reconciliation":
        status,

    "records_report":
        str(records_path),

    "page_audit_report":
        str(page_path),

    "database_validation":
        "NOT_YET_PERFORMED",

    "final_verdict":
        "NEEDS_REVIEW",

    "database_writes":
        0,

    "source_csv_modified":
        False,

    "publication_authorized":
        False,

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
}


report_path = (
    verify_dir /
    (
        "comedk-2024-r1-numeric-audit-v2-"
        + stamp
        + ".json"
    )
)


with report_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        report,
        f,
        indent=2,
        ensure_ascii=False
    )


print(
    "\n========== FINAL NUMERIC SUMMARY =========="
)

print(
    "CSV_RECORDS:",
    len(csv_rows)
)

print(
    "PDF_EXTRACTED_RECORDS:",
    len(pdf_records)
)

print(
    "MATCHED_RECORDS:",
    matched_count
)

print(
    "GM_CSV:",
    csv_categories.get(
        "GM",
        0
    )
)

print(
    "GM_PDF:",
    pdf_categories.get(
        "GM",
        0
    )
)

print(
    "KKR_CSV:",
    csv_categories.get(
        "KKR",
        0
    )
)

print(
    "KKR_PDF:",
    pdf_categories.get(
        "KKR",
        0
    )
)

print(
    "CSV_MISSING_FROM_PDF:",
    missing_count
)

print(
    "PDF_EXTRA_RECORDS:",
    extra_count
)

print(
    "UNRESOLVED_ROW_ANCHORS:",
    len(
        unresolved_row_anchors
    )
)

print(
    "NUMERIC_RECONCILIATION:",
    status
)

print(
    "RECORDS_REPORT:",
    records_path
)

print(
    "PAGE_AUDIT_REPORT:",
    page_path
)

print(
    "SUMMARY_REPORT:",
    report_path
)

print(
    "DATABASE_WRITES: NONE"
)

print(
    "SOURCE_CSV_CHANGES: NONE"
)

print(
    "PUBLICATION: NONE"
)

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)
