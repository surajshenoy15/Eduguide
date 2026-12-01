import csv
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, text


root = Path(sys.argv[1])

csv_path = (
    root /
    "data/historical/COMEDK_2023_Round1.csv"
)

verify_dir = (
    root /
    "data/verification"
)

semantic_path = (
    verify_dir /
    "comedk-2023-r1-semantic-resolution-20261124-160748-874299.json"
)

expected_sha = (
    "64c03fd6dd861e2581e9f6dda5f2957e"
    "a4f64a6d73aa3468992442e7fbf2250f"
)

expected_filename = "COMEDK_2023_Round1.csv"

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


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def clean_string(value):
    if value is None:
        return ""
    return str(value).strip()


def normalize(row):
    return {
        "exam": clean_string(
            row.get("exam")
        ),

        "year": int(
            row.get("year")
        ),

        "round": clean_string(
            row.get("round")
        ),

        "college_code": clean_string(
            row.get("college_code")
        ),

        "college": clean_string(
            row.get("college")
        ),

        "branch_code": clean_string(
            row.get("branch_code")
        ),

        "branch": clean_string(
            row.get("branch")
        ),

        "category": clean_string(
            row.get("category")
        ),

        "closing_rank": int(
            row.get("closing_rank")
        ),
    }


def numeric_key(row):
    return (
        row["college_code"],
        row["category"],
        row["closing_rank"],
    )


if not csv_path.is_file():
    raise RuntimeError(
        "Round 1 CSV is missing."
    )

if not semantic_path.is_file():
    raise RuntimeError(
        "Semantic-resolution report is missing."
    )


before_sha = sha256(csv_path)

if before_sha != expected_sha:
    raise RuntimeError(
        "Historical CSV checksum mismatch."
    )


semantic = json.loads(
    semantic_path.read_text(
        encoding="utf-8"
    )
)

if (
    semantic.get("semantic_validation")
    !=
    "PASS_WITH_DOCUMENTED_ALIAS_AND_E164_RENAME"
):
    raise RuntimeError(
        "Round 1 semantic validation has not passed."
    )


with csv_path.open(
    "r",
    encoding="utf-8-sig",
    newline=""
) as f:

    reader = csv.DictReader(f)

    actual_headers = reader.fieldnames or []

    if actual_headers != expected_fields:
        raise RuntimeError(
            "Unexpected CSV field structure: "
            + repr(actual_headers)
        )

    csv_raw = list(reader)


csv_rows = [
    normalize(row)
    for row in csv_raw
]


print(
    "\n========== CSV PRECHECK =========="
)

print(
    "CSV_SHA256:",
    before_sha
)

print(
    "CSV_ROWS:",
    len(csv_rows)
)

csv_categories = Counter(
    row["category"]
    for row in csv_rows
)

print(
    "CSV_GM:",
    csv_categories.get("GM", 0)
)

print(
    "CSV_KKR:",
    csv_categories.get("KKR", 0)
)


if len(csv_rows) != 1129:
    raise RuntimeError(
        "Expected exactly 1129 CSV rows."
    )

if csv_categories.get("GM", 0) != 819:
    raise RuntimeError(
        "Expected exactly 819 GM rows."
    )

if csv_categories.get("KKR", 0) != 310:
    raise RuntimeError(
        "Expected exactly 310 KKR rows."
    )


csv_keys = [
    numeric_key(row)
    for row in csv_rows
]

csv_key_counts = Counter(csv_keys)

csv_duplicate_keys = [
    key
    for key, count
    in csv_key_counts.items()
    if count > 1
]

print(
    "CSV_DUPLICATE_NUMERIC_KEYS:",
    len(csv_duplicate_keys)
)


url = os.getenv("DATABASE_URL")

if not url:
    raise RuntimeError(
        "DATABASE_URL is not available."
    )


engine = create_engine(url)


with engine.connect() as conn:

    tx = conn.begin()

    try:

        conn.execute(
            text(
                "SET TRANSACTION READ ONLY"
            )
        )

        print(
            "\n========== STAGED IMPORT =========="
        )

        imports = conn.execute(
            text("""
                SELECT
                    id,
                    filename,
                    status,
                    rows,
                    errors,
                    created_at,
                    published_at
                FROM data_imports
                WHERE filename = :filename
            """),
            {
                "filename": expected_filename
            }
        ).mappings().all()


        print(
            "IMPORT_MATCHES:",
            len(imports)
        )

        if len(imports) != 1:
            raise RuntimeError(
                "Expected exactly one staged import."
            )


        imp = imports[0]

        print(
            "IMPORT_ID:",
            imp["id"]
        )

        print(
            "IMPORT_STATUS:",
            imp["status"]
        )

        print(
            "IMPORT_PUBLISHED_AT:",
            imp["published_at"]
        )


        staged_raw = imp["rows"]
        errors = imp["errors"]


        if not isinstance(staged_raw, list):
            raise RuntimeError(
                "data_imports.rows is not a JSON list."
            )

        if not isinstance(errors, list):
            raise RuntimeError(
                "data_imports.errors is not a JSON list."
            )


        print(
            "STAGED_ROWS:",
            len(staged_raw)
        )

        print(
            "IMPORT_ERROR_COUNT:",
            len(errors)
        )


        staged_rows = [
            normalize(row)
            for row in staged_raw
        ]


        staged_categories = Counter(
            row["category"]
            for row in staged_rows
        )

        print(
            "STAGED_GM:",
            staged_categories.get(
                "GM",
                0
            )
        )

        print(
            "STAGED_KKR:",
            staged_categories.get(
                "KKR",
                0
            )
        )


        staged_keys = [
            numeric_key(row)
            for row in staged_rows
        ]

        staged_key_counts = Counter(
            staged_keys
        )

        staged_duplicate_keys = [
            key
            for key, count
            in staged_key_counts.items()
            if count > 1
        ]


        print(
            "STAGED_DUPLICATE_NUMERIC_KEYS:",
            len(staged_duplicate_keys)
        )


        csv_by_key = {
            numeric_key(row): row
            for row in csv_rows
        }

        staged_by_key = {
            numeric_key(row): row
            for row in staged_rows
        }


        csv_key_set = set(
            csv_by_key
        )

        staged_key_set = set(
            staged_by_key
        )


        missing_in_database = sorted(
            csv_key_set -
            staged_key_set
        )

        extra_in_database = sorted(
            staged_key_set -
            csv_key_set
        )


        print(
            "\n========== KEY RECONCILIATION =========="
        )

        print(
            "CSV_UNIQUE_KEYS:",
            len(csv_key_set)
        )

        print(
            "STAGED_UNIQUE_KEYS:",
            len(staged_key_set)
        )

        print(
            "MISSING_IN_DATABASE:",
            len(missing_in_database)
        )

        print(
            "EXTRA_IN_DATABASE:",
            len(extra_in_database)
        )


        field_mismatches = Counter()

        mismatch_examples = []

        matched_records = 0


        for key in sorted(
            csv_key_set &
            staged_key_set
        ):

            csv_row = csv_by_key[key]
            db_row = staged_by_key[key]

            current_errors = []

            for field in expected_fields:

                if (
                    csv_row[field]
                    !=
                    db_row[field]
                ):

                    field_mismatches[
                        field
                    ] += 1

                    current_errors.append({
                        "field": field,
                        "csv": csv_row[field],
                        "staged": db_row[field],
                    })


            if current_errors:

                if (
                    len(mismatch_examples)
                    < 20
                ):
                    mismatch_examples.append({
                        "key": key,
                        "differences":
                            current_errors
                    })

            else:
                matched_records += 1


        print(
            "\n========== FIELD-BY-FIELD CHECK =========="
        )

        print(
            "FIELDS_CHECKED_PER_RECORD:",
            len(expected_fields)
        )

        print(
            "TOTAL_FIELD_COMPARISONS:",
            len(csv_rows)
            *
            len(expected_fields)
        )

        print(
            "FULLY_MATCHED_RECORDS:",
            matched_records
        )


        total_field_mismatches = sum(
            field_mismatches.values()
        )

        print(
            "TOTAL_FIELD_MISMATCHES:",
            total_field_mismatches
        )


        for field in expected_fields:

            print(
                "FIELD_{}_MISMATCHES:".format(
                    field.upper()
                ),
                field_mismatches.get(
                    field,
                    0
                )
            )


        if missing_in_database:

            print(
                "\nMISSING_EXAMPLES:"
            )

            for item in (
                missing_in_database[:10]
            ):
                print(
                    " ",
                    item
                )


        if extra_in_database:

            print(
                "\nEXTRA_EXAMPLES:"
            )

            for item in (
                extra_in_database[:10]
            ):
                print(
                    " ",
                    item
                )


        if mismatch_examples:

            print(
                "\nFIELD_MISMATCH_EXAMPLES:"
            )

            for item in mismatch_examples:
                print(
                    json.dumps(
                        item,
                        ensure_ascii=False,
                        default=str
                    )
                )


        print(
            "\n========== ORDER CHECK =========="
        )

        order_matches = 0

        for csv_row, db_row in zip(
            csv_rows,
            staged_rows
        ):
            if csv_row == db_row:
                order_matches += 1

        exact_order_match = (
            len(csv_rows)
            ==
            len(staged_rows)
            and
            order_matches
            ==
            len(csv_rows)
        )

        print(
            "SAME_POSITION_FULL_MATCHES:",
            order_matches
        )

        print(
            "EXACT_ROW_ORDER_MATCH:",
            exact_order_match
        )


        print(
            "\n========== SOURCE PROVENANCE =========="
        )

        sources = conn.execute(
            text("""
                SELECT
                    id,
                    import_id,
                    upload_sha256,
                    exam,
                    year,
                    round,
                    quota,
                    official_url,
                    document_sha256,
                    publication_date,
                    review_notes,
                    reviewed_by,
                    reviewed_at,
                    published_at,
                    status,
                    is_current,
                    created_at
                FROM admission_sources
                WHERE import_id = :import_id
            """),
            {
                "import_id": imp["id"]
            }
        ).mappings().all()


        print(
            "SOURCE_MATCHES:",
            len(sources)
        )

        if len(sources) != 1:
            raise RuntimeError(
                "Expected exactly one admission source."
            )


        source = sources[0]


        print(
            "SOURCE_ID:",
            source["id"]
        )

        print(
            "SOURCE_UPLOAD_SHA256:",
            source["upload_sha256"]
        )

        print(
            "SOURCE_EXAM:",
            source["exam"]
        )

        print(
            "SOURCE_YEAR:",
            source["year"]
        )

        print(
            "SOURCE_ROUND:",
            source["round"]
        )

        print(
            "SOURCE_QUOTA:",
            source["quota"]
        )

        print(
            "SOURCE_STATUS:",
            source["status"]
        )

        print(
            "SOURCE_IS_CURRENT:",
            source["is_current"]
        )

        print(
            "SOURCE_PUBLISHED_AT:",
            source["published_at"]
        )


        provenance_missing = []

        for field in (
            "official_url",
            "document_sha256",
            "publication_date",
            "reviewed_by",
            "reviewed_at",
        ):
            if source[field] is None:
                provenance_missing.append(
                    field
                )


        if provenance_missing:

            provenance_status = (
                "INCOMPLETE_METADATA"
            )

        else:

            provenance_status = "COMPLETE"


        print(
            "PROVENANCE_METADATA_STATUS:",
            provenance_status
        )

        print(
            "PROVENANCE_MISSING_FIELDS:",
            ",".join(
                provenance_missing
            )
            if provenance_missing
            else "NONE"
        )


        print(
            "\n========== LIVE PUBLICATION CHECK =========="
        )

        admission_count = conn.execute(
            text("""
                SELECT COUNT(*)
                FROM admission_cutoffs
            """)
        ).scalar()


        cutoff_count = conn.execute(
            text("""
                SELECT COUNT(*)
                FROM cutoffs
            """)
        ).scalar()


        print(
            "ADMISSION_CUTOFFS_ROWS:",
            admission_count
        )

        print(
            "CUTOFFS_ROWS:",
            cutoff_count
        )


        db_equivalence_pass = all([
            len(csv_rows) == 1129,

            len(staged_rows) == 1129,

            matched_records == 1129,

            len(
                csv_duplicate_keys
            ) == 0,

            len(
                staged_duplicate_keys
            ) == 0,

            len(
                missing_in_database
            ) == 0,

            len(
                extra_in_database
            ) == 0,

            total_field_mismatches == 0,

            csv_categories.get(
                "GM",
                0
            ) == 819,

            csv_categories.get(
                "KKR",
                0
            ) == 310,

            staged_categories.get(
                "GM",
                0
            ) == 819,

            staged_categories.get(
                "KKR",
                0
            ) == 310,

            imp["status"]
            == "staged",

            imp["published_at"]
            is None,

            len(errors) == 0,

            source["upload_sha256"]
            == expected_sha,

            source["exam"]
            == "COMEDK",

            source["year"]
            == 2023,

            source["round"]
            == "ROUND 1",

            source["status"]
            == "staged",

            source["published_at"]
            is None,

            admission_count == 0,

            cutoff_count == 0,
        ])


        database_equivalence = (
            "PASS"
            if db_equivalence_pass
            else "FAIL"
        )


        report = {

            "dataset":
                expected_filename,

            "csv_sha256":
                expected_sha,

            "csv_rows":
                len(csv_rows),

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

            "staged_rows":
                len(staged_rows),

            "staged_gm":
                staged_categories.get(
                    "GM",
                    0
                ),

            "staged_kkr":
                staged_categories.get(
                    "KKR",
                    0
                ),

            "fields_checked":
                expected_fields,

            "field_comparisons":
                len(csv_rows)
                *
                len(expected_fields),

            "matched_records":
                matched_records,

            "field_mismatches":
                dict(
                    field_mismatches
                ),

            "total_field_mismatches":
                total_field_mismatches,

            "missing_in_database":
                len(
                    missing_in_database
                ),

            "extra_in_database":
                len(
                    extra_in_database
                ),

            "csv_duplicate_keys":
                len(
                    csv_duplicate_keys
                ),

            "database_duplicate_keys":
                len(
                    staged_duplicate_keys
                ),

            "exact_row_order_match":
                exact_order_match,

            "import_id":
                imp["id"],

            "import_status":
                imp["status"],

            "import_error_count":
                len(errors),

            "source_id":
                source["id"],

            "source_status":
                source["status"],

            "source_upload_sha256":
                source[
                    "upload_sha256"
                ],

            "source_is_current":
                source[
                    "is_current"
                ],

            "published_cutoffs":
                admission_count
                +
                cutoff_count,

            "admission_cutoffs_rows":
                admission_count,

            "legacy_cutoffs_rows":
                cutoff_count,

            "provenance_metadata_status":
                provenance_status,

            "provenance_missing_fields":
                provenance_missing,

            "semantic_validation":
                semantic.get(
                    "semantic_validation"
                ),

            "database_equivalence":
                database_equivalence,

            "database_transaction":
                "READ_ONLY",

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


        stamp = datetime.now(
            timezone.utc
        ).strftime(
            "%Y%m%d-%H%M%S-%f"
        )

        report_path = (
            verify_dir /
            (
                "comedk-2023-r1-db-check-"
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


        after_sha = sha256(
            csv_path
        )


        if after_sha != before_sha:

            raise RuntimeError(
                "Historical CSV changed during verification."
            )


        tx.rollback()


        print(
            "\n========== FINAL DATABASE SUMMARY =========="
        )

        print(
            "CSV_RECORDS:",
            len(csv_rows)
        )

        print(
            "STAGED_RECORDS:",
            len(staged_rows)
        )

        print(
            "MATCHED_RECORDS:",
            matched_records
        )

        print(
            "GM_MATCHED:",
            staged_categories.get(
                "GM",
                0
            )
        )

        print(
            "KKR_MATCHED:",
            staged_categories.get(
                "KKR",
                0
            )
        )

        print(
            "MISSING_IN_DATABASE:",
            len(
                missing_in_database
            )
        )

        print(
            "EXTRA_IN_DATABASE:",
            len(
                extra_in_database
            )
        )

        print(
            "TOTAL_FIELD_MISMATCHES:",
            total_field_mismatches
        )

        print(
            "IMPORT_ERRORS:",
            len(errors)
        )

        print(
            "IMPORT_STATUS:",
            imp["status"]
        )

        print(
            "SOURCE_STATUS:",
            source["status"]
        )

        print(
            "UPLOAD_SHA256_MATCH:",
            source[
                "upload_sha256"
            ]
            ==
            expected_sha
        )

        print(
            "PROVENANCE_METADATA_STATUS:",
            provenance_status
        )

        print(
            "PUBLISHED_CUTOFFS:",
            admission_count
            +
            cutoff_count
        )

        print(
            "DATABASE_EQUIVALENCE:",
            database_equivalence
        )

        print(
            "REPORT:",
            report_path
        )

        print(
            "TRANSACTION_RESULT: ROLLED_BACK"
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


        if not db_equivalence_pass:

            raise RuntimeError(
                "Round 1 database equivalence verification failed."
            )


    except Exception:

        if tx.is_active:
            tx.rollback()

        raise
