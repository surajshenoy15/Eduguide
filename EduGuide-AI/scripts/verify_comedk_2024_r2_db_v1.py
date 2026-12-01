import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2024_Round2.csv"
)

verify_dir = (
    root /
    "data/verification"
)

expected_csv_sha = (
    "a716d5b6784c7c7cc0e5dca057ac2dd9"
    "11f2351787437a988b144672746f58e7"
)

expected_pdf_sha = (
    "dd806d4b39608981f45e895259cda4b8"
    "56fe8c9ba9a0b475ca97fca43f871b30"
)


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if sha256(csv_path) != expected_csv_sha:
    raise RuntimeError(
        "CSV checksum mismatch."
    )


numeric_reports = sorted(
    verify_dir.glob(
        "comedk-2024-r2-numeric-audit-v3-*.json"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)

geometry_reports = sorted(
    verify_dir.glob(
        "comedk-2024-r2-column-summary-v1-*.json"
    ),
    key=lambda p: p.stat().st_mtime,
    reverse=True
)


if not numeric_reports:
    raise RuntimeError(
        "Numeric V3 report missing."
    )

if not geometry_reports:
    raise RuntimeError(
        "Geometry V1 report missing."
    )


numeric_report_path = numeric_reports[0]
geometry_report_path = geometry_reports[0]


numeric_report = json.loads(
    numeric_report_path.read_text(
        encoding="utf-8"
    )
)

geometry_report = json.loads(
    geometry_report_path.read_text(
        encoding="utf-8"
    )
)


if (
    numeric_report.get(
        "numeric_reconciliation"
    ) != "PASS"
):
    raise RuntimeError(
        "Numeric reconciliation is not PASS."
    )


if (
    geometry_report.get(
        "geometry_reconciliation"
    ) != "PASS"
):
    raise RuntimeError(
        "Geometry reconciliation is not PASS."
    )


if (
    geometry_report.get(
        "semantic_validation"
    ) != "PASS"
):
    raise RuntimeError(
        "Semantic validation is not PASS."
    )


with csv_path.open(
    encoding="utf-8-sig",
    newline=""
) as f:

    csv_rows = list(
        csv.DictReader(f)
    )


if len(csv_rows) != 543:
    raise RuntimeError(
        "Expected 543 CSV records."
    )


def run_readonly_sql(body):

    sql = (
        "BEGIN;\n"
        "SET TRANSACTION READ ONLY;\n"
        + body +
        "\nROLLBACK;\n"
    )

    cmd = [
        "docker",
        "compose",
        "exec",
        "-T",
        "postgres",
        "sh",
        "-lc",
        'psql -X -qAt '
        '-v ON_ERROR_STOP=1 '
        '-U "$POSTGRES_USER" '
        '-d "$POSTGRES_DB"'
    ]

    result = subprocess.run(
        cmd,
        cwd=str(root),
        input=sql,
        text=True,
        capture_output=True
    )

    if result.returncode != 0:
        raise RuntimeError(
            "Read-only PostgreSQL query failed:\n"
            + result.stderr
        )

    return [
        line
        for line in result.stdout.splitlines()
        if line.strip()
    ]


print(
    "\n========== DATABASE CONNECTION =========="
)

health = subprocess.run(
    [
        "docker",
        "compose",
        "exec",
        "-T",
        "postgres",
        "sh",
        "-lc",
        'pg_isready '
        '-U "$POSTGRES_USER" '
        '-d "$POSTGRES_DB"'
    ],
    cwd=str(root),
    text=True,
    capture_output=True
)

if health.returncode != 0:
    raise RuntimeError(
        "PostgreSQL container is not ready."
    )

print(
    "POSTGRESQL: READY"
)

print(
    "TRANSACTION_MODE: READ_ONLY"
)


# --------------------------------------------------
# Locate candidate staged data_imports records.
#
# We intentionally avoid assuming UUID column names.
# Filtering occurs against JSON representation.
# --------------------------------------------------

candidate_lines = run_readonly_sql(
    """
SELECT to_jsonb(di)::text
FROM data_imports di
WHERE to_jsonb(di)::text ILIKE '%COMEDK%'
  AND to_jsonb(di)::text ILIKE '%2024%'
  AND (
        to_jsonb(di)::text ILIKE '%Round 2%'
        OR
        to_jsonb(di)::text ILIKE '%ROUND 2%'
      );
"""
)


candidates = []

for line in candidate_lines:

    line = line.strip()

    if not line.startswith("{"):
        continue

    try:
        candidates.append(
            json.loads(line)
        )
    except json.JSONDecodeError:
        pass


print(
    "\n========== STAGED IMPORT DISCOVERY =========="
)

print(
    "CANDIDATE_IMPORTS:",
    len(candidates)
)


def extract_rows(obj):

    rows = obj.get(
        "rows"
    )

    if isinstance(rows, str):

        try:
            rows = json.loads(rows)
        except Exception:
            return None

    if isinstance(rows, list):
        return rows

    return None


def norm_space(value):

    return " ".join(
        str(value or "")
        .strip()
        .split()
    )


def canonical(row):

    required = [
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

    missing = [
        key
        for key in required
        if key not in row
    ]

    if missing:
        raise KeyError(
            "Missing canonical fields: "
            + repr(missing)
        )

    return (
        norm_space(
            row["exam"]
        ).upper(),

        str(
            row["year"]
        ).strip(),

        norm_space(
            row["round"]
        ).upper(),

        norm_space(
            row["college_code"]
        ).upper(),

        norm_space(
            row["college"]
        ),

        norm_space(
            row["branch_code"]
        ),

        norm_space(
            row["branch"]
        ),

        norm_space(
            row["category"]
        ).upper(),

        int(
            str(
                row["closing_rank"]
            ).strip()
        ),
    )


csv_canonical = [
    canonical(row)
    for row in csv_rows
]

csv_counter = Counter(
    csv_canonical
)


matching = []


for candidate in candidates:

    rows = extract_rows(
        candidate
    )

    if rows is None:
        continue

    if len(rows) != 543:
        continue

    try:
        staged_canonical = [
            canonical(row)
            for row in rows
        ]
    except Exception:
        continue

    if Counter(
        staged_canonical
    ) == csv_counter:

        matching.append(
            (
                candidate,
                rows,
                staged_canonical
            )
        )


print(
    "EXACT_CANONICAL_IMPORTS:",
    len(matching)
)


if len(matching) != 1:

    print(
        "\nIMPORT DEBUG:"
    )

    for index, candidate in enumerate(
        candidates,
        1
    ):

        rows = extract_rows(
            candidate
        )

        print(
            "CANDIDATE",
            index,
            "ROW_COUNT=",
            len(rows)
            if isinstance(rows, list)
            else "UNKNOWN",
            "TOP_LEVEL_KEYS=",
            sorted(
                candidate.keys()
            )
        )

    raise RuntimeError(
        "Expected exactly one canonical staged import match."
    )


candidate, staged_rows, staged_canonical = (
    matching[0]
)


# --------------------------------------------------
# Determine IDs without assuming one rigid schema.
# --------------------------------------------------

def first_value(obj, keys):

    for key in keys:

        value = obj.get(
            key
        )

        if value not in (
            None,
            ""
        ):
            return str(
                value
            )

    return None


import_id = first_value(
    candidate,
    [
        "id",
        "import_id",
        "data_import_id",
    ]
)

source_id = first_value(
    candidate,
    [
        "source_id",
        "data_source_id",
        "admission_source_id",
    ]
)


print(
    "IMPORT_ID:",
    import_id
)

print(
    "SOURCE_ID:",
    source_id
)


# --------------------------------------------------
# Canonical equivalence.
# --------------------------------------------------

csv_counter = Counter(
    csv_canonical
)

db_counter = Counter(
    staged_canonical
)

missing = list(
    (
        csv_counter -
        db_counter
    ).elements()
)

extra = list(
    (
        db_counter -
        csv_counter
    ).elements()
)

exact_order = (
    csv_canonical
    ==
    staged_canonical
)


# --------------------------------------------------
# Raw field comparison.
#
# Canonical equivalence remains authoritative.
# This tells us about harmless representation changes
# such as "Round 2" -> "ROUND 2".
# --------------------------------------------------

fields = [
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

raw_field_mismatches = Counter()

if exact_order:

    paired_rows = zip(
        csv_rows,
        staged_rows
    )

else:

    # Reindex by canonical tuple for raw diagnostic.
    db_map = {}

    for row in staged_rows:

        db_map.setdefault(
            canonical(row),
            []
        ).append(
            row
        )

    pairs = []

    for csv_row in csv_rows:

        key = canonical(
            csv_row
        )

        bucket = db_map.get(
            key,
            []
        )

        if bucket:
            pairs.append(
                (
                    csv_row,
                    bucket.pop(0)
                )
            )

    paired_rows = pairs


for csv_row, db_row in paired_rows:

    for field in fields:

        left = str(
            csv_row.get(
                field,
                ""
            )
        ).strip()

        right = str(
            db_row.get(
                field,
                ""
            )
        ).strip()

        if left != right:

            raw_field_mismatches[
                field
            ] += 1


# --------------------------------------------------
# Import error count.
# --------------------------------------------------

def count_errors(obj):

    for key in [
        "error_count",
        "errors_count",
        "failed_count",
        "failed_rows",
    ]:

        value = obj.get(
            key
        )

        if isinstance(
            value,
            int
        ):
            return value

        if isinstance(
            value,
            str
        ) and value.isdigit():
            return int(
                value
            )

    errors = obj.get(
        "errors"
    )

    if isinstance(
        errors,
        list
    ):
        return len(
            errors
        )

    if errors in (
        None,
        "",
        {},
        []
    ):
        return 0

    return None


import_errors = count_errors(
    candidate
)


# --------------------------------------------------
# Exact publication checks.
#
# Only exact import/source IDs are used.
# We do NOT confuse unrelated legacy demo rows.
# --------------------------------------------------

admission_target = None
legacy_target = None


def sql_literal(value):

    return (
        str(value)
        .replace(
            "'",
            "''"
        )
    )


if source_id:

    sid = sql_literal(
        source_id
    )

    result = run_readonly_sql(
        """
SELECT COUNT(*)
FROM admission_cutoffs ac
WHERE to_jsonb(ac)::text ILIKE
      '%"""
        + sid +
        """%';
"""
    )

    if result:
        admission_target = int(
            result[-1]
        )


if import_id:

    iid = sql_literal(
        import_id
    )

    result = run_readonly_sql(
        """
SELECT COUNT(*)
FROM cutoffs c
WHERE to_jsonb(c)::text ILIKE
      '%"""
        + iid +
        """%';
"""
    )

    if result:
        legacy_target = int(
            result[-1]
        )


# Total normalized cutoff count is useful as a guard.

result = run_readonly_sql(
    """
SELECT COUNT(*)
FROM admission_cutoffs;
"""
)

admission_total = (
    int(
        result[-1]
    )
    if result
    else None
)


print(
    "\n========== CSV -> STAGED DATABASE =========="
)

print(
    "CSV_RECORDS:",
    len(
        csv_rows
    )
)

print(
    "STAGED_RECORDS:",
    len(
        staged_rows
    )
)

print(
    "FIELDS_CHECKED:",
    len(
        fields
    )
)

print(
    "FIELD_COMPARISONS:",
    len(
        csv_rows
    )
    *
    len(
        fields
    )
)

print(
    "CSV_MISSING_FROM_STAGED_DB:",
    len(
        missing
    )
)

print(
    "STAGED_DB_EXTRA:",
    len(
        extra
    )
)

print(
    "EXACT_CANONICAL_ROW_ORDER:",
    exact_order
)

print(
    "RAW_FIELD_MISMATCHES:",
    sum(
        raw_field_mismatches.values()
    )
)

for field in fields:

    count = raw_field_mismatches.get(
        field,
        0
    )

    if count:

        print(
            "RAW_MISMATCH_{}:".format(
                field.upper()
            ),
            count
        )


print(
    "IMPORT_ERRORS:",
    import_errors
)

print(
    "ADMISSION_CUTOFFS_TOTAL:",
    admission_total
)

print(
    "ADMISSION_CUTOFFS_FOR_SOURCE:",
    admission_target
)

print(
    "LEGACY_CUTOFFS_FOR_IMPORT:",
    legacy_target
)


equivalence_pass = (
    len(
        csv_rows
    ) == 543
    and
    len(
        staged_rows
    ) == 543
    and
    len(
        missing
    ) == 0
    and
    len(
        extra
    ) == 0
)


database_status = (
    "PASS"
    if equivalence_pass
    else
    "NEEDS_REVIEW"
)


print(
    "DATABASE_EQUIVALENCE:",
    database_status
)


# --------------------------------------------------
# Consolidated final-review report.
# --------------------------------------------------

stamp = datetime.now(
    timezone.utc
).strftime(
    "%Y%m%d-%H%M%S-%f"
)


report_path = (
    verify_dir /
    (
        "comedk-2024-r2-final-review-summary-"
        + stamp
        + ".json"
    )
)


report = {
    "dataset":
        "COMEDK 2024 Round 2 Phase 2",

    "csv_sha256":
        expected_csv_sha,

    "official_pdf_sha256":
        expected_pdf_sha,

    "csv_records":
        543,

    "numeric_reconciliation":
        "PASS",

    "numeric_records":
        543,

    "geometry_reconciliation":
        "PASS",

    "semantic_validation":
        "PASS",

    "official_course_columns":
        63,

    "header_errors":
        0,

    "geometry_issues":
        0,

    "crosswalk_conflicts":
        0,

    "staged_records":
        len(
            staged_rows
        ),

    "fields_checked":
        len(
            fields
        ),

    "field_comparisons":
        len(
            csv_rows
        )
        *
        len(
            fields
        ),

    "csv_missing_from_staged_db":
        len(
            missing
        ),

    "staged_db_extra":
        len(
            extra
        ),

    "exact_canonical_row_order":
        exact_order,

    "raw_field_mismatches":
        dict(
            raw_field_mismatches
        ),

    "import_id":
        import_id,

    "source_id":
        source_id,

    "import_errors":
        import_errors,

    "admission_cutoffs_total":
        admission_total,

    "admission_cutoffs_for_source":
        admission_target,

    "legacy_cutoffs_for_import":
        legacy_target,

    "database_equivalence":
        database_status,

    "numeric_report":
        str(
            numeric_report_path
        ),

    "geometry_report":
        str(
            geometry_report_path
        ),

    "data_verification_status":
        (
            "PASS"
            if (
                database_status
                == "PASS"
            )
            else
            "NEEDS_REVIEW"
        ),

    "provenance_metadata_status":
        "INCOMPLETE_METADATA",

    "database_write_authorized":
        False,

    "publication_authorized":
        False,

    "database_writes":
        0,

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


# --------------------------------------------------
# Provenance proposal only.
# NO DATABASE WRITE.
# --------------------------------------------------

proposal_path = (
    verify_dir /
    (
        "comedk-2024-r2-provenance-proposal-"
        + stamp
        + ".json"
    )
)


proposal = {
    "dataset":
        "COMEDK 2024 Round 2 Phase 2",

    "exam":
        "COMEDK",

    "year":
        2024,

    "round":
        "Round 2",

    "phase":
        "Phase 2",

    "official_notified_date":
        "2024-08-07",

    "csv_sha256":
        expected_csv_sha,

    "official_pdf_sha256":
        expected_pdf_sha,

    "verified_records":
        543,

    "numeric_reconciliation":
        "PASS",

    "geometry_reconciliation":
        "PASS",

    "semantic_validation":
        "PASS",

    "database_equivalence":
        database_status,

    "import_id":
        import_id,

    "source_id":
        source_id,

    "proposal_only":
        True,

    "database_write_authorized":
        False,

    "publication_authorized":
        False,

    "created_at_utc":
        datetime.now(
            timezone.utc
        ).isoformat(),
}


with proposal_path.open(
    "x",
    encoding="utf-8"
) as f:

    json.dump(
        proposal,
        f,
        indent=2,
        ensure_ascii=False
    )


print(
    "\n========== FINAL REVIEW SUMMARY =========="
)

print(
    "NUMERIC_RECONCILIATION: PASS"
)

print(
    "GEOMETRY_RECONCILIATION: PASS"
)

print(
    "SEMANTIC_VALIDATION: PASS"
)

print(
    "DATABASE_EQUIVALENCE:",
    database_status
)

print(
    "DATA_VERIFICATION_STATUS:",
    (
        "PASS"
        if database_status == "PASS"
        else "NEEDS_REVIEW"
    )
)

print(
    "FINAL_REPORT:",
    report_path
)

print(
    "PROVENANCE_PROPOSAL:",
    proposal_path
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


if not equivalence_pass:
    raise RuntimeError(
        "Staged database equivalence failed."
    )