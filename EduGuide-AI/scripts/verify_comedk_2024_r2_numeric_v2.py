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
    "data/historical/COMEDK_2024_Round2.csv"
)

pdf_path = (
    root /
    "data/verification/official-snapshots/"
    "comedk-2024-round2-phase2-official-20240807.pdf"
)

verify_dir = (
    root /
    "data/verification"
)


EXPECTED_CSV_SHA = (
    "a716d5b6784c7c7cc0e5dca057ac2dd"
    "911f2351787437a988b144672746f58e7"
)

EXPECTED_PDF_SHA = (
    "dd806d4b39608981f45e895259cda4b8"
    "56fe8c9ba9a0b475ca97fca43f871b30"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if not csv_path.is_file():
    raise RuntimeError(
        "Round 2 CSV missing."
    )

if not pdf_path.is_file():
    raise RuntimeError(
        "Official Round 2 PDF missing."
    )


csv_sha = sha256(
    csv_path
)

pdf_sha = sha256(
    pdf_path
)


if csv_sha != EXPECTED_CSV_SHA:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if pdf_sha != EXPECTED_PDF_SHA:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    reader = csv.DictReader(f)
    csv_rows = list(reader)


expected_fields = [
    "exam",
    "year",
    "round",
    "college_code",
    "college",
    "branch_code",
    "branch",
    "category",
    "closing_rank",
]


if reader.fieldnames != expected_fields:
    raise RuntimeError(
        "Unexpected CSV fields: {}".format(
            reader.fieldnames
        )
    )


if len(csv_rows) != 543:
    raise RuntimeError(
        "Expected 543 CSV records."
    )


bad_categories = [
    row
    for row in csv_rows
    if row[
        "category"
    ].strip().upper() != "GM"
]


if bad_categories:
    raise RuntimeError(
        "Round 2 CSV contains non-GM records."
    )


def csv_numeric_key(row):

    return (
        row[
            "college_code"
        ].strip(),

        row[
            "category"
        ].strip().upper(),

        int(
            float(
                row[
                    "closing_rank"
                ]
            )
        ),
    )


csv_keys = [
    csv_numeric_key(row)
    for row in csv_rows
]

csv_counter = Counter(
    csv_keys
)

csv_duplicate_keys = sum(
    count - 1
    for count in csv_counter.values()
    if count > 1
)


print(
    "\n========== COMEDK 2024 ROUND 2 NUMERIC V2 =========="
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
    len(
        csv_rows
    )
)

print(
    "CSV_GM:",
    sum(
        1
        for row in csv_rows
        if row[
            "category"
        ].strip().upper()
        == "GM"
    )
)

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    csv_duplicate_keys
)


pdf_records = []

page_audit = []

unresolved_category_anchors = []


with pdfplumber.open(
    pdf_path
) as doc:

    if len(
        doc.pages
    ) != 72:

        raise RuntimeError(
            "Expected 72-page official PDF."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()


        # --------------------------------------------
        # Real seat-category GM column.
        #
        # The college-name column can itself contain
        # "GM" in names such as GM Institute.
        #
        # Restricting to the real seat-category band
        # prevents the same ambiguity previously
        # encountered in 2024 Round 1.
        # --------------------------------------------

        gm_words = [
            word
            for word in words
            if (
                word[
                    "text"
                ].strip().upper()
                == "GM"

                and
                float(
                    word[
                        "x0"
                    ]
                ) >= 160.0

                and
                float(
                    word[
                        "x0"
                    ]
                ) <= 360.0

                and
                float(
                    word[
                        "top"
                    ]
                ) >= 300.0

                and
                float(
                    word[
                        "top"
                    ]
                ) <= 565.0
            )
        ]


        page_record_count = 0


        for gm_word in gm_words:

            gm_top = float(
                gm_word[
                    "top"
                ]
            )


            # Find the college code on the same row.
            college_candidates = []


            for word in words:

                text = (
                    word[
                        "text"
                    ].strip()
                )


                if not re.fullmatch(
                    r"E\d{3}",
                    text
                ):
                    continue


                top_delta = abs(
                    float(
                        word[
                            "top"
                        ]
                    )
                    -
                    gm_top
                )


                if top_delta > 3.0:
                    continue


                if float(
                    word[
                        "x0"
                    ]
                ) >= float(
                    gm_word[
                        "x0"
                    ]
                ):
                    continue


                college_candidates.append(
                    (
                        top_delta,
                        float(
                            word[
                                "x0"
                            ]
                        ),
                        text,
                        word,
                    )
                )


            if not college_candidates:

                unresolved_category_anchors.append({
                    "page":
                        page_no,

                    "gm_x0":
                        float(
                            gm_word[
                                "x0"
                            ]
                        ),

                    "gm_top":
                        gm_top,

                    "reason":
                        "NO_COLLEGE_CODE_ON_ROW",
                })

                continue


            college_candidates.sort(
                key=lambda item: (
                    item[0],
                    item[1]
                )
            )


            college_code = (
                college_candidates[
                    0
                ][
                    2
                ]
            )


            rank_words = []


            for word in words:

                raw = (
                    word[
                        "text"
                    ]
                    .replace(
                        ",",
                        ""
                    )
                    .strip()
                )


                if not re.fullmatch(
                    r"\d{1,6}",
                    raw
                ):
                    continue


                if float(
                    word[
                        "x0"
                    ]
                ) < 350.0:
                    continue


                if abs(
                    float(
                        word[
                            "top"
                        ]
                    )
                    -
                    gm_top
                ) > 3.0:
                    continue


                value = int(
                    raw
                )


                # COMEDK cutoff ranks are positive.
                if value <= 0:
                    continue


                rank_words.append(
                    (
                        float(
                            word[
                                "x0"
                            ]
                        ),
                        value,
                        word,
                    )
                )


            rank_words.sort(
                key=lambda item:
                    item[0]
            )


            for _, rank, word in rank_words:

                pdf_records.append({
                    "page":
                        page_no,

                    "college_code":
                        college_code,

                    "category":
                        "GM",

                    "closing_rank":
                        rank,

                    "rank_x0":
                        round(
                            float(
                                word[
                                    "x0"
                                ]
                            ),
                            6
                        ),

                    "rank_x1":
                        round(
                            float(
                                word[
                                    "x1"
                                ]
                            ),
                            6
                        ),

                    "rank_top":
                        round(
                            float(
                                word[
                                    "top"
                                ]
                            ),
                            6
                        ),

                    "category_x0":
                        round(
                            float(
                                gm_word[
                                    "x0"
                                ]
                            ),
                            6
                        ),

                    "category_top":
                        round(
                            gm_top,
                            6
                        ),
                })


                page_record_count += 1


        page_audit.append({
            "page":
                page_no,

            "gm_anchors":
                len(
                    gm_words
                ),

            "numeric_records":
                page_record_count,
        })


pdf_keys = [
    (
        row[
            "college_code"
        ],

        row[
            "category"
        ],

        int(
            row[
                "closing_rank"
            ]
        ),
    )
    for row in pdf_records
]


pdf_counter = Counter(
    pdf_keys
)


pdf_duplicate_keys = sum(
    count - 1
    for count in pdf_counter.values()
    if count > 1
)


missing = (
    csv_counter
    -
    pdf_counter
)

extra = (
    pdf_counter
    -
    csv_counter
)


missing_count = sum(
    missing.values()
)

extra_count = sum(
    extra.values()
)


matched_count = (
    len(
        csv_keys
    )
    -
    missing_count
)


print(
    "\n========== PDF EXTRACTION =========="
)

print(
    "PDF_EXTRACTED_RECORDS:",
    len(
        pdf_records
    )
)

print(
    "PDF_GM:",
    len(
        pdf_records
    )
)

print(
    "PDF_DUPLICATE_NUMERIC_KEYS:",
    pdf_duplicate_keys
)

print(
    "UNRESOLVED_GM_ANCHORS:",
    len(
        unresolved_category_anchors
    )
)


print(
    "\n========== NUMERIC RECONCILIATION =========="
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
    csv_duplicate_keys
)

print(
    "PDF_DUPLICATE_NUMERIC_KEYS:",
    pdf_duplicate_keys
)


if missing_count:

    print(
        "\n========== MISSING EXAMPLES =========="
    )

    for key, count in list(
        missing.items()
    )[:25]:

        print(
            "COUNT={} KEY={}".format(
                count,
                key
            )
        )


if extra_count:

    print(
        "\n========== EXTRA EXAMPLES =========="
    )

    for key, count in list(
        extra.items()
    )[:25]:

        print(
            "COUNT={} KEY={}".format(
                count,
                key
            )
        )


if unresolved_category_anchors:

    print(
        "\n========== UNRESOLVED GM ANCHORS =========="
    )

    for item in unresolved_category_anchors[:25]:

        print(
            json.dumps(
                item,
                ensure_ascii=False
            )
        )


numeric_pass = (
    len(
        csv_rows
    )
    == 543

    and

    len(
        pdf_records
    )
    == 543

    and

    missing_count
    == 0

    and

    extra_count
    == 0

    and

    len(
        unresolved_category_anchors
    )
    == 0
)


status = (
    "PASS"
    if numeric_pass
    else
    "NEEDS_REVIEW"
)


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


records_path = (
    verify_dir /
    (
        "comedk-2024-r2-pdf-numeric-records-v2-"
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
        "rank_top",
        "category_x0",
        "category_top",
    ]

    writer = csv.DictWriter(
        f,
        fieldnames=fields
    )

    writer.writeheader()

    writer.writerows(
        pdf_records
    )


page_audit_path = (
    verify_dir /
    (
        "comedk-2024-r2-page-audit-v2-"
        + stamp
        + ".csv"
    )
)


with page_audit_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    writer = csv.DictWriter(
        f,
        fieldnames=[
            "page",
            "gm_anchors",
            "numeric_records",
        ]
    )

    writer.writeheader()

    writer.writerows(
        page_audit
    )


report_path = (
    verify_dir /
    (
        "comedk-2024-r2-numeric-audit-v2-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 2 Phase 2",

    "csv_sha256":
        csv_sha,

    "official_pdf_sha256":
        pdf_sha,

    "official_pdf_pages":
        72,

    "csv_records":
        len(
            csv_rows
        ),

    "csv_gm_records":
        len(
            csv_rows
        ),

    "pdf_extracted_records":
        len(
            pdf_records
        ),

    "pdf_gm_records":
        len(
            pdf_records
        ),

    "matched_records":
        matched_count,

    "csv_missing_from_pdf":
        missing_count,

    "pdf_extra_records":
        extra_count,

    "csv_duplicate_numeric_keys":
        csv_duplicate_keys,

    "pdf_duplicate_numeric_keys":
        pdf_duplicate_keys,

    "unresolved_gm_anchors":
        len(
            unresolved_category_anchors
        ),

    "numeric_reconciliation":
        status,

    "numeric_evidence":
        str(
            records_path
        ),

    "page_audit":
        str(
            page_audit_path
        ),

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
    "\n========== NUMERIC V2 SUMMARY =========="
)

print(
    "CSV_RECORDS:",
    len(
        csv_rows
    )
)

print(
    "PDF_RECORDS:",
    len(
        pdf_records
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
    "UNRESOLVED_GM_ANCHORS:",
    len(
        unresolved_category_anchors
    )
)

print(
    "NUMERIC_RECONCILIATION:",
    status
)

print(
    "NUMERIC_EVIDENCE:",
    records_path
)

print(
    "PAGE_AUDIT:",
    page_audit_path
)

print(
    "REPORT:",
    report_path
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

if not numeric_pass:
    raise RuntimeError(
        "Numeric V2 did not reproduce the proven 543/543 reconciliation."
    )

print(
    "FINAL_VERDICT: NEEDS_REVIEW"
)
