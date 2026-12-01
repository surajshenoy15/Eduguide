import csv
import json
import os
import re
import sys
from collections import Counter
from urllib.parse import urlparse

from sqlalchemy import create_engine, text


candidate_path = sys.argv[1]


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


def clean(value):
    return " ".join(
        str(value or "")
        .strip()
        .split()
    )


def canonical(row):

    return (
        clean(row.get("exam")).upper(),
        clean(row.get("year")),
        clean(row.get("round")).upper(),
        clean(row.get("college_code")).upper(),
        clean(row.get("college")).casefold(),
        clean(row.get("branch_code")).upper(),
        clean(row.get("branch")).casefold(),
        clean(row.get("category")).upper(),
        str(
            int(
                clean(
                    row.get("closing_rank")
                )
            )
        ),
    )


def numeric_key(row):

    return (
        clean(row.get("college_code")).upper(),
        clean(row.get("category")).upper(),
        int(
            clean(
                row.get("closing_rank")
            )
        ),
    )


def parse_possible_json(value):

    if not isinstance(value, str):
        return value

    value = value.strip()

    if not value:
        return value

    if (
        value.startswith("[")
        or
        value.startswith("{")
    ):

        try:
            return json.loads(value)
        except Exception:
            return value

    return value


def find_row_lists(value):

    value = parse_possible_json(value)

    found = []

    if isinstance(value, list):

        if (
            value
            and
            all(
                isinstance(item, dict)
                for item in value
            )
        ):
            found.append(value)

        for item in value:
            found.extend(
                find_row_lists(item)
            )

    elif isinstance(value, dict):

        for child in value.values():
            found.extend(
                find_row_lists(child)
            )

    return found


def best_payload(mapping):

    candidates = []

    # Prefer likely payload columns.
    priority = [
        "rows",
        "data",
        "records",
        "payload",
        "content",
    ]

    for name in priority:

        if name in mapping:
            candidates.extend(
                find_row_lists(
                    mapping[name]
                )
            )

    # Generic fallback.
    for key, value in mapping.items():

        if key in priority:
            continue

        candidates.extend(
            find_row_lists(value)
        )

    if not candidates:
        return None

    return max(
        candidates,
        key=len
    )


def target_row(row):

    return (
        clean(row.get("exam")).upper()
            == "COMEDK"
        and
        clean(row.get("year"))
            == "2024"
        and
        clean(row.get("round")).upper()
            == "ROUND 3"
    )


with open(
    candidate_path,
    encoding="utf-8-sig",
    newline=""
) as f:

    candidate_rows = list(
        csv.DictReader(f)
    )


if len(candidate_rows) != 339:
    raise RuntimeError(
        f"Expected 339 candidate rows, found {len(candidate_rows)}"
    )


candidate_full = Counter(
    canonical(row)
    for row in candidate_rows
)

candidate_numeric = Counter(
    numeric_key(row)
    for row in candidate_rows
)


url = os.environ.get(
    "DATABASE_URL"
)

if not url:
    raise RuntimeError(
        "DATABASE_URL is missing."
    )


host = urlparse(
    url
).hostname or ""


print(
    "DATABASE_HOST=" + host
)


if "ap-south-1" not in host:

    raise RuntimeError(
        "API is not connected to Mumbai Supabase."
    )


engine = create_engine(
    url,
    pool_pre_ping=True
)


with engine.connect() as conn:

    tx = conn.begin()

    try:

        conn.execute(
            text(
                "SET TRANSACTION READ ONLY"
            )
        )

        version = conn.execute(
            text(
                "SELECT current_setting('server_version')"
            )
        ).scalar_one()

        alembic = conn.execute(
            text(
                "SELECT version_num "
                "FROM alembic_version LIMIT 1"
            )
        ).scalar_one()

        import_total = conn.execute(
            text(
                "SELECT COUNT(*) "
                "FROM data_imports"
            )
        ).scalar_one()

        admission_total = conn.execute(
            text(
                "SELECT COUNT(*) "
                "FROM admission_cutoffs"
            )
        ).scalar_one()

        legacy_total = conn.execute(
            text(
                "SELECT COUNT(*) "
                "FROM cutoffs"
            )
        ).scalar_one()

        rows = conn.execute(
            text(
                "SELECT * FROM data_imports"
            )
        ).mappings().all()

        import_columns = list(
            rows[0].keys()
        ) if rows else []


        print(
            "POSTGRES_VERSION="
            + str(version)
        )

        print(
            "ALEMBIC_VERSION="
            + str(alembic)
        )

        print(
            "DATA_IMPORTS_TOTAL="
            + str(import_total)
        )

        print(
            "ADMISSION_CUTOFFS_TOTAL="
            + str(admission_total)
        )

        print(
            "LEGACY_CUTOFFS_TOTAL="
            + str(legacy_total)
        )

        print(
            "DATA_IMPORT_COLUMNS="
            + "|".join(
                import_columns
            )
        )


        candidates = []


        for mapping in rows:

            payload = best_payload(
                mapping
            )

            if not payload:
                continue

            target_payload = [
                item
                for item in payload
                if isinstance(item, dict)
                and target_row(item)
            ]

            if not target_payload:
                continue

            numeric_counter = Counter()

            numeric_parse_errors = 0

            for item in target_payload:

                try:
                    numeric_counter[
                        numeric_key(item)
                    ] += 1
                except Exception:
                    numeric_parse_errors += 1


            full_counter = Counter()

            full_parse_errors = 0

            for item in target_payload:

                try:
                    full_counter[
                        canonical(item)
                    ] += 1
                except Exception:
                    full_parse_errors += 1


            numeric_missing = list(
                (
                    candidate_numeric
                    -
                    numeric_counter
                ).elements()
            )

            numeric_extra = list(
                (
                    numeric_counter
                    -
                    candidate_numeric
                ).elements()
            )


            full_missing = list(
                (
                    candidate_full
                    -
                    full_counter
                ).elements()
            )

            full_extra = list(
                (
                    full_counter
                    -
                    candidate_full
                ).elements()
            )


            import_id = mapping.get(
                "id"
            )

            source_id = mapping.get(
                "source_id"
            )


            result = {
                "import_id":
                    str(import_id),

                "source_id":
                    (
                        str(source_id)
                        if source_id is not None
                        else "NONE"
                    ),

                "payload_total":
                    len(payload),

                "target_rows":
                    len(target_payload),

                "numeric_missing":
                    len(numeric_missing),

                "numeric_extra":
                    len(numeric_extra),

                "full_missing":
                    len(full_missing),

                "full_extra":
                    len(full_extra),

                "numeric_parse_errors":
                    numeric_parse_errors,

                "full_parse_errors":
                    full_parse_errors,
            }


            candidates.append(
                result
            )


        print(
            "\n========== ROUND 3 STAGED IMPORTS =========="
        )

        print(
            "CANDIDATE_IMPORTS="
            + str(
                len(candidates)
            )
        )


        for index, item in enumerate(
            candidates,
            1
        ):

            print(
                "IMPORT_{}=".format(index)
                +
                json.dumps(
                    item,
                    separators=(",", ":")
                )
            )


        exact_numeric = [
            item
            for item in candidates
            if (
                item["target_rows"] == 339
                and
                item["numeric_missing"] == 0
                and
                item["numeric_extra"] == 0
                and
                item["numeric_parse_errors"] == 0
            )
        ]


        exact_full = [
            item
            for item in candidates
            if (
                item["target_rows"] == 339
                and
                item["full_missing"] == 0
                and
                item["full_extra"] == 0
                and
                item["full_parse_errors"] == 0
            )
        ]


        old_213 = [
            item
            for item in candidates
            if (
                item["target_rows"] == 213
                and
                item["numeric_missing"] == 126
                and
                item["numeric_extra"] == 0
            )
        ]


        print(
            "\n========== EQUIVALENCE =========="
        )

        print(
            "EXPECTED_CORRECT_RECORDS=339"
        )

        print(
            "EXACT_NUMERIC_339_IMPORTS="
            + str(
                len(exact_numeric)
            )
        )

        print(
            "EXACT_FULL_339_IMPORTS="
            + str(
                len(exact_full)
            )
        )

        print(
            "OLD_213_IMPORTS="
            + str(
                len(old_213)
            )
        )


        if exact_full:

            status = (
                "EXACT_339_ALREADY_STAGED"
            )

        elif exact_numeric:

            status = (
                "339_NUMERIC_MATCH_METADATA_REVIEW"
            )

        elif old_213:

            status = (
                "OLD_213_STAGED_NEEDS_126_ADDITION"
            )

        elif candidates:

            status = (
                "STAGED_IMPORT_NEEDS_REVIEW"
            )

        else:

            status = (
                "NO_ROUND3_STAGED_IMPORT_FOUND"
            )


        print(
            "STAGED_IMPORT_STATUS="
            + status
        )


        # Publication checks remain read-only.
        print(
            "\n========== PUBLICATION STATE =========="
        )

        print(
            "ADMISSION_CUTOFFS_TOTAL="
            + str(
                admission_total
            )
        )

        print(
            "DATABASE_WRITES=NONE"
        )

        print(
            "TRANSACTION=READ_ONLY_ROLLBACK"
        )

    finally:

        tx.rollback()