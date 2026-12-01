import os
import sys
import csv
import io
import json
import hashlib

from pathlib import Path
from decimal import Decimal

from sqlalchemy import create_engine, text, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

MODE = sys.argv[1]

EXPECTED_OLD = "0005_mentor_mvp"
EXPECTED_NEW = "0006_rank_precision"

def sha(path):
    return hashlib.sha256(
        Path(path).read_bytes()
    ).hexdigest()

def column_inventory(connection):

    query = text("""
        SELECT
            table_name,
            column_name,
            data_type,
            numeric_precision,
            numeric_scale,
            is_nullable
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND (
              column_name ILIKE '%rank%'
              OR table_name = 'alembic_version'
          )
        ORDER BY table_name, ordinal_position
    """)

    return [
        dict(row)
        for row in connection.execute(query).mappings()
    ]

def revision(connection):

    exists = connection.scalar(
        text("""
            SELECT to_regclass(
                'public.alembic_version'
            ) IS NOT NULL
        """)
    )

    if not exists:
        return []

    return list(connection.scalars(
        text("""
            SELECT version_num
            FROM public.alembic_version
            ORDER BY version_num
        """)
    ))

def column(columns, table, name):

    matches = [
        row for row in columns
        if row["table_name"] == table
        and row["column_name"] == name
    ]

    assert len(matches) == 1, (table, name)

    return matches[0]

def check_precision(columns, precision, scale):

    rank = column(
        columns,
        "admission_cutoffs",
        "closing_rank"
    )

    assert rank["data_type"] == "numeric"
    assert rank["numeric_precision"] == precision
    assert rank["numeric_scale"] == scale
    assert rank["is_nullable"] == "NO"

    return rank

def isolated_test():

    url = make_url(os.environ["DATABASE_URL"])

    # Fail closed: never allow migration operations
    # against a non-disposable database.

    assert url.host == "eduguide-rank-db"
    assert url.database == "rank_precision_test"
    assert url.username == "rank_test"
    assert url.get_backend_name() == "postgresql"

    from alembic.config import Config
    from alembic import command

    from app.core.config import get_settings
    from app.core.models import (
        User,
        Prediction,
        Cutoff,
        DataImport,
        AdmissionSource,
        AdmissionCutoff
    )

    from app.features.admissions.routes import (
        _parse_csv_xlsx
    )

    from app.features.predictions.routes import DraftInput

    from pydantic import ValidationError

    configured_url = make_url(
        get_settings().database_url
    )

    assert configured_url == url

    engine = create_engine(
        url,
        pool_pre_ping=True
    )

    cfg = Config("/app/alembic.ini")

    print("DATABASE_TARGET: DISPOSABLE_POSTGRESQL")
    print("SOURCE_MODEL_SHA256:", sha(
        "/app/app/core/models.py"
    ))
    print("MIGRATION_SHA256:", sha(
        "/app/alembic/versions/0006_rank_precision.py"
    ))

    with engine.connect() as connection:

        version = connection.scalar(
            text("SHOW server_version")
        )

        database = connection.scalar(
            text("SELECT current_database()")
        )

        assert database == "rank_precision_test"
        assert revision(connection) == []

        print("POSTGRESQL_VERSION:", version)

    # ---------------------------------------
    # 1. Apply historical migrations to 0005
    # ---------------------------------------

    command.upgrade(cfg, EXPECTED_OLD)

    with engine.connect() as connection:

        assert revision(connection) == [EXPECTED_OLD]

        before = column_inventory(connection)

        old_type = check_precision(
            before, 12, 1
        )

    print("BASELINE_REVISION:", EXPECTED_OLD)
    print("BASELINE_RANK_TYPE:", json.dumps(old_type))

    # ---------------------------------------
    # 2. Insert synthetic baseline records
    # ---------------------------------------

    with Session(engine) as session:

        user = User(
            email="precision-test@example.invalid",
            role="student"
        )

        session.add(user)
        session.flush()

        batch = DataImport(
            filename="synthetic-precision-test.csv",
            uploaded_by=user.id,
            status="staged",
            rows=[],
            errors=[]
        )

        session.add(batch)
        session.flush()

        source = AdmissionSource(
            import_id=batch.id,
            exam="KCET",
            year=2025,
            round="1",
            quota="GENERAL",
            status="staged",
            is_current=False,
            upload_sha256="0" * 64
        )

        session.add(source)
        session.flush()

        existing = AdmissionCutoff(
            source_id=source.id,
            college_code="TEST_ONLY",
            college="Synthetic test institution",
            branch_code="TEST_BRANCH",
            branch="Synthetic test programme",
            category="TEST_BASELINE",
            closing_rank=Decimal("1234.5")
        )

        prediction = Prediction(
            user_id=user.id,
            exam="KCET",
            rank=1234,
            category="GM",
            interests=[]
        )

        session.add_all([
            existing,
            prediction
        ])

        session.flush()

        source_id = source.id
        existing_id = existing.id
        prediction_id = prediction.id

        session.commit()

    print("SYNTHETIC_BASELINE_INSERT: PASS")

    # ---------------------------------------
    # 3. Apply rank precision migration
    # ---------------------------------------

    command.upgrade(cfg, EXPECTED_NEW)

    engine.dispose()

    with engine.connect() as connection:

        assert revision(connection) == [EXPECTED_NEW]

        after = column_inventory(connection)

        new_type = check_precision(
            after, 14, 6
        )

    print("MIGRATED_REVISION:", EXPECTED_NEW)
    print("MIGRATED_RANK_TYPE:", json.dumps(new_type))

    with Session(engine) as session:

        preserved = session.get(
            AdmissionCutoff, existing_id
        )

        assert preserved is not None

        assert preserved.closing_rank == (
            Decimal("1234.500000")
        )

        assert session.get(
            Prediction, prediction_id
        ).rank == 1234

    print("EXISTING_RECORD_PRESERVATION: PASS")

    # ---------------------------------------
    # 4. Exact PostgreSQL + ORM persistence
    # ---------------------------------------

    values = [
        "1",
        "1.000001",
        "3571.12345",
        "3571.123456",
        "99999.999999",
        "123456.12345",
        "4999999.999999",
        "5000000"
    ]

    expected = {}

    with Session(engine) as session:

        for index, value in enumerate(values):

            record = AdmissionCutoff(
                source_id=source_id,
                college_code="TEST_ONLY",
                college="Synthetic test institution",
                branch_code="TEST_BRANCH",
                branch="Synthetic test programme",
                category=f"PRECISION_{index}",
                closing_rank=Decimal(value)
            )

            session.add(record)
            session.flush()

            expected[record.id] = Decimal(value)

        session.commit()

    with Session(engine) as session:

        for record_id, value in expected.items():

            record = session.get(
                AdmissionCutoff,
                record_id
            )

            actual = record.closing_rank

            assert isinstance(actual, Decimal)
            assert actual == value

            assert actual.as_tuple().exponent == -6

            print(
                "ORM_ROUNDTRIP:",
                str(value),
                "=>",
                str(actual),
                "| PASS"
            )

    with engine.connect() as connection:

        for record_id, value in expected.items():

            actual = connection.scalar(
                text("""
                    SELECT closing_rank
                    FROM admission_cutoffs
                    WHERE id = :id
                """),
                {"id": record_id}
            )

            assert isinstance(actual, Decimal)
            assert actual == value

    print("EXACT_ORM_CASES:", len(expected))
    print("EXACT_SQL_CASES:", len(expected))

    # ---------------------------------------
    # 5. Existing ingestion validation
    # ---------------------------------------

    def parse_rank(exam, rank):

        buffer = io.StringIO()

        fields = [
            "exam", "year", "round",
            "college_code", "college",
            "branch_code", "branch",
            "category", "closing_rank"
        ]

        writer = csv.DictWriter(
            buffer,
            fieldnames=fields
        )

        writer.writeheader()

        writer.writerow({
            "exam": exam,
            "year": 2026,
            "round": "1",
            "college_code": "TEST_ONLY",
            "college": "Synthetic institution",
            "branch_code": "TEST_BRANCH",
            "branch": "Synthetic programme",
            "category": "GM",
            "closing_rank": rank
        })

        return _parse_csv_xlsx(
            "synthetic.csv",
            buffer.getvalue().encode()
        )

    for value in values:

        rows, errors = parse_rank(
            "KCET", value
        )

        assert not errors, errors
        assert len(rows) == 1

        assert Decimal(
            rows[0]["closing_rank"]
        ) == Decimal(value)

    invalid = [
        ("KCET", "1.1234567"),
        ("KCET", "0"),
        ("KCET", "-5"),
        ("KCET", "NaN"),
        ("KCET", "Infinity"),
        ("KCET", "5000000.000001"),
        ("COMEDK", "1234.5")
    ]

    for exam, value in invalid:

        rows, errors = parse_rank(
            exam, value
        )

        assert not rows
        assert errors

    rows, errors = parse_rank(
        "COMEDK", "1234"
    )

    assert len(rows) == 1
    assert not errors

    print("INGESTION_VALIDATION: PASS")
    print("INVALID_RANKS_REJECTED:", len(invalid))

    # PostgreSQL NUMERIC can round excess scale
    # if application validation is bypassed.

    with engine.connect() as connection:

        rounded = connection.scalar(
            text("""
                SELECT CAST(
                    1.1234567 AS NUMERIC(14,6)
                )
            """)
        )

        assert rounded == Decimal("1.123457")

    print("DIRECT_SQL_EXCESS_SCALE_ROUNDING: PRESENT")
    print("INGESTION_PRECISION_GUARD: REQUIRED")

    # ---------------------------------------
    # 6. Student-rank compatibility
    # ---------------------------------------

    student_column = column(
        after, "predictions", "rank"
    )

    legacy_column = column(
        after, "cutoffs", "closing_rank"
    )

    draft = DraftInput(
        exam="KCET",
        rank=1234,
        category="GM"
    )

    assert draft.rank == 1234

    accepts_fractional = True

    try:

        draft = DraftInput(
            exam="KCET",
            rank="3571.123456",
            category="GM"
        )

    except ValidationError:

        accepts_fractional = False

    student_ready = (
        accepts_fractional
        and student_column["data_type"] == "numeric"
        and (student_column["numeric_scale"] or 0) >= 6
    )

    print("STUDENT_RANK_COLUMN:", json.dumps(
        student_column
    ))

    print("LEGACY_CUTOFF_COLUMN:", json.dumps(
        legacy_column
    ))

    print("STUDENT_API_ACCEPTS_FRACTIONAL_RANK:", (
        accepts_fractional
    ))

    print("STUDENT_DECIMAL_RANK_READY:", (
        "YES" if student_ready else "NO"
    ))

    print("\n========== ISOLATED POSTGRESQL SUMMARY ==========")

    print("MIGRATION_0006: PASS")
    print("EXISTING_RECORD_PRESERVATION: PASS")
    print("POSTGRESQL_DECIMAL_PERSISTENCE: PASS")
    print("SQLALCHEMY_DECIMAL_PERSISTENCE: PASS")
    print("COMEDK_INTEGER_VALIDATION: PASS")
    print("KCET_SIX_DECIMAL_VALIDATION: PASS")

    print("RANK_COLUMNS:", json.dumps(after))

    print("LIVE_DATABASE_MIGRATION: NO")
    print("LIVE_DATABASE_WRITES: NONE")
    print("PUBLICATION: NONE")

    print("ISOLATED_POSTGRESQL_TEST: PASS")

    engine.dispose()


def live_readonly_audit():

    from dotenv import dotenv_values

    # Read configuration without exposing
    # credentials or initializing the application.

    config = dotenv_values(
        "/tmp/eduguide-readonly.env"
    )

    raw = config.get("DATABASE_URL")

    if not raw:

        print("SUPABASE_AUDIT: SKIPPED_DATABASE_URL_MISSING")
        return 2

    url = make_url(raw)

    host = (url.host or "").lower()

    if not (
        host.endswith(".supabase.co")
        or host.endswith(".pooler.supabase.com")
    ):

        print("SUPABASE_AUDIT: SKIPPED_NON_SUPABASE_TARGET")
        return 2

    if url.get_backend_name() != "postgresql":

        print("SUPABASE_AUDIT: UNSUPPORTED_DRIVER")
        return 2

    url = url.set(
        drivername="postgresql+psycopg"
    )

    if "sslmode" not in url.query:

        url = url.update_query_dict({
            "sslmode": "require"
        })

    engine = None

    try:

        engine = create_engine(
            url,
            connect_args={
                "connect_timeout": 10
            }
        )

        with engine.connect() as connection:

            connection.execute(
                text("SET TRANSACTION READ ONLY")
            )

            connection.execute(
                text("SET LOCAL statement_timeout = '15000'")
            )

            read_only = connection.scalar(
                text("SHOW transaction_read_only")
            )

            assert read_only == "on"

            revisions = revision(connection)
            columns = column_inventory(connection)

            cutoff = column(
                columns,
                "admission_cutoffs",
                "closing_rank"
            )

            student = column(
                columns,
                "predictions",
                "rank"
            )

            print("SUPABASE_TARGET: CONFIGURED")
            print("TRANSACTION_READ_ONLY: PASS")
            print("LIVE_ALEMBIC_REVISIONS:", json.dumps(
                revisions
            ))

            print("LIVE_ADMISSION_RANK_COLUMN:", json.dumps(
                cutoff
            ))

            print("LIVE_STUDENT_RANK_COLUMN:", json.dumps(
                student
            ))

            print("LIVE_RANK_COLUMNS:", json.dumps(
                columns
            ))

            connection.rollback()

        print("SUPABASE_AUDIT: PASS")
        print("LIVE_DATABASE_MIGRATION: NO")
        print("LIVE_DATABASE_WRITES: NONE")

        return 0

    except Exception as error:

        # Avoid printing connection strings,
        # credentials or full driver exceptions.

        print("SUPABASE_AUDIT: NOT_COMPLETED")
        print("ERROR_TYPE:", type(error).__name__)

        original = getattr(error, "orig", None)

        state = getattr(original, "sqlstate", None)

        if state:
            print("SQLSTATE:", state)

        return 2

    finally:

        if engine is not None:
            engine.dispose()


if MODE == "isolated":

    isolated_test()

elif MODE == "live-readonly":

    sys.exit(live_readonly_audit())

else:

    raise RuntimeError("Unsupported test mode")
