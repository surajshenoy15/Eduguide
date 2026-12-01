import os
import json

from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import text, select
from sqlalchemy.engine import make_url

from alembic.config import Config
from alembic import command

from fastapi.testclient import TestClient

url = make_url(os.environ["DATABASE_URL"])

assert url.host == "eduguide-student-db"
assert url.database == "student_rank_test"
assert url.username == "rank_test"

from app.core.config import get_settings

assert make_url(get_settings().database_url) == url

from app.core.database import engine, SessionLocal
from app.core.models import (
    User,
    Prediction,
    DataImport,
    AdmissionSource,
    AdmissionCutoff
)

from app.core.ranks import (
    rank_text, formatted_rank
)

from app.features.predictions.service import generate_result

from app.features.chat.service import metadata

from app.features.admin.routes import parse_data

from app.core.security import current_user
from app.main import app

cfg = Config("/app/alembic.ini")

with engine.connect() as conn:

    assert conn.scalar(
        text("SELECT current_database()")
    ) == "student_rank_test"

    assert conn.scalar(
        text("SELECT to_regclass('public.alembic_version')")
    ) is None

command.upgrade(cfg, "0006_rank_precision")

# Existing integer prediction before migration.

with SessionLocal() as db:

    user = User(
        email="student-rank-test@example.invalid",
        role="student"
    )

    db.add(user)
    db.flush()

    old = Prediction(
        user_id=user.id,
        exam="KCET",
        rank=1234,
        category="GM",
        interests=[]
    )

    db.add(old)
    db.flush()

    user_id = user.id
    old_id = old.id

    db.commit()

command.upgrade(cfg, "0007_student_rank_precision")

with engine.connect() as conn:

    revision = conn.scalar(
        text("SELECT version_num FROM alembic_version")
    )

    assert revision == "0007_student_rank_precision"

    column = conn.execute(
        text("""
            SELECT data_type,
                   numeric_precision,
                   numeric_scale
            FROM information_schema.columns
            WHERE table_schema='public'
              AND table_name='predictions'
              AND column_name='rank'
        """)
    ).one()

    assert tuple(column) == ("numeric", 14, 6)

with SessionLocal() as db:

    assert db.get(Prediction, old_id).rank == Decimal("1234")

print("MIGRATION_0007: PASS")
print("EXISTING_STUDENT_RANK_PRESERVATION: PASS")

# Avoid bootstrap and production authentication.
# All writes are limited to disposable PostgreSQL.

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id=user_id,
    role="student"
)

client = TestClient(app)

path = "/api/v1/predictions/draft"

base = {
    "exam": "KCET",
    "category": "GM"
}

valid = [
    ("KCET", "1"),
    ("KCET", "1.000001"),
    ("KCET", "3571.12345"),
    ("KCET", "3571.123456"),
    ("KCET", "4999999.999999"),
    ("KCET", "5000000"),
    ("KCET", 1234),
    ("COMEDK", 1234),
    ("COMEDK", "1234")
]

created = {}

for exam, rank in valid:

    response = client.post(
        path,
        json={
            **base,
            "exam": exam,
            "rank": rank
        }
    )

    assert response.status_code == 201, response.text

    prediction_id = response.json()["id"]

    with SessionLocal() as db:

        saved = db.get(Prediction, prediction_id)

        assert isinstance(saved.rank, Decimal)

        assert saved.rank == Decimal(str(rank))

    created[prediction_id] = rank_text(rank)

    print("DRAFT_ROUNDTRIP:", exam, rank, "| PASS")

invalid = [
    ("KCET", "0"),
    ("KCET", "-1"),
    ("KCET", "1.1234567"),
    ("KCET", "5000000.000001"),
    ("KCET", "NaN"),
    ("KCET", "Infinity"),
    ("KCET", "1e3"),
    ("KCET", True),
    ("KCET", 3571.123456),
    ("KCET", ""),
    ("COMEDK", "1234.5"),
    ("COMEDK", 1234.5)
]

for exam, rank in invalid:

    response = client.post(
        path,
        json={
            **base,
            "exam": exam,
            "rank": rank
        }
    )

    assert response.status_code == 422, (
        exam, rank, response.text
    )

response = client.get("/api/v1/predictions")

assert response.status_code == 200, response.text

history = {
    row["id"]: row["rank"]
    for row in response.json()
}

for prediction_id, expected in created.items():

    assert history[prediction_id] == expected

print("VALID_DRAFT_CASES:", len(valid))
print("INVALID_DRAFT_CASES:", len(invalid))
print("STUDENT_HISTORY_SERIALIZATION: PASS")

# Synthetic source for numerical boundary testing.
# This is not an official dataset or production publication.

with SessionLocal() as db:

    batch = DataImport(
        filename="synthetic-test-only.csv",
        uploaded_by=user_id,
        status="published",
        rows=[],
        errors=[]
    )

    db.add(batch)
    db.flush()

    source = AdmissionSource(
        import_id=batch.id,
        exam="KCET",
        year=2026,
        round="1",
        quota="GENERAL",
        status="published",
        is_current=True,
        upload_sha256="0" * 64
    )

    db.add(source)
    db.flush()

    cutoff = AdmissionCutoff(
        source_id=source.id,
        college_code="TEST_ONLY",
        college="Synthetic Precision Test",
        branch_code="CSE",
        branch="Computer Science",
        category="GM",
        closing_rank=Decimal("100.123456")
    )

    db.add(cutoff)
    db.commit()

boundary_cases = [
    ("100.123455", "historically_within"),
    ("100.123456", "historically_within"),
    ("100.123457", "near_historical_cutoff"),
    ("115.141974", "near_historical_cutoff"),
    ("115.141975", "historically_above")
]

with SessionLocal() as db:

    for rank, expected in boundary_cases:

        prediction = SimpleNamespace(
            exam="KCET",
            rank=Decimal(rank),
            category="GM",
            interests=[]
        )

        result = generate_result(db, prediction)

        item = result["recommendations"][0]

        assert item["college_code"] == "TEST_ONLY"
        assert item["closing_rank"] == "100.123456"
        assert item["fit"] == expected

        assert item["history"][0]["closing_rank"] == (
            "100.123456"
        )

        json.dumps(result)

        print("EXACT_BOUNDARY:", rank, expected, "| PASS")

    # Create test-only paid snapshots without payment calls.

    prediction = Prediction(
        user_id=user_id,
        exam="KCET",
        rank=Decimal("100.123456"),
        category="GM",
        interests=[],
        status="paid"
    )

    prediction.result = generate_result(db, prediction)

    db.add(prediction)
    db.flush()

    paid_id = prediction.id

    assert metadata(prediction)["rank"] == "100.123456"

    json.dumps(metadata(prediction))

    # Confirm old snapshots with numeric cutoff values still work.

    legacy_result = json.loads(
        json.dumps(prediction.result)
    )

    legacy_result["recommendations"][0]["closing_rank"] = 100

    old = db.get(Prediction, old_id)

    old.status = "paid"
    old.result = legacy_result

    db.commit()

response = client.get(
    "/api/v1/predictions/" + paid_id
)

assert response.status_code == 200, response.text
assert response.json()["rank"] == "100.123456"

assert response.json()["result"]["recommendations"][0][
    "closing_rank"
] == "100.123456"

for prediction_id in (paid_id, old_id):

    response = client.get(
        "/api/v1/reports/" + prediction_id + "/pdf"
    )

    assert response.status_code == 200, response.text

    assert response.content.startswith(b"%PDF")

assert formatted_rank("3571.123456") == "3,571.123456"

print("EXACT_RECOMMENDATION_BOUNDARIES: PASS")
print("JSON_SNAPSHOT_SERIALIZATION: PASS")
print("CHAT_CONTEXT_PRECISION: PASS")
print("PAID_REPORT_DETAIL: PASS")
print("NEW_AND_LEGACY_PDF_COMPATIBILITY: PASS")

# Legacy import must reject fractional values.

header = (
    "exam,year,round,college_code,college,"
    "branch_code,branch,category,closing_rank\n"
)

for value in ("100.123456", "NaN", "Infinity"):

    raw = (
        header
        + "KCET,2026,1,TEST,Test,CSE,Test,GM,"
        + value + "\n"
    ).encode()

    rows, errors = parse_data("test.csv", raw)

    assert not rows
    assert errors

print("LEGACY_IMPORT_TRUNCATION_PREVENTION: PASS")

app.dependency_overrides.clear()

print("\n========== STUDENT RANK SUMMARY ==========")
print("MIGRATION_0007: PASS")
print("STUDENT_DECIMAL_PERSISTENCE: PASS")
print("KCET_DECIMAL_REQUESTS: PASS")
print("COMEDK_INTEGER_GUARD: PASS")
print("EXACT_RECOMMENDATION_ARITHMETIC: PASS")
print("REPORT_COMPATIBILITY: PASS")
print("LIVE_DATABASE_MIGRATION: NO")
print("LIVE_DATABASE_WRITES: NONE")
print("PUBLICATION: NONE")
print("STUDENT_RANK_BACKEND: PASS")

engine.dispose()
