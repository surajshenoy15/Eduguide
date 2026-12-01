import csv
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


root = Path(sys.argv[1])

source_csv = (
    root /
    "data/historical/COMEDK_2024_Round3.csv"
)

verify_dir = (
    root /
    "data/verification"
)

candidate_path = (
    verify_dir /
    "COMEDK_2024_Round3_corrected_candidate_v1.csv"
)

added_path = (
    verify_dir /
    "comedk-2024-r3-added-records-v1.csv"
)

audit_path = (
    verify_dir /
    "comedk-2024-r3-candidate-build-v1.json"
)

EXPECTED_SOURCE_SHA = (
    "9a3dfa09994798953151cde7799136a3"
    "c8af80542e14e3d52621446f1ef00433"
)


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


def numeric_key(row):
    return (
        norm(row["college_code"]).upper(),
        norm(row["category"]).upper(),
        int(row["closing_rank"]),
    )


if sha256(source_csv) != EXPECTED_SOURCE_SHA:
    raise RuntimeError(
        "Original Round 3 CSV checksum changed."
    )


with source_csv.open(
    encoding="utf-8-sig",
    newline=""
) as f:
    source_rows = list(
        csv.DictReader(f)
    )


if len(source_rows) != 213:
    raise RuntimeError(
        "Expected original Round 3 CSV to contain 213 rows."
    )


fieldnames = [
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


# --------------------------------------------------
# Latest Round 3 PDF numeric evidence: 339 records
# --------------------------------------------------

numeric_files = sorted(
    verify_dir.glob(
        "comedk-2024-r3-pdf-numeric-records-v1-*.csv"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

if not numeric_files:
    raise RuntimeError(
        "Round 3 PDF numeric evidence missing."
    )

numeric_path = numeric_files[0]


with numeric_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:
    pdf_rows = list(
        csv.DictReader(f)
    )


if len(pdf_rows) != 339:
    raise RuntimeError(
        f"Expected 339 PDF records, found {len(pdf_rows)}."
    )


source_by_key = {
    numeric_key(row): row
    for row in source_rows
}


pdf_keys = Counter(
    numeric_key(row)
    for row in pdf_rows
)

source_keys = Counter(
    numeric_key(row)
    for row in source_rows
)


missing_from_pdf = list(
    (
        source_keys -
        pdf_keys
    ).elements()
)

if missing_from_pdf:
    raise RuntimeError(
        "Original 213 rows are not all represented in official PDF."
    )


extras_counter = (
    pdf_keys -
    source_keys
)


# --------------------------------------------------
# Load VERIFIED 2024 Round 2 official->internal
# branch crosswalk.
# --------------------------------------------------

crosswalk_files = sorted(
    verify_dir.glob(
        "comedk-2024-r2-course-crosswalk-v1-*.csv"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

if not crosswalk_files:
    raise RuntimeError(
        "Verified Round 2 course crosswalk missing."
    )

crosswalk_path = crosswalk_files[0]


with crosswalk_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:
    crosswalk_rows = list(
        csv.DictReader(f)
    )


branch_map = {}

for row in crosswalk_rows:

    official = norm(
        row["official_code"]
    )

    status = norm(
        row["status"]
    ).upper()

    code = norm(
        row["internal_codes"]
    )

    name = norm(
        row["internal_names"]
    )

    if status != "PASS":
        continue

    if not code or not name:
        continue

    if "|" in code or "|" in name:
        continue

    branch_map[official] = (
        code,
        name,
    )


# --------------------------------------------------
# College name mapping from verified historical data.
# Prefer Round 3 itself, then earlier 2024 datasets.
# --------------------------------------------------

college_map = {}


def ingest_colleges(path):

    if not path.exists():
        return

    with path.open(
        encoding="utf-8-sig",
        newline=""
    ) as f:

        for row in csv.DictReader(f):

            code = norm(
                row.get(
                    "college_code"
                )
            ).upper()

            name = norm(
                row.get(
                    "college"
                )
            )

            if (
                code
                and
                name
                and
                code not in college_map
            ):
                college_map[code] = name


# Highest priority: exact current Round 3 names.
ingest_colleges(
    source_csv
)

# Fallbacks only if a college code is absent in R3.
ingest_colleges(
    root /
    "data/historical/COMEDK_2024_Round2.csv"
)

ingest_colleges(
    root /
    "data/historical/COMEDK_2024_Round1.csv"
)


# --------------------------------------------------
# Construct the 126 missing official rows.
# --------------------------------------------------

remaining = extras_counter.copy()

added_rows = []
added_audit = []


for pdf_row in pdf_rows:

    key = numeric_key(
        pdf_row
    )

    if remaining[key] <= 0:
        continue

    official_code = norm(
        pdf_row[
            "official_course_code"
        ]
    )

    college_code = norm(
        pdf_row[
            "college_code"
        ]
    ).upper()

    if official_code not in branch_map:
        raise RuntimeError(
            "No verified branch mapping for official code: "
            + official_code
        )

    if college_code not in college_map:
        raise RuntimeError(
            "No verified college name mapping for: "
            + college_code
        )

    branch_code, branch_name = (
        branch_map[
            official_code
        ]
    )

    new_row = {
        "exam":
            "COMEDK",

        "year":
            "2024",

        "round":
            "Round 3",

        "college_code":
            college_code,

        "college":
            college_map[
                college_code
            ],

        "branch_code":
            branch_code,

        "branch":
            branch_name,

        "category":
            "GM",

        "closing_rank":
            str(
                int(
                    pdf_row[
                        "closing_rank"
                    ]
                )
            ),
    }

    added_rows.append(
        new_row
    )

    added_audit.append({
        **new_row,

        "official_course_code":
            official_code,

        "pdf_page":
            pdf_row[
                "page"
            ],

        "rank_x0":
            pdf_row[
                "rank_x0"
            ],

        "rank_top":
            pdf_row[
                "rank_top"
            ],

        "nearest_delta":
            pdf_row[
                "nearest_delta"
            ],

        "nearest_margin":
            pdf_row[
                "nearest_margin"
            ],
    })

    remaining[key] -= 1


if sum(remaining.values()) != 0:
    raise RuntimeError(
        "Not all missing PDF records were consumed."
    )


if len(added_rows) != 126:
    raise RuntimeError(
        f"Expected 126 added rows, found {len(added_rows)}."
    )


added_official_codes = sorted({
    row[
        "official_course_code"
    ]
    for row in added_audit
})


if len(added_official_codes) != 24:
    raise RuntimeError(
        "Expected missing rows across 24 official course codes."
    )


# --------------------------------------------------
# Preserve all 213 original records byte-semantically
# as parsed rows; append only verified missing records.
# --------------------------------------------------

candidate_rows = (
    source_rows
    +
    added_rows
)


if len(candidate_rows) != 339:
    raise RuntimeError(
        "Corrected candidate should contain 339 rows."
    )


candidate_counter = Counter(
    numeric_key(row)
    for row in candidate_rows
)


duplicate_keys = sum(
    count - 1
    for count in candidate_counter.values()
    if count > 1
)


if duplicate_keys:
    raise RuntimeError(
        "Candidate contains duplicate numeric keys."
    )


candidate_keys = Counter(
    numeric_key(row)
    for row in candidate_rows
)


missing_candidate = list(
    (
        pdf_keys -
        candidate_keys
    ).elements()
)

extra_candidate = list(
    (
        candidate_keys -
        pdf_keys
    ).elements()
)


if missing_candidate or extra_candidate:
    raise RuntimeError(
        "Candidate does not numerically equal official PDF."
    )


# --------------------------------------------------
# Write candidate + evidence.
# --------------------------------------------------

with candidate_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    writer = csv.DictWriter(
        f,
        fieldnames=fieldnames
    )

    writer.writeheader()

    writer.writerows(
        candidate_rows
    )


added_fields = (
    fieldnames
    +
    [
        "official_course_code",
        "pdf_page",
        "rank_x0",
        "rank_top",
        "nearest_delta",
        "nearest_margin",
    ]
)


with added_path.open(
    "x",
    encoding="utf-8-sig",
    newline=""
) as f:

    writer = csv.DictWriter(
        f,
        fieldnames=added_fields
    )

    writer.writeheader()

    writer.writerows(
        added_audit
    )


candidate_sha = sha256(
    candidate_path
)


audit = {
    "dataset":
        "COMEDK 2024 Round 3",

    "original_csv":
        str(
            source_csv
        ),

    "original_csv_sha256":
        EXPECTED_SOURCE_SHA,

    "original_records":
        213,

    "official_pdf_numeric_records":
        339,

    "added_records":
        126,

    "corrected_candidate_records":
        339,

    "added_official_course_codes":
        added_official_codes,

    "added_official_course_code_count":
        len(
            added_official_codes
        ),

    "verified_branch_crosswalk":
        str(
            crosswalk_path
        ),

    "numeric_evidence":
        str(
            numeric_path
        ),

    "candidate_csv":
        str(
            candidate_path
        ),

    "candidate_sha256":
        candidate_sha,

    "added_records_evidence":
        str(
            added_path
        ),

    "original_csv_modified":
        False,

    "database_writes":
        0,

    "publication":
        "NONE",

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
}


with audit_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        audit,
        f,
        indent=2,
        ensure_ascii=False
    )


print(
    "ORIGINAL_RECORDS:",
    len(
        source_rows
    )
)

print(
    "OFFICIAL_PDF_RECORDS:",
    len(
        pdf_rows
    )
)

print(
    "ADDED_RECORDS:",
    len(
        added_rows
    )
)

print(
    "ADDED_OFFICIAL_CODES:",
    "|".join(
        added_official_codes
    )
)

print(
    "ADDED_OFFICIAL_CODE_COUNT:",
    len(
        added_official_codes
    )
)

print(
    "CANDIDATE_RECORDS:",
    len(
        candidate_rows
    )
)

print(
    "CANDIDATE_DUPLICATE_KEYS:",
    duplicate_keys
)

print(
    "CANDIDATE_MISSING_FROM_PDF:",
    len(
        missing_candidate
    )
)

print(
    "CANDIDATE_EXTRA_VS_PDF:",
    len(
        extra_candidate
    )
)

print(
    "CANDIDATE_SHA256:",
    candidate_sha
)

print(
    "CANDIDATE_PATH:",
    candidate_path
)

print(
    "ADDED_EVIDENCE:",
    added_path
)

print(
    "BUILD_AUDIT:",
    audit_path
)

print(
    "ORIGINAL_CSV_MODIFIED: NO"
)

print(
    "DATABASE_WRITES: NONE"
)

print(
    "PUBLICATION: NONE"
)