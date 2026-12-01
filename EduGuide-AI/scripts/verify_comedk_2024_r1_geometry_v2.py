import csv
import hashlib
import json
import re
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
    (1, 14, ["AD","AE","AG","AI","AL","AR","AS","AU"]),
    (15,28, ["AVE","BD","BM","BP","BT","CA","CB","CBD"]),
    (29,42, ["CC","CCA","CCS","CD","CE","CG","CH","CI"]),
    (43,56, ["CK","CM","CNW","CO","COS","CS","CSD","CST"]),
    (57,70, ["CU","CV","CY","DS","ECE","EC","EE","EIE"]),
    (71,84, ["EI","ES","ET","IC","IM","INT"]),
    (85,98, ["IP","IS","IST","MAE","MD","ME","MR","MT"]),
    (99,112,["PTE","RA","RI","TX","UE","VL","VLS"]),
]


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def key(row):
    return (
        row["college_code"].strip(),
        row["category"].strip(),
        int(row["closing_rank"])
    )


def header_code(word):
    text = word["text"].strip()

    match = re.match(
        r"^([A-Z]{2,4})[-–]",
        text
    )

    if not match:
        return None

    return match.group(1)


def center_x(word):
    return (
        float(word["x0"]) +
        float(word["x1"])
    ) / 2.0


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

    reader = csv.DictReader(f)
    csv_rows = list(reader)


with numeric_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    reader = csv.DictReader(f)
    numeric_rows = list(reader)


if len(csv_rows) != 1196:
    raise RuntimeError(
        "Expected 1196 CSV rows."
    )

if len(numeric_rows) != 1196:
    raise RuntimeError(
        "Expected 1196 numeric records."
    )


csv_by_key = {
    key(row): row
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
        "CSV and numeric evidence keys differ."
    )


print(
    "\n========== COMEDK 2024 ROUND 1 GEOMETRY V2 =========="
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
    "NUMERIC_RECORDS:",
    len(numeric_rows)
)

print(
    "NUMERIC_EVIDENCE:",
    numeric_path
)


page_headers = {}


with pdfplumber.open(pdf_path) as doc:

    if len(doc.pages) != 112:
        raise RuntimeError(
            "Expected 112 PDF pages."
        )

    for page_no, page in enumerate(
        doc.pages,
        1
    ):

        words = page.extract_words()

        observed = []

        for word in words:

            code = header_code(
                word
            )

            if code is None:
                continue

            observed.append({
                "code": code,
                "x": center_x(
                    word
                ),
                "x0": float(
                    word["x0"]
                ),
                "x1": float(
                    word["x1"]
                ),
            })


        # pdfplumber extraction order is not guaranteed
        # to match the visual left-to-right table order.
        #
        # Sort official course headers by physical X
        # position before deduplicating. This matches the
        # layout-discovery verifier and the actual PDF columns.
        observed = sorted(
            observed,
            key=lambda item: (
                item["x0"],
                item["x1"],
            )
        )

        dedup = {}

        for item in observed:

            if item["code"] not in dedup:
                dedup[
                    item["code"]
                ] = item


        page_headers[
            page_no
        ] = dedup


print(
    "\n========== GROUP HEADER VALIDATION =========="
)


header_errors = []


for group_no, (
    start,
    end,
    expected
) in enumerate(
    GROUPS,
    1
):

    group_ok = True

    for page_no in range(
        start,
        end + 1
    ):

        observed = list(
            page_headers[
                page_no
            ].keys()
        )

        if observed != expected:

            group_ok = False

            header_errors.append({
                "page": page_no,
                "expected": expected,
                "observed": observed,
            })


    print(
        "GROUP={} PAGES={}-{} HEADERS={} ORDER_MATCH={}".format(
            group_no,
            start,
            end,
            "|".join(
                expected
            ),
            group_ok
        )
    )


official_codes = []

for _, _, group_codes in GROUPS:

    for code in group_codes:

        if code not in official_codes:
            official_codes.append(
                code
            )


print(
    "OFFICIAL_COURSE_COLUMNS:",
    len(official_codes)
)


if header_errors:

    print(
        "HEADER_ERRORS:",
        len(header_errors)
    )

    for item in header_errors[:20]:

        print(
            json.dumps(
                item,
                ensure_ascii=False
            )
        )

    raise RuntimeError(
        "Header layout validation failed."
    )


geometry_rows = []
geometry_issues = []

crosswalk = defaultdict(
    lambda: {
        "codes": set(),
        "names": set(),
        "records": 0,
    }
)


for record_key in sorted(
    csv_by_key
):

    csv_row = csv_by_key[
        record_key
    ]

    num_row = numeric_by_key[
        record_key
    ]

    page_no = int(
        num_row["page"]
    )

    rank_center = (
        float(
            num_row["rank_x0"]
        )
        +
        float(
            num_row["rank_x1"]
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
            header["x"]
        )

        candidates.append(
            (
                delta,
                code,
                header["x"]
            )
        )


    candidates.sort(
        key=lambda x: x[0]
    )


    if not candidates:

        geometry_issues.append({
            "key": record_key,
            "page": page_no,
            "reason": "NO_HEADER"
        })

        continue


    best_delta, best_code, best_x = (
        candidates[0]
    )

    second_delta = (
        candidates[1][0]
        if len(candidates) > 1
        else 9999.0
    )

    margin = (
        second_delta -
        best_delta
    )


    ambiguous = (
        margin < 3.0
    )


    geometry_rows.append({
        "page":
            page_no,

        "college_code":
            csv_row["college_code"],

        "category":
            csv_row["category"],

        "closing_rank":
            int(
                csv_row["closing_rank"]
            ),

        "rank_center_x":
            round(
                rank_center,
                3
            ),

        "official_course_code":
            best_code,

        "official_header_x":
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
    })


    if ambiguous:

        geometry_issues.append({
            "key":
                record_key,

            "page":
                page_no,

            "reason":
                "LOW_COLUMN_MARGIN",

            "official_code":
                best_code,

            "margin":
                margin,
        })


    item = crosswalk[
        best_code
    ]

    item["codes"].add(
        csv_row[
            "branch_code"
        ].strip()
    )

    item["names"].add(
        csv_row[
            "branch"
        ].strip()
    )

    item["records"] += 1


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
    row["nearest_margin"]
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
            item["records"],

        "status":
            status,
    }


    crosswalk_rows.append(
        row
    )


    print(
        "{} -> {} | {} | RECORDS={} | {}".format(
            official_code,
            "|".join(codes),
            "|".join(names),
            item["records"],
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


if geometry_issues:

    print(
        "\n========== GEOMETRY ISSUE EXAMPLES =========="
    )

    for item in geometry_issues[:20]:

        print(
            json.dumps(
                item,
                ensure_ascii=False,
                default=str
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
        "comedk-2024-r1-column-evidence-v2-"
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
        "official_header_x",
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
        "comedk-2024-r1-course-crosswalk-v2-"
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
)


status = (
    "PASS"
    if geometry_pass
    else "NEEDS_REVIEW"
)


report = {
    "dataset":
        "COMEDK 2024 Round 1",

    "csv_sha256":
        csv_sha,

    "official_pdf_sha256":
        pdf_sha,

    "numeric_evidence":
        str(
            numeric_path
        ),

    "records_checked":
        len(
            geometry_rows
        ),

    "official_course_columns":
        len(
            official_codes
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
        status,

    "geometry_evidence":
        str(
            geometry_path
        ),

    "crosswalk_evidence":
        str(
            crosswalk_path
        ),

    "semantic_validation":
        "PENDING",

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


report_path = (
    verify_dir /
    (
        "comedk-2024-r1-column-summary-v2-"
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
    "\n========== FINAL GEOMETRY SUMMARY =========="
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
    status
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
    "SEMANTIC_VALIDATION: PENDING"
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
