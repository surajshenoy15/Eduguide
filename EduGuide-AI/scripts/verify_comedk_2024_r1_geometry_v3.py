import csv
import hashlib
import json
import sys
from collections import defaultdict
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


GROUPS = [
    (1, 14,
     ["AD","AE","AG","AI","AL","AR","AS","AU"]),

    (15, 28,
     ["AVE","BD","BM","BP","BT","CA","CB","CBD"]),

    (29, 42,
     ["CC","CCA","CCS","CD","CE","CG","CH","CI"]),

    (43, 56,
     ["CK","CM","CNW","CO","COS","CS","CSD","CST"]),

    (57, 70,
     ["CU","CV","CY","DS","ECE","EC","EE","EIE"]),

    # Corrected after direct official-PDF header inspection.
    (71, 84,
     ["EI","ES","ET","IAR","IC","IDA","IM","INT"]),

    (85, 98,
     ["IP","IS","IST","MAE","MD","ME","MR","MT"]),

    (99, 112,
     ["PTE","RA","RI","TX","UE","VL","VLS"]),
]


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def record_key(row):
    return (
        row["college_code"].strip(),
        row["category"].strip(),
        int(row["closing_rank"])
    )


def cx(word):
    return (
        float(word["x0"])
        +
        float(word["x1"])
    ) / 2.0


def expected_codes_for_page(page_no):

    for start, end, codes in GROUPS:

        if start <= page_no <= end:
            return codes

    raise RuntimeError(
        "No layout group for page {}".format(
            page_no
        )
    )


if sha256(csv_path) != expected_csv_sha:
    raise RuntimeError(
        "CSV checksum mismatch."
    )

if sha256(pdf_path) != expected_pdf_sha:
    raise RuntimeError(
        "Official PDF checksum mismatch."
    )


numeric_files = sorted(
    verify_dir.glob(
        "comedk-2024-r1-pdf-numeric-records-v2-*.csv"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

if not numeric_files:
    raise RuntimeError(
        "Numeric V2 evidence missing."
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

    numeric_rows = list(
        csv.DictReader(f)
    )


if len(csv_rows) != 1196:
    raise RuntimeError(
        "Expected 1196 CSV records."
    )

if len(numeric_rows) != 1196:
    raise RuntimeError(
        "Expected 1196 numeric records."
    )


csv_by_key = {
    record_key(row): row
    for row in csv_rows
}


numeric_by_key = {
    (
        row["college_code"].strip(),
        row["category"].strip(),
        int(row["closing_rank"])
    ): row
    for row in numeric_rows
}


if set(csv_by_key) != set(numeric_by_key):
    raise RuntimeError(
        "Numeric evidence does not match CSV key set."
    )


print(
    "\n========== COMEDK 2024 ROUND 1 GEOMETRY V3 =========="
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
    "NUMERIC_RECONCILIATION: PASS 1196/1196"
)

print(
    "NUMERIC_EVIDENCE:",
    numeric_path
)


# --------------------------------------------------
# Detect physical official header anchors.
#
# Handles both:
#   IC-Computer
# and split headers:
#   IAR  -  Information
#   IDA  -Information
# --------------------------------------------------

page_headers = {}

header_errors = []


with pdfplumber.open(
    pdf_path
) as doc:

    if len(doc.pages) != 112:
        raise RuntimeError(
            "Expected 112-page official PDF."
        )


    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        expected = expected_codes_for_page(
            page_no
        )

        words = [
            w
            for w in page.extract_words()
            if float(w["top"]) <= 200.0
        ]


        found = {}


        for code in expected:

            direct = []

            split = []


            for index, word in enumerate(
                words
            ):

                text = (
                    word["text"]
                    .strip()
                )


                # Standard form:
                # CODE-description
                if (
                    text.startswith(
                        code + "-"
                    )
                    or
                    text.startswith(
                        code + "–"
                    )
                ):

                    direct.append(
                        word
                    )

                    continue


                # Split forms:
                #
                # IAR  -  Information
                # IDA  -Information
                if text != code:
                    continue


                for following in words[
                    index + 1:
                    index + 5
                ]:

                    if abs(
                        float(
                            following["top"]
                        )
                        -
                        float(
                            word["top"]
                        )
                    ) > 3.0:
                        continue


                    gap = (
                        float(
                            following["x0"]
                        )
                        -
                        float(
                            word["x1"]
                        )
                    )


                    if gap < -2.0:
                        continue

                    if gap > 12.0:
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

                header_errors.append({
                    "page":
                        page_no,

                    "code":
                        code,

                    "reason":
                        "HEADER_NOT_FOUND",
                })

                continue


            # Header region may occasionally duplicate text.
            # Pick the uppermost candidate.
            chosen = sorted(
                candidates,
                key=lambda w: (
                    float(
                        w["top"]
                    ),
                    float(
                        w["x0"]
                    )
                )
            )[0]


            found[
                code
            ] = {
                "x0":
                    float(
                        chosen["x0"]
                    ),

                "x1":
                    float(
                        chosen["x1"]
                    ),

                "center":
                    cx(
                        chosen
                    ),

                "text":
                    chosen[
                        "text"
                    ].strip(),
            }


        physical_order = sorted(
            found,
            key=lambda code:
                found[
                    code
                ][
                    "x0"
                ]
        )


        if physical_order != expected:

            header_errors.append({
                "page":
                    page_no,

                "reason":
                    "PHYSICAL_ORDER_MISMATCH",

                "expected":
                    expected,

                "observed":
                    physical_order,
            })


        page_headers[
            page_no
        ] = found


print(
    "\n========== GROUP HEADER VALIDATION =========="
)


for group_no, (
    start,
    end,
    expected
) in enumerate(
    GROUPS,
    1
):

    issues = [
        item
        for item in header_errors
        if start
        <= item["page"]
        <= end
    ]

    print(
        "GROUP={} PAGES={}-{} "
        "HEADERS={} "
        "PAGE_ERRORS={}".format(
            group_no,
            start,
            end,
            "|".join(
                expected
            ),
            len(
                issues
            )
        )
    )


official_codes = []

for _, _, codes in GROUPS:

    for code in codes:

        if code not in official_codes:

            official_codes.append(
                code
            )


print(
    "OFFICIAL_COURSE_COLUMNS:",
    len(
        official_codes
    )
)

print(
    "HEADER_ERRORS:",
    len(
        header_errors
    )
)


if header_errors:

    print(
        "\n========== HEADER ERROR EXAMPLES =========="
    )

    for item in header_errors[:30]:

        print(
            json.dumps(
                item,
                ensure_ascii=False
            )
        )

    raise RuntimeError(
        "Corrected official header validation failed."
    )


# --------------------------------------------------
# Geometry reconciliation
# --------------------------------------------------

geometry_rows = []

geometry_issues = []

crosswalk = defaultdict(
    lambda: {
        "codes": set(),
        "names": set(),
        "records": 0,
    }
)


for key in sorted(
    csv_by_key
):

    csv_row = csv_by_key[
        key
    ]

    numeric_row = numeric_by_key[
        key
    ]

    page_no = int(
        numeric_row[
            "page"
        ]
    )

    rank_center = (
        float(
            numeric_row[
                "rank_x0"
            ]
        )
        +
        float(
            numeric_row[
                "rank_x1"
            ]
        )
    ) / 2.0


    headers = page_headers[
        page_no
    ]


    candidates = []


    for code, header in headers.items():

        delta = abs(
            rank_center
            -
            header[
                "center"
            ]
        )

        candidates.append(
            (
                delta,
                code,
                header[
                    "center"
                ]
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


    row = {
        "page":
            page_no,

        "college_code":
            csv_row[
                "college_code"
            ],

        "category":
            csv_row[
                "category"
            ],

        "closing_rank":
            int(
                csv_row[
                    "closing_rank"
                ]
            ),

        "rank_center_x":
            round(
                rank_center,
                3
            ),

        "official_course_code":
            best_code,

        "official_header_anchor_x":
            round(
                best_x,
                3
            ),

        "nearest_delta":
            round(
                best_delta,
                3
            ),

        "second_nearest_delta":
            round(
                second_delta,
                3
            ),

        "nearest_margin":
            round(
                margin,
                3
            ),

        "internal_branch_code":
            csv_row[
                "branch_code"
            ].strip(),

        "internal_branch_name":
            csv_row[
                "branch"
            ].strip(),

        "ambiguous":
            ambiguous,
    }


    geometry_rows.append(
        row
    )


    if ambiguous:

        geometry_issues.append({
            "key":
                list(
                    key
                ),

            "page":
                page_no,

            "official_code":
                best_code,

            "margin":
                margin,

            "reason":
                "LOW_COLUMN_MARGIN",
        })


    item = crosswalk[
        best_code
    ]

    item[
        "codes"
    ].add(
        csv_row[
            "branch_code"
        ].strip()
    )

    item[
        "names"
    ].add(
        csv_row[
            "branch"
        ].strip()
    )

    item[
        "records"
    ] += 1


print(
    "\n========== GEOMETRY SUMMARY =========="
)

print(
    "RECORDS_CHECKED:",
    len(
        geometry_rows
    )
)

print(
    "GEOMETRY_ISSUES:",
    len(
        geometry_issues
    )
)


margins = sorted(
    row[
        "nearest_margin"
    ]
    for row in geometry_rows
)


if margins:

    print(
        "MIN_NEAREST_MARGIN:",
        margins[0]
    )

    print(
        "MEDIAN_NEAREST_MARGIN:",
        margins[
            len(margins) // 2
        ]
    )


if geometry_issues:

    print(
        "\n========== GEOMETRY ISSUE EXAMPLES =========="
    )

    for item in geometry_issues[:30]:

        print(
            json.dumps(
                item,
                ensure_ascii=False
            )
        )


print(
    "\n========== OFFICIAL -> INTERNAL CROSSWALK =========="
)


crosswalk_rows = []

conflicts = []


for official_code in official_codes:

    item = crosswalk.get(
        official_code
    )


    if not item:

        row = {
            "official_code":
                official_code,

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
            row
        )


        print(
            "{} -> NO_RECORDS".format(
                official_code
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


    row = {
        "official_code":
            official_code,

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
        row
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
            status
        )
    )


    if status == "REVIEW":

        conflicts.append(
            row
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
        conflicts
    )
)


if conflicts:

    print(
        "\n========== CROSSWALK REVIEW ITEMS =========="
    )

    for item in conflicts:

        print(
            json.dumps(
                item,
                ensure_ascii=False
            )
        )


stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


geometry_path = (
    verify_dir /
    (
        "comedk-2024-r1-column-evidence-v3-"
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
        "rank_center_x",
        "official_course_code",
        "official_header_anchor_x",
        "nearest_delta",
        "second_nearest_delta",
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
        geometry_rows
    )


crosswalk_path = (
    verify_dir /
    (
        "comedk-2024-r1-course-crosswalk-v3-"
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


geometry_pass = (
    len(
        geometry_rows
    ) == 1196
    and
    len(
        geometry_issues
    ) == 0
    and
    len(
        header_errors
    ) == 0
)


geometry_status = (
    "PASS"
    if geometry_pass
    else "NEEDS_REVIEW"
)


report_path = (
    verify_dir /
    (
        "comedk-2024-r1-column-summary-v3-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "csv_sha256":
        expected_csv_sha,

    "official_pdf_sha256":
        expected_pdf_sha,

    "numeric_reconciliation":
        "PASS",

    "numeric_records":
        1196,

    "official_course_columns":
        len(
            official_codes
        ),

    "official_course_codes":
        official_codes,

    "group6_corrected_codes":
        [
            "EI",
            "ES",
            "ET",
            "IAR",
            "IC",
            "IDA",
            "IM",
            "INT",
        ],

    "header_errors":
        len(
            header_errors
        ),

    "records_checked":
        len(
            geometry_rows
        ),

    "geometry_issues":
        len(
            geometry_issues
        ),

    "crosswalk_entries":
        len(
            crosswalk_rows
        ),

    "crosswalk_conflicts":
        len(
            conflicts
        ),

    "geometry_reconciliation":
        geometry_status,

    "geometry_evidence":
        str(
            geometry_path
        ),

    "crosswalk_evidence":
        str(
            crosswalk_path
        ),

    "semantic_validation":
        (
            "PASS"
            if (
                geometry_status == "PASS"
                and
                len(conflicts) == 0
            )
            else
            "PENDING_REVIEW"
        ),

    "database_validation":
        "PENDING",

    "database_writes":
        0,

    "source_csv_modified":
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
    "\n========== FINAL GEOMETRY V3 SUMMARY =========="
)

print(
    "NUMERIC_RECONCILIATION: PASS 1196/1196"
)

print(
    "OFFICIAL_COURSE_COLUMNS:",
    len(
        official_codes
    )
)

print(
    "HEADER_ERRORS:",
    len(
        header_errors
    )
)

print(
    "RECORDS_CHECKED:",
    len(
        geometry_rows
    )
)

print(
    "GEOMETRY_ISSUES:",
    len(
        geometry_issues
    )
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
        conflicts
    )
)

print(
    "GEOMETRY_RECONCILIATION:",
    geometry_status
)

print(
    "SEMANTIC_VALIDATION:",
    (
        "PASS"
        if (
            geometry_status == "PASS"
            and
            len(conflicts) == 0
        )
        else
        "PENDING_REVIEW"
    )
)

print(
    "GEOMETRY_EVIDENCE:",
    geometry_path
)

print(
    "CROSSWALK_EVIDENCE:",
    crosswalk_path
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
