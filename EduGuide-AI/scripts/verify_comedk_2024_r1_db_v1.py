import base64
import csv
import hashlib
import io
import json
import os
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import create_engine, text


EXPECTED_SHA = (
    "76e7c8d2f9a938d87b1886648e6bad9c"
    "51098df13122580767d0ee3210fa2436"
)

IMPORT_ID = (
    "d21f19de963048f89123c7c163a0450b"
)

SOURCE_ID = (
    "76840a117f4247be9c4496826dc23461"
)

EXPECTED_FILENAME = (
    "COMEDK_2024_Round1.csv"
)

FIELDS = [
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


csv_bytes = base64.b64decode(
    "__CSV_B64__"
)

csv_sha = hashlib.sha256(
    csv_bytes
).hexdigest()

if csv_sha != EXPECTED_SHA:
    raise RuntimeError(
        "Embedded CSV checksum mismatch."
    )


reader = csv.DictReader(
    io.StringIO(
        csv_bytes.decode(
            "utf-8-sig"
        )
    )
)

csv_rows = list(
    reader
)


if reader.fieldnames != FIELDS:
    raise RuntimeError(
        "Unexpected CSV field order: {}".format(
            reader.fieldnames
        )
    )


def scalar(value):

    if value is None:
        return None

    return value


def raw_value(field, value):

    if field == "year":

        return int(
            value
        )

    if field == "closing_rank":

        return int(
            float(
                value
            )
        )

    return str(
        value
    )


def canonical_value(
    field,
    value
):

    value = raw_value(
        field,
        value
    )

    if field == "round":

        return (
            value
            .strip()
            .upper()
        )

    return value


def raw_tuple(row):

    return tuple(
        raw_value(
            field,
            row.get(
                field
            )
        )
        for field in FIELDS
    )


def canonical_tuple(row):

    return tuple(
        canonical_value(
            field,
            row.get(
                field
            )
        )
        for field in FIELDS
    )


def json_safe(value):

    if value is None:
        return None

    if isinstance(
        value,
        (
            str,
            int,
            float,
            bool,
            list,
            dict,
        )
    ):
        return value

    return str(
        value
    )


if len(csv_rows) != 1196:
    raise RuntimeError(
        "Expected 1196 CSV rows."
    )


csv_canonical = [
    canonical_tuple(
        row
    )
    for row in csv_rows
]

csv_counter = Counter(
    csv_canonical
)

csv_duplicate_rows = sum(
    count - 1
    for count in csv_counter.values()
    if count > 1
)


db_url = (
    os.getenv(
        "DATABASE_URL"
    )
    or
    os.getenv(
        "SQLALCHEMY_DATABASE_URI"
    )
    or
    os.getenv(
        "DB_URL"
    )
)

if not db_url:
    raise RuntimeError(
        "Database URL environment variable missing."
    )


engine = create_engine(
    db_url,
    future=True
)


print(
    "\n========== COMEDK 2024 ROUND 1 DATABASE V1 =========="
)

print(
    "CSV_SHA256:",
    csv_sha
)

print(
    "CSV_RECORDS:",
    len(
        csv_rows
    )
)

print(
    "CSV_FIELDS:",
    "|".join(
        FIELDS
    )
)

print(
    "CSV_DUPLICATE_FULL_ROWS:",
    csv_duplicate_rows
)


report = {}


with engine.connect() as conn:

    tx = conn.begin()

    try:

        conn.execute(
            text(
                "SET TRANSACTION READ ONLY"
            )
        )


        import_row = conn.execute(
            text(
                '''
                SELECT
                    id,
                    filename,
                    object_key,
                    status,
                    rows,
                    errors,
                    uploaded_by,
                    created_at,
                    published_at
                FROM data_imports
                WHERE id = :id
                '''
            ),
            {
                "id":
                    IMPORT_ID
            }
        ).mappings().one_or_none()


        if import_row is None:
            raise RuntimeError(
                "Target data_import not found."
            )


        staged_rows = import_row[
            "rows"
        ]

        if isinstance(
            staged_rows,
            str
        ):
            staged_rows = json.loads(
                staged_rows
            )


        errors = import_row[
            "errors"
        ]

        if isinstance(
            errors,
            str
        ):
            errors = json.loads(
                errors
            )


        if not isinstance(
            staged_rows,
            list
        ):
            raise RuntimeError(
                "data_imports.rows is not a JSON array."
            )


        print(
            "\n========== DATA IMPORT =========="
        )

        print(
            "IMPORT_ID:",
            import_row[
                "id"
            ]
        )

        print(
            "FILENAME:",
            import_row[
                "filename"
            ]
        )

        print(
            "STATUS:",
            import_row[
                "status"
            ]
        )

        print(
            "STAGED_RECORDS:",
            len(
                staged_rows
            )
        )

        print(
            "IMPORT_ERRORS:",
            len(
                errors or []
            )
        )

        print(
            "PUBLISHED_AT:",
            import_row[
                "published_at"
            ]
        )


        exact_keys = all(
            set(
                row.keys()
            )
            ==
            set(
                FIELDS
            )
            for row in staged_rows
        )


        union_keys = sorted(
            {
                key
                for row in staged_rows
                for key in row.keys()
            }
        )


        print(
            "STAGED_ROW_KEYS:",
            "|".join(
                union_keys
            )
        )

        print(
            "STAGED_ROW_KEYS_EXACT_9:",
            exact_keys
        )


        staged_canonical = [
            canonical_tuple(
                row
            )
            for row in staged_rows
        ]

        staged_counter = Counter(
            staged_canonical
        )

        staged_duplicate_rows = sum(
            count - 1
            for count in staged_counter.values()
            if count > 1
        )


        missing = (
            csv_counter
            -
            staged_counter
        )

        extra = (
            staged_counter
            -
            csv_counter
        )


        missing_count = sum(
            missing.values()
        )

        extra_count = sum(
            extra.values()
        )


        print(
            "\n========== 9-FIELD CANONICAL EQUIVALENCE =========="
        )

        print(
            "CSV_CANONICAL_RECORDS:",
            len(
                csv_canonical
            )
        )

        print(
            "STAGED_CANONICAL_RECORDS:",
            len(
                staged_canonical
            )
        )

        print(
            "CSV_DUPLICATE_FULL_ROWS:",
            csv_duplicate_rows
        )

        print(
            "STAGED_DUPLICATE_FULL_ROWS:",
            staged_duplicate_rows
        )

        print(
            "CSV_MISSING_FROM_STAGED_DB:",
            missing_count
        )

        print(
            "STAGED_DB_EXTRA_ROWS:",
            extra_count
        )


        canonical_order_equal = (
            csv_canonical
            ==
            staged_canonical
        )


        print(
            "EXACT_CANONICAL_ROW_ORDER:",
            canonical_order_equal
        )


        raw_field_mismatches = Counter()

        aligned_rows = min(
            len(
                csv_rows
            ),
            len(
                staged_rows
            )
        )


        for index in range(
            aligned_rows
        ):

            csv_row = csv_rows[
                index
            ]

            db_row = staged_rows[
                index
            ]


            for field in FIELDS:

                if (
                    raw_value(
                        field,
                        csv_row.get(
                            field
                        )
                    )
                    !=
                    raw_value(
                        field,
                        db_row.get(
                            field
                        )
                    )
                ):

                    raw_field_mismatches[
                        field
                    ] += 1


        total_raw_mismatches = sum(
            raw_field_mismatches.values()
        )


        print(
            "\n========== RAW FIELD AUDIT =========="
        )

        print(
            "ALIGNED_ROWS_CHECKED:",
            aligned_rows
        )

        print(
            "TOTAL_RAW_FIELD_MISMATCHES:",
            total_raw_mismatches
        )


        for field in FIELDS:

            print(
                "RAW_MISMATCH_{}: {}".format(
                    field.upper(),
                    raw_field_mismatches.get(
                        field,
                        0
                    )
                )
            )


        non_round_raw = sum(
            count
            for field, count
            in raw_field_mismatches.items()
            if field != "round"
        )


        print(
            "NON_ROUND_RAW_FIELD_MISMATCHES:",
            non_round_raw
        )

        print(
            "ROUND_CANONICALIZATION:",
            "strip+uppercase"
        )


        if missing_count:

            print(
                "\n========== MISSING ROW EXAMPLES =========="
            )

            for row, count in list(
                missing.items()
            )[:10]:

                print(
                    "COUNT={} ROW={}".format(
                        count,
                        row
                    )
                )


        if extra_count:

            print(
                "\n========== EXTRA ROW EXAMPLES =========="
            )

            for row, count in list(
                extra.items()
            )[:10]:

                print(
                    "COUNT={} ROW={}".format(
                        count,
                        row
                    )
                )


        source = conn.execute(
            text(
                '''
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
                WHERE id = :id
                '''
            ),
            {
                "id":
                    SOURCE_ID
            }
        ).mappings().one_or_none()


        if source is None:
            raise RuntimeError(
                "Target admission_source not found."
            )


        print(
            "\n========== ADMISSION SOURCE =========="
        )

        print(
            "SOURCE_ID:",
            source[
                "id"
            ]
        )

        print(
            "SOURCE_IMPORT_ID:",
            source[
                "import_id"
            ]
        )

        print(
            "SOURCE_EXAM:",
            source[
                "exam"
            ]
        )

        print(
            "SOURCE_YEAR:",
            source[
                "year"
            ]
        )

        print(
            "SOURCE_ROUND:",
            source[
                "round"
            ]
        )

        print(
            "SOURCE_QUOTA:",
            source[
                "quota"
            ]
        )

        print(
            "SOURCE_STATUS:",
            source[
                "status"
            ]
        )

        print(
            "SOURCE_IS_CURRENT:",
            source[
                "is_current"
            ]
        )

        print(
            "SOURCE_UPLOAD_SHA256:",
            source[
                "upload_sha256"
            ]
        )

        print(
            "SOURCE_UPLOAD_SHA_MATCH:",
            source[
                "upload_sha256"
            ]
            ==
            EXPECTED_SHA
        )

        print(
            "SOURCE_PUBLISHED_AT:",
            source[
                "published_at"
            ]
        )


        provenance_fields = [
            "official_url",
            "document_sha256",
            "publication_date",
            "reviewed_by",
            "reviewed_at",
        ]


        missing_provenance = [
            field
            for field in provenance_fields
            if source[
                field
            ] in (
                None,
                ""
            )
        ]


        print(
            "PROVENANCE_MISSING_FIELDS:",
            (
                "|".join(
                    missing_provenance
                )
                if missing_provenance
                else "NONE"
            )
        )


        live_admission_count = conn.execute(
            text(
                '''
                SELECT COUNT(*)
                FROM admission_cutoffs
                WHERE source_id = :source_id
                '''
            ),
            {
                "source_id":
                    SOURCE_ID
            }
        ).scalar_one()


        legacy_target_count = conn.execute(
            text(
                '''
                SELECT COUNT(*)
                FROM cutoffs
                WHERE import_id = :import_id
                '''
            ),
            {
                "import_id":
                    IMPORT_ID
            }
        ).scalar_one()


        print(
            "\n========== PUBLICATION SAFETY =========="
        )

        print(
            "ADMISSION_CUTOFFS_FOR_SOURCE:",
            live_admission_count
        )

        print(
            "LEGACY_CUTOFFS_FOR_IMPORT:",
            legacy_target_count
        )

        print(
            "IMPORT_PUBLISHED:",
            import_row[
                "published_at"
            ]
            is not None
        )

        print(
            "SOURCE_PUBLISHED:",
            source[
                "published_at"
            ]
            is not None
        )


        import_ok = (
            import_row[
                "filename"
            ]
            ==
            EXPECTED_FILENAME

            and

            import_row[
                "status"
            ]
            ==
            "staged"

            and

            import_row[
                "published_at"
            ]
            is None

            and

            len(
                errors or []
            )
            ==
            0

            and

            len(
                staged_rows
            )
            ==
            1196
        )


        source_ok = (
            source[
                "import_id"
            ]
            ==
            IMPORT_ID

            and

            str(
                source[
                    "exam"
                ]
            ).strip().upper()
            ==
            "COMEDK"

            and

            int(
                source[
                    "year"
                ]
            )
            ==
            2024

            and

            str(
                source[
                    "round"
                ]
            ).strip().upper()
            ==
            "ROUND 1"

            and

            source[
                "status"
            ]
            ==
            "staged"

            and

            source[
                "is_current"
            ]
            is False

            and

            source[
                "upload_sha256"
            ]
            ==
            EXPECTED_SHA

            and

            source[
                "published_at"
            ]
            is None
        )


        equivalence_ok = (
            len(
                csv_rows
            )
            ==
            1196

            and

            len(
                staged_rows
            )
            ==
            1196

            and

            exact_keys

            and

            missing_count
            ==
            0

            and

            extra_count
            ==
            0

            and

            non_round_raw
            ==
            0

            and

            import_ok

            and

            source_ok

            and

            live_admission_count
            ==
            0

            and

            legacy_target_count
            ==
            0
        )


        database_equivalence = (
            "PASS"
            if equivalence_ok
            else
            "NEEDS_REVIEW"
        )


        provenance_status = (
            "COMPLETE"
            if not missing_provenance
            else
            "INCOMPLETE_METADATA"
        )


        print(
            "\n========== FINAL DATABASE SUMMARY =========="
        )

        print(
            "CSV_RECORDS:",
            len(
                csv_rows
            )
        )

        print(
            "STAGED_DB_RECORDS:",
            len(
                staged_rows
            )
        )

        print(
            "FIELDS_CHECKED:",
            len(
                FIELDS
            )
        )

        print(
            "FIELD_COMPARISONS:",
            len(
                csv_rows
            )
            *
            len(
                FIELDS
            )
        )

        print(
            "CSV_MISSING_FROM_STAGED_DB:",
            missing_count
        )

        print(
            "STAGED_DB_EXTRA_ROWS:",
            extra_count
        )

        print(
            "NON_ROUND_RAW_FIELD_MISMATCHES:",
            non_round_raw
        )

        print(
            "CANONICAL_FIELD_MISMATCHES:",
            (
                missing_count
                +
                extra_count
            )
        )

        print(
            "EXACT_CANONICAL_ROW_ORDER:",
            canonical_order_equal
        )

        print(
            "IMPORT_STATUS:",
            import_row[
                "status"
            ]
        )

        print(
            "IMPORT_ERRORS:",
            len(
                errors or []
            )
        )

        print(
            "SOURCE_STATUS:",
            source[
                "status"
            ]
        )

        print(
            "SOURCE_IS_CURRENT:",
            source[
                "is_current"
            ]
        )

        print(
            "SOURCE_UPLOAD_SHA_MATCH:",
            source[
                "upload_sha256"
            ]
            ==
            EXPECTED_SHA
        )

        print(
            "ADMISSION_CUTOFFS_FOR_SOURCE:",
            live_admission_count
        )

        print(
            "LEGACY_CUTOFFS_FOR_IMPORT:",
            legacy_target_count
        )

        print(
            "PROVENANCE_METADATA_STATUS:",
            provenance_status
        )

        print(
            "DATABASE_EQUIVALENCE:",
            database_equivalence
        )

        print(
            "DATABASE_WRITES: NONE"
        )

        print(
            "TRANSACTION_COMMIT: NO"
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


        report = {
            "dataset":
                "COMEDK 2024 Round 1",

            "csv_sha256":
                csv_sha,

            "csv_records":
                len(
                    csv_rows
                ),

            "staged_records":
                len(
                    staged_rows
                ),

            "fields_checked":
                FIELDS,

            "field_comparisons":
                len(
                    csv_rows
                )
                *
                len(
                    FIELDS
                ),

            "staged_row_keys_exact_9":
                exact_keys,

            "csv_duplicate_full_rows":
                csv_duplicate_rows,

            "staged_duplicate_full_rows":
                staged_duplicate_rows,

            "missing_from_staged":
                missing_count,

            "extra_in_staged":
                extra_count,

            "raw_field_mismatches":
                {
                    field:
                        raw_field_mismatches.get(
                            field,
                            0
                        )
                    for field in FIELDS
                },

            "non_round_raw_field_mismatches":
                non_round_raw,

            "round_canonicalization":
                "strip+uppercase",

            "exact_canonical_row_order":
                canonical_order_equal,

            "import_id":
                IMPORT_ID,

            "import_status":
                import_row[
                    "status"
                ],

            "import_errors":
                len(
                    errors or []
                ),

            "source_id":
                SOURCE_ID,

            "source_status":
                source[
                    "status"
                ],

            "source_is_current":
                source[
                    "is_current"
                ],

            "source_upload_sha_match":
                source[
                    "upload_sha256"
                ]
                ==
                EXPECTED_SHA,

            "provenance_missing_fields":
                missing_provenance,

            "provenance_metadata_status":
                provenance_status,

            "admission_cutoffs_for_source":
                live_admission_count,

            "legacy_cutoffs_for_import":
                legacy_target_count,

            "database_equivalence":
                database_equivalence,

            "database_writes":
                0,

            "transaction_commit":
                False,

            "source_csv_modified":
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


        print(
            "__REPORT_JSON__="
            +
            json.dumps(
                report,
                ensure_ascii=False,
                default=json_safe
            )
        )


    finally:

        tx.rollback()
