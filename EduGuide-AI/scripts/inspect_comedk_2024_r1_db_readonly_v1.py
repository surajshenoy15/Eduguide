import json
import os
import sys

from sqlalchemy import create_engine, inspect, text


db_url = (
    os.getenv("DATABASE_URL")
    or os.getenv("SQLALCHEMY_DATABASE_URI")
    or os.getenv("DB_URL")
)

if not db_url:
    raise RuntimeError(
        "Database URL environment variable not found in API container."
    )


engine = create_engine(
    db_url,
    future=True
)


TARGET_TABLES = [
    "data_imports",
    "admission_sources",
    "cutoffs",
    "admission_cutoffs",
]


def print_candidate_rows(
    conn,
    table
):
    query = text(
        f'''
        SELECT
            (
                to_jsonb(t)
                - 'rows'
                - 'data'
                - 'payload'
                - 'content'
                - 'raw_data'
            ) AS metadata,

            CASE
                WHEN jsonb_typeof(
                    to_jsonb(t)->'rows'
                ) = 'array'
                THEN jsonb_array_length(
                    to_jsonb(t)->'rows'
                )
                ELSE NULL
            END AS rows_json_count

        FROM "{table}" t

        WHERE
            (
                (
                    to_jsonb(t)
                    - 'rows'
                    - 'data'
                    - 'payload'
                    - 'content'
                    - 'raw_data'
                )::text
            ) ILIKE '%COMEDK%'

            AND

            (
                (
                    to_jsonb(t)
                    - 'rows'
                    - 'data'
                    - 'payload'
                    - 'content'
                    - 'raw_data'
                )::text
            ) ILIKE '%2024%'

        ORDER BY
            rows_json_count DESC NULLS LAST
        '''
    )

    rows = conn.execute(
        query
    ).mappings().all()

    print(
        "CANDIDATE_ROWS:",
        len(rows)
    )

    for index, row in enumerate(
        rows,
        1
    ):
        print(
            "\nCANDIDATE:",
            index
        )

        print(
            "ROWS_JSON_COUNT:",
            row[
                "rows_json_count"
            ]
        )

        metadata = row[
            "metadata"
        ]

        if isinstance(
            metadata,
            str
        ):
            try:
                metadata = json.loads(
                    metadata
                )
            except Exception:
                pass

        print(
            "METADATA:",
            json.dumps(
                metadata,
                indent=2,
                ensure_ascii=False,
                default=str
            )
        )


with engine.connect() as conn:

    tx = conn.begin()

    try:
        conn.execute(
            text(
                "SET TRANSACTION READ ONLY"
            )
        )

        inspector = inspect(
            conn
        )

        existing_tables = set(
            inspector.get_table_names(
                schema="public"
            )
        )

        print(
            "\n========== COMEDK 2024 ROUND 1 DB READ-ONLY INSPECTION =========="
        )

        print(
            "TRANSACTION_MODE: READ ONLY"
        )

        print(
            "TARGET_CSV_RECORDS: 1196"
        )

        print(
            "EXPECTED_CSV_SHA256: "
            "76e7c8d2f9a938d87b1886648e6bad9c"
            "51098df13122580767d0ee3210fa2436"
        )


        for table in TARGET_TABLES:

            print(
                "\n========================================"
            )

            print(
                "TABLE:",
                table
            )

            print(
                "========================================"
            )


            if table not in existing_tables:

                print(
                    "STATUS: NOT_FOUND"
                )

                continue


            columns = inspector.get_columns(
                table,
                schema="public"
            )

            print(
                "STATUS: FOUND"
            )

            print(
                "COLUMNS:"
            )

            for column in columns:

                print(
                    "  {} | {}".format(
                        column[
                            "name"
                        ],
                        column[
                            "type"
                        ]
                    )
                )


            total = conn.execute(
                text(
                    f'SELECT COUNT(*) FROM "{table}"'
                )
            ).scalar_one()


            print(
                "TOTAL_ROWS:",
                total
            )


            print_candidate_rows(
                conn,
                table
            )


        print(
            "\n========== LIVE TABLE COUNTS =========="
        )


        for table in [
            "cutoffs",
            "admission_cutoffs",
        ]:

            if table not in existing_tables:

                print(
                    "{}: NOT_FOUND".format(
                        table
                    )
                )

                continue


            total = conn.execute(
                text(
                    f'SELECT COUNT(*) FROM "{table}"'
                )
            ).scalar_one()


            comedk_2024 = conn.execute(
                text(
                    f'''
                    SELECT COUNT(*)
                    FROM "{table}" t
                    WHERE
                        (
                            (
                                to_jsonb(t)
                                - 'payload'
                                - 'data'
                                - 'raw_data'
                            )::text
                        ) ILIKE '%COMEDK%'

                        AND

                        (
                            (
                                to_jsonb(t)
                                - 'payload'
                                - 'data'
                                - 'raw_data'
                            )::text
                        ) ILIKE '%2024%'
                    '''
                )
            ).scalar_one()


            print(
                "{} TOTAL={} COMEDK_2024_CANDIDATES={}".format(
                    table,
                    total,
                    comedk_2024
                )
            )


        print(
            "\n========== READ-ONLY SUMMARY =========="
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

    finally:
        tx.rollback()
