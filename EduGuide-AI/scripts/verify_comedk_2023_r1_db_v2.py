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

csv_path = root / "data/historical/COMEDK_2023_Round1.csv"
verify_dir = root / "data/verification"

expected_filename = "COMEDK_2023_Round1.csv"

expected_sha = (
    "64c03fd6dd861e2581e9f6dda5f2957e"
    "a4f64a6d73aa3468992442e7fbf2250f"
)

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


def sha256(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def s(value):
    if value is None:
        return ""
    return str(value).strip()


def raw_normalize(row):
    return {
        "exam": s(row.get("exam")),
        "year": int(row.get("year")),
        "round": s(row.get("round")),
        "college_code": s(row.get("college_code")),
        "college": s(row.get("college")),
        "branch_code": s(row.get("branch_code")),
        "branch": s(row.get("branch")),
        "category": s(row.get("category")),
        "closing_rank": int(row.get("closing_rank")),
    }


def canonical_normalize(row):
    r = raw_normalize(row)

    # Deliberate normalization only.
    # CSV uses "Round 1".
    # Staged import uses "ROUND 1".
    r["round"] = r["round"].upper()

    return r


def key(row):
    return (
        row["college_code"],
        row["category"],
        row["closing_rank"],
    )


if not csv_path.is_file():
    raise RuntimeError(
        "Round 1 CSV missing."
    )


before_sha = sha256(csv_path)

if before_sha != expected_sha:
    raise RuntimeError(
        "Historical CSV checksum mismatch."
    )


with csv_path.open(
    "r",
    encoding="utf-8-sig",
    newline=""
) as f:

    reader = csv.DictReader(f)

    if reader.fieldnames != fields:
        raise RuntimeError(
            "Unexpected CSV headers: "
            + repr(reader.fieldnames)
        )

    csv_source = list(reader)


csv_raw = [
    raw_normalize(r)
    for r in csv_source
]

csv_canonical = [
    canonical_normalize(r)
    for r in csv_source
]


print(
    "\n========== CSV PRECHECK =========="
)

print("CSV_SHA256:", before_sha)
print("CSV_ROWS:", len(csv_raw))

csv_categories = Counter(
    r["category"]
    for r in csv_raw
)

print(
    "CSV_GM:",
    csv_categories.get("GM", 0)
)

print(
    "CSV_KKR:",
    csv_categories.get("KKR", 0)
)


if len(csv_raw) != 1129:
    raise RuntimeError(
        "Expected 1129 CSV rows."
    )

if csv_categories.get("GM", 0) != 819:
    raise RuntimeError(
        "Expected 819 GM rows."
    )

if csv_categories.get("KKR", 0) != 310:
    raise RuntimeError(
        "Expected 310 KKR rows."
    )


url = os.getenv("DATABASE_URL")

if not url:
    raise RuntimeError(
        "DATABASE_URL unavailable."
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


        imports = conn.execute(
            text("""
                SELECT
                    id,
                    filename,
                    status,
                    rows,
                    errors,
                    published_at
                FROM data_imports
                WHERE filename = :filename
            """),
            {
                "filename": expected_filename
            }
        ).mappings().all()


        if len(imports) != 1:
            raise RuntimeError(
                "Expected exactly one Round 1 import."
            )


        imp = imports[0]

        staged_source = imp["rows"]
        errors = imp["errors"]


        if not isinstance(
            staged_source,
            list
        ):
            raise RuntimeError(
                "Staged rows are not a JSON list."
            )


        staged_raw = [
            raw_normalize(r)
            for r in staged_source
        ]

        staged_canonical = [
            canonical_normalize(r)
            for r in staged_source
        ]


        print(
            "\n========== STAGED IMPORT =========="
        )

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

        print(
            "STAGED_ROWS:",
            len(staged_raw)
        )

        print(
            "IMPORT_ERRORS:",
            len(errors)
        )


        staged_categories = Counter(
            r["category"]
            for r in staged_raw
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


        csv_keys = [
            key(r)
            for r in csv_canonical
        ]

        staged_keys = [
            key(r)
            for r in staged_canonical
        ]


        csv_counts = Counter(
            csv_keys
        )

        staged_counts = Counter(
            staged_keys
        )


        csv_duplicates = [
            k for k, count
            in csv_counts.items()
            if count > 1
        ]

        staged_duplicates = [
            k for k, count
            in staged_counts.items()
            if count > 1
        ]


        csv_by_key = {
            key(r): r
            for r in csv_canonical
        }

        staged_by_key = {
            key(r): r
            for r in staged_canonical
        }


        csv_raw_by_key = {
            key(canon): raw
            for canon, raw
            in zip(
                csv_canonical,
                csv_raw
            )
        }

        staged_raw_by_key = {
            key(canon): raw
            for canon, raw
            in zip(
                staged_canonical,
                staged_raw
            )
        }


        csv_key_set = set(
            csv_by_key
        )

        staged_key_set = set(
            staged_by_key
        )


        missing = sorted(
            csv_key_set -
            staged_key_set
        )

        extra = sorted(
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
            "CSV_DUPLICATE_KEYS:",
            len(csv_duplicates)
        )

        print(
            "STAGED_DUPLICATE_KEYS:",
            len(staged_duplicates)
        )

        print(
            "MISSING_IN_DATABASE:",
            len(missing)
        )

        print(
            "EXTRA_IN_DATABASE:",
            len(extra)
        )


        raw_mismatches = Counter()

        canonical_mismatches = Counter()

        canonical_matched = 0


        for k in sorted(
            csv_key_set &
            staged_key_set
        ):

            c_raw = csv_raw_by_key[k]
            d_raw = staged_raw_by_key[k]

            c_can = csv_by_key[k]
            d_can = staged_by_key[k]


            for field in fields:

                if (
                    c_raw[field]
                    !=
                    d_raw[field]
                ):
                    raw_mismatches[
                        field
                    ] += 1


                if (
                    c_can[field]
                    !=
                    d_can[field]
                ):
                    canonical_mismatches[
                        field
                    ] += 1


            if c_can == d_can:
                canonical_matched += 1


        print(
            "\n========== RAW REPRESENTATION CHECK =========="
        )

        raw_total = sum(
            raw_mismatches.values()
        )

        print(
            "RAW_TOTAL_FIELD_MISMATCHES:",
            raw_total
        )


        for field in fields:

            print(
                "RAW_{}_MISMATCHES:".format(
                    field.upper()
                ),
                raw_mismatches.get(
                    field,
                    0
                )
            )


        print(
            "RAW_ROUND_DIFFERENCE:"
        )

        print(
            '  CSV_VALUE: "Round 1"'
        )

        print(
            '  STAGED_VALUE: "ROUND 1"'
        )

        print(
            "  INTERPRETATION: "
            "IMPORT_CANONICALIZATION"
        )


        print(
            "\n========== CANONICAL FIELD CHECK =========="
        )

        canonical_total = sum(
            canonical_mismatches.values()
        )

        print(
            "CANONICALIZATION_RULE:",
            "round = strip + uppercase"
        )

        print(
            "FIELDS_CHECKED_PER_RECORD:",
            len(fields)
        )

        print(
            "TOTAL_CANONICAL_FIELD_COMPARISONS:",
            len(csv_canonical)
            *
            len(fields)
        )

        print(
            "CANONICAL_MATCHED_RECORDS:",
            canonical_matched
        )

        print(
            "CANONICAL_FIELD_MISMATCHES:",
            canonical_total
        )


        for field in fields:

            print(
                "CANONICAL_{}_MISMATCHES:".format(
                    field.upper()
                ),
                canonical_mismatches.get(
                    field,
                    0
                )
            )


        print(
            "\n========== ORDER CHECK =========="
        )

        canonical_order_matches = sum(
            1
            for c, d
            in zip(
                csv_canonical,
                staged_canonical
            )
            if c == d
        )

        exact_canonical_order = (
            len(csv_canonical)
            ==
            len(staged_canonical)
            and
            canonical_order_matches
            ==
            len(csv_canonical)
        )

        print(
            "CANONICAL_SAME_POSITION_MATCHES:",
            canonical_order_matches
        )

        print(
            "CANONICAL_EXACT_ROW_ORDER:",
            exact_canonical_order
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
                    reviewed_by,
                    reviewed_at,
                    published_at,
                    status,
                    is_current
                FROM admission_sources
                WHERE import_id = :import_id
            """),
            {
                "import_id": imp["id"]
            }
        ).mappings().all()


        if len(sources) != 1:
            raise RuntimeError(
                "Expected one admission source."
            )


        source = sources[0]


        provenance_missing = [
            field
            for field in (
                "official_url",
                "document_sha256",
                "publication_date",
                "reviewed_by",
                "reviewed_at",
            )
            if source[field] is None
        ]


        provenance_status = (
            "COMPLETE"
            if not provenance_missing
            else "INCOMPLETE_METADATA"
        )


        print(
            "\n========== SOURCE PROVENANCE =========="
        )

        print(
            "SOURCE_ID:",
            source["id"]
        )

        print(
            "SOURCE_UPLOAD_SHA256:",
            source["upload_sha256"]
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


        admission_count = conn.execute(
            text(
                "SELECT COUNT(*) "
                "FROM admission_cutoffs"
            )
        ).scalar()


        cutoff_count = conn.execute(
            text(
                "SELECT COUNT(*) "
                "FROM cutoffs"
            )
        ).scalar()


        print(
            "\n========== PUBLICATION CHECK =========="
        )

        print(
            "ADMISSION_CUTOFFS_ROWS:",
            admission_count
        )

        print(
            "CUTOFFS_ROWS:",
            cutoff_count
        )


        raw_pattern_valid = (
            raw_total == 1129
            and
            raw_mismatches.get(
                "round",
                0
            ) == 1129
            and
            all(
                raw_mismatches.get(
                    field,
                    0
                ) == 0
                for field in fields
                if field != "round"
            )
        )


        equivalence_pass = all([
            len(csv_canonical) == 1129,
            len(staged_canonical) == 1129,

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

            len(csv_duplicates) == 0,
            len(staged_duplicates) == 0,

            len(missing) == 0,
            len(extra) == 0,

            raw_pattern_valid,

            canonical_matched == 1129,

            canonical_total == 0,

            imp["status"] == "staged",

            imp["published_at"]
            is None,

            len(errors) == 0,

            source[
                "upload_sha256"
            ] == expected_sha,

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


        status = (
            "PASS"
            if equivalence_pass
            else "FAIL"
        )


        tx.rollback()


        after_sha = sha256(
            csv_path
        )

        if after_sha != before_sha:
            raise RuntimeError(
                "Historical CSV changed."
            )


        report = {
            "dataset":
                expected_filename,

            "csv_sha256":
                expected_sha,

            "csv_rows":
                len(csv_canonical),

            "staged_rows":
                len(staged_canonical),

            "gm_records": 819,
            "kkr_records": 310,

            "numeric_keys":
                1129,

            "missing_in_database":
                len(missing),

            "extra_in_database":
                len(extra),

            "csv_duplicate_keys":
                len(csv_duplicates),

            "database_duplicate_keys":
                len(staged_duplicates),

            "raw_field_mismatches":
                dict(raw_mismatches),

            "raw_total_field_mismatches":
                raw_total,

            "raw_round_representation":
                {
                    "csv": "Round 1",
                    "staged": "ROUND 1",
                    "classification":
                        "IMPORT_CANONICALIZATION",
                },

            "canonicalization_rule":
                {
                    "round":
                        "strip_then_uppercase"
                },

            "canonical_matched_records":
                canonical_matched,

            "canonical_field_mismatches":
                dict(
                    canonical_mismatches
                ),

            "canonical_total_field_mismatches":
                canonical_total,

            "canonical_exact_row_order":
                exact_canonical_order,

            "import_id":
                imp["id"],

            "import_status":
                imp["status"],

            "import_errors":
                len(errors),

            "source_id":
                source["id"],

            "source_status":
                source["status"],

            "upload_sha256_match":
                source[
                    "upload_sha256"
                ] == expected_sha,

            "provenance_metadata_status":
                provenance_status,

            "provenance_missing_fields":
                provenance_missing,

            "published_cutoffs":
                admission_count
                +
                cutoff_count,

            "database_equivalence":
                status,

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

        output = (
            verify_dir /
            (
                "comedk-2023-r1-db-check-v2-"
                + stamp
                + ".json"
            )
        )


        with output.open(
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
            "\n========== FINAL DATABASE SUMMARY V2 =========="
        )

        print(
            "CSV_RECORDS:",
            len(csv_canonical)
        )

        print(
            "STAGED_RECORDS:",
            len(staged_canonical)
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
            len(missing)
        )

        print(
            "EXTRA_IN_DATABASE:",
            len(extra)
        )

        print(
            "RAW_FIELD_MISMATCHES:",
            raw_total
        )

        print(
            "RAW_ROUND_CASE_DIFFERENCES:",
            raw_mismatches.get(
                "round",
                0
            )
        )

        print(
            "CANONICAL_MATCHED_RECORDS:",
            canonical_matched
        )

        print(
            "CANONICAL_FIELD_MISMATCHES:",
            canonical_total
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
            ] == expected_sha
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
            status
        )

        print(
            "REPORT:",
            output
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


        if not equivalence_pass:
            raise RuntimeError(
                "Round 1 DB V2 equivalence failed."
            )


    except Exception:

        if tx.is_active:
            tx.rollback()

        raise
