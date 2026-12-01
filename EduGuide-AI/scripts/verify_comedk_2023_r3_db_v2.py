import csv
import json
import os
import sys
from collections import Counter
from urllib.parse import urlparse

from sqlalchemy import create_engine, text


csv_path = sys.argv[1]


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


def raw_tuple(row):
    return (
        str(row.get("exam") or ""),
        str(row.get("year") or ""),
        str(row.get("round") or ""),
        str(row.get("college_code") or ""),
        str(row.get("college") or ""),
        str(row.get("branch_code") or ""),
        str(row.get("branch") or ""),
        str(row.get("category") or ""),
        str(row.get("closing_rank") or ""),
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


def parse_json(value):
    if not isinstance(value, str):
        return value

    value = value.strip()

    if not value:
        return value

    try:
        return json.loads(value)
    except Exception:
        return value


def find_row_lists(value):
    value = parse_json(value)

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

    priority = [
        "rows",
        "data",
        "records",
        "payload",
        "content",
    ]

    for key in priority:

        if key in mapping:
            candidates.extend(
                find_row_lists(
                    mapping[key]
                )
            )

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


def is_target(row):
    return (
        clean(row.get("exam")).upper()
            == "COMEDK"
        and
        clean(row.get("year"))
            == "2023"
        and
        clean(row.get("round")).upper()
            == "ROUND 3"
    )


with open(
    csv_path,
    encoding="utf-8-sig",
    newline=""
) as f:

    source_rows = list(
        csv.DictReader(f)
    )


if len(source_rows) != 455:
    raise RuntimeError(
        "Expected 455 source rows."
    )


source_numeric = Counter(
    numeric_key(row)
    for row in source_rows
)

source_full = Counter(
    canonical(row)
    for row in source_rows
)

source_raw = Counter(
    raw_tuple(row)
    for row in source_rows
)


if len(source_numeric) != 455:
    raise RuntimeError(
        "Source numeric keys are not unique."
    )


categories = Counter(
    clean(row.get("category")).upper()
    for row in source_rows
)


if categories != Counter({
    "GM": 455
}):
    raise RuntimeError(
        "Unexpected source category distribution."
    )


url = os.environ.get(
    "DATABASE_URL"
)

if not url:
    raise RuntimeError(
        "DATABASE_URL unavailable."
    )


host = (
    urlparse(url).hostname
    or ""
)


print(
    "DATABASE_HOST="
    + host
)


if "ap-south-1" not in host:
    raise RuntimeError(
        "Not connected to Mumbai Supabase."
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
                "FROM alembic_version "
                "LIMIT 1"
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

        imports = conn.execute(
            text(
                "SELECT * "
                "FROM data_imports"
            )
        ).mappings().all()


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


        candidates = []


        for mapping in imports:

            payload = best_payload(
                mapping
            )

            if not payload:
                continue


            target = [
                row
                for row in payload
                if (
                    isinstance(row, dict)
                    and
                    is_target(row)
                )
            ]


            if not target:
                continue


            numeric_counter = Counter()
            full_counter = Counter()
            raw_counter = Counter()

            numeric_errors = 0
            full_errors = 0


            for row in target:

                try:
                    numeric_counter[
                        numeric_key(row)
                    ] += 1
                except Exception:
                    numeric_errors += 1

                try:
                    full_counter[
                        canonical(row)
                    ] += 1
                except Exception:
                    full_errors += 1

                raw_counter[
                    raw_tuple(row)
                ] += 1


            numeric_missing = list(
                (
                    source_numeric
                    -
                    numeric_counter
                ).elements()
            )

            numeric_extra = list(
                (
                    numeric_counter
                    -
                    source_numeric
                ).elements()
            )

            full_missing = list(
                (
                    source_full
                    -
                    full_counter
                ).elements()
            )

            full_extra = list(
                (
                    full_counter
                    -
                    source_full
                ).elements()
            )

            raw_missing = list(
                (
                    source_raw
                    -
                    raw_counter
                ).elements()
            )

            raw_extra = list(
                (
                    raw_counter
                    -
                    source_raw
                ).elements()
            )


            item = {
                "import_id":
                    str(
                        mapping.get("id")
                    ),

                "filename":
                    str(
                        mapping.get("filename")
                    ),

                "object_key":
                    str(
                        mapping.get("object_key")
                    ),

                "status":
                    str(
                        mapping.get("status")
                    ),

                "published_at":
                    str(
                        mapping.get("published_at")
                    ),

                "payload_total":
                    len(payload),

                "target_rows":
                    len(target),

                "gm":
                    sum(
                        1
                        for row in target
                        if clean(
                            row.get("category")
                        ).upper()
                        == "GM"
                    ),

                "numeric_missing":
                    len(
                        numeric_missing
                    ),

                "numeric_extra":
                    len(
                        numeric_extra
                    ),

                "full_missing":
                    len(
                        full_missing
                    ),

                "full_extra":
                    len(
                        full_extra
                    ),

                "raw_missing":
                    len(
                        raw_missing
                    ),

                "raw_extra":
                    len(
                        raw_extra
                    ),

                "numeric_parse_errors":
                    numeric_errors,

                "full_parse_errors":
                    full_errors,
            }


            candidates.append(
                item
            )


        print(
            "\n========== 2023 R3 STAGED IMPORTS =========="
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
                item["target_rows"]
                    == 455
                and
                item["gm"]
                    == 455
                and
                item["numeric_missing"]
                    == 0
                and
                item["numeric_extra"]
                    == 0
                and
                item["numeric_parse_errors"]
                    == 0
            )
        ]


        exact_full = [
            item
            for item in candidates
            if (
                item["target_rows"]
                    == 455
                and
                item["gm"]
                    == 455
                and
                item["full_missing"]
                    == 0
                and
                item["full_extra"]
                    == 0
                and
                item["full_parse_errors"]
                    == 0
            )
        ]


        exact_raw = [
            item
            for item in candidates
            if (
                item["target_rows"]
                    == 455
                and
                item["raw_missing"]
                    == 0
                and
                item["raw_extra"]
                    == 0
            )
        ]


        print(
            "\n========== DATABASE EQUIVALENCE =========="
        )

        print(
            "EXPECTED_RECORDS=455"
        )

        print(
            "EXPECTED_CATEGORY=GM"
        )

        print(
            "EXACT_NUMERIC_IMPORTS="
            + str(
                len(exact_numeric)
            )
        )

        print(
            "EXACT_FULL_IMPORTS="
            + str(
                len(exact_full)
            )
        )

        print(
            "EXACT_RAW_IMPORTS="
            + str(
                len(exact_raw)
            )
        )


        if len(exact_full) == 1:

            verdict = "PASS"

            selected = exact_full[0]

            print(
                "IMPORT_ID="
                + selected[
                    "import_id"
                ]
            )

            print(
                "IMPORT_FILENAME="
                + selected[
                    "filename"
                ]
            )

            print(
                "IMPORT_OBJECT_KEY="
                + selected[
                    "object_key"
                ]
            )

            print(
                "IMPORT_STATUS="
                + selected[
                    "status"
                ]
            )

            print(
                "PUBLISHED_AT="
                + selected[
                    "published_at"
                ]
            )

            print(
                "TARGET_ROWS="
                + str(
                    selected[
                        "target_rows"
                    ]
                )
            )

            print(
                "TARGET_GM="
                + str(
                    selected[
                        "gm"
                    ]
                )
            )

            print(
                "NUMERIC_MISSING="
                + str(
                    selected[
                        "numeric_missing"
                    ]
                )
            )

            print(
                "NUMERIC_EXTRA="
                + str(
                    selected[
                        "numeric_extra"
                    ]
                )
            )

            print(
                "FULL_MISSING="
                + str(
                    selected[
                        "full_missing"
                    ]
                )
            )

            print(
                "FULL_EXTRA="
                + str(
                    selected[
                        "full_extra"
                    ]
                )
            )

            print(
                "RAW_MISSING="
                + str(
                    selected[
                        "raw_missing"
                    ]
                )
            )

            print(
                "RAW_EXTRA="
                + str(
                    selected[
                        "raw_extra"
                    ]
                )
            )


        elif len(exact_full) > 1:

            verdict = (
                "NEEDS_REVIEW_MULTIPLE_EXACT_IMPORTS"
            )

        elif exact_numeric:

            verdict = (
                "NEEDS_REVIEW_METADATA_MISMATCH"
            )

        elif candidates:

            verdict = (
                "NEEDS_REVIEW_STAGED_DATA_MISMATCH"
            )

        else:

            verdict = (
                "NEEDS_REVIEW_NO_STAGED_IMPORT"
            )


        print(
            "DATABASE_EQUIVALENCE="
            + verdict
        )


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

        print(
            "PUBLICATION=NONE"
        )


        if verdict != "PASS":

            raise RuntimeError(
                "2023 R3 staged DB equivalence requires review."
            )


    finally:

        tx.rollback()