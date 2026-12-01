
import os
import json

from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import text, inspect
from sqlalchemy.engine import make_url
from alembic.config import Config
from alembic import command

from fastapi.testclient import TestClient

url = make_url(os.environ["DATABASE_URL"])

assert url.host == "eduguide-scope-db"
assert url.database == "student_scope_test"
assert url.username == "scope_test"

from app.core.config import get_settings
from app.core.database import engine, SessionLocal
from app.core.models import (
    User, Prediction, DataImport,
    AdmissionSource, AdmissionCutoff
)
from app.core.security import current_user
from app.features.predictions.service import generate_result
from app.features.predictions.shortlist import view_result
from app.features.predictions.scoped_engine import scoped_coverage
from app.main import app

assert get_settings().demo
assert make_url(get_settings().database_url) == url

cfg = Config("/app/alembic.ini")

with engine.connect() as conn:
    assert conn.scalar(
        text("SELECT current_database()")
    ) == "student_scope_test"

    assert conn.scalar(
        text("SELECT to_regclass('public.alembic_version')")
    ) is None

command.upgrade(cfg, "0001_initial")

with engine.connect() as conn:

    inspector = inspect(conn)

    assert set(inspector.get_table_names()) == {
        "alembic_version",
        "users",
        "data_imports",
        "predictions",
        "payments",
        "cutoffs",
        "trends",
        "audit_logs"
    }

    columns = {
        col["name"]: col
        for col in inspector.get_columns("predictions")
    }

    assert str(columns["rank"]["type"]) == "INTEGER"

    assert not {
        "evidence_year", "round_no", "quota"
    }.intersection(columns)

    assert set(columns) == {
        "id", "user_id", "exam", "rank",
        "category", "interests", "location",
        "budget", "status", "result", "created_at"
    }

    user_indexes = inspector.get_indexes("users")
    payment_indexes = inspector.get_indexes("payments")

    assert any(
        x["unique"] and x["column_names"] == ["email"]
        for x in user_indexes
    )

    assert any(
        x["unique"] and x["column_names"] == ["order_id"]
        for x in payment_indexes
    )

    assert {
        tuple(x["constrained_columns"])
        for x in inspector.get_foreign_keys("payments")
    } == {("user_id",), ("prediction_id",)}

    assert any(
        x["name"] == "uq_cutoff_record"
        for x in inspector.get_unique_constraints("cutoffs")
    )

print("FROZEN_INITIAL_SCHEMA: PASS")
print("BASELINE_INDEXES_AND_CONSTRAINTS: PASS")

command.upgrade(cfg, "0007_student_rank_precision")

with engine.connect() as conn:

    columns = {
        col["name"]: col
        for col in inspect(conn).get_columns("predictions")
    }

    assert str(columns["rank"]["type"]) == "NUMERIC(14, 6)"

    assert not {
        "evidence_year", "round_no", "quota"
    }.intersection(columns)

    assert conn.scalar(
        text("SELECT version_num FROM alembic_version")
    ) == "0007_student_rank_precision"

print("REVISION_0007_HISTORICAL_SCHEMA: PASS")
print("FUTURE_COLUMNS_ABSENT_BEFORE_0008: PASS")

with SessionLocal() as db:

    user = User(
        email="scope-test@example.invalid",
        role="student"
    )
    db.add(user)
    db.flush()

    # Insert an old-style record before adding new columns.
    old_id = "legacy-test-prediction"

    db.execute(text("""
        INSERT INTO predictions
        (id,user_id,exam,rank,category,interests,location,budget,status,created_at)
        VALUES
        (:id,:user_id,'KCET',1234,'GM','[]','Any','Any','awaiting_payment',CURRENT_TIMESTAMP)
    """), {"id": old_id, "user_id": user.id})

    user_id = user.id
    db.commit()

command.upgrade(
    Config("/app/alembic.ini"),
    "0008_student_admission_scope"
)

with engine.connect() as conn:

    columns = {
        col["name"]: col
        for col in inspect(conn).get_columns("predictions")
    }

    for name, expected in (
        ("evidence_year", "INTEGER"),
        ("round_no", "INTEGER"),
        ("quota", "VARCHAR(30)")
    ):

        assert name in columns
        assert str(columns[name]["type"]) == expected
        assert columns[name]["nullable"] is True

    assert conn.scalar(
        text("SELECT version_num FROM alembic_version")
    ) == "0008_student_admission_scope"

print("MIGRATION_0008_COLUMN_TYPES: PASS")

with SessionLocal() as db:
    old = db.get(Prediction, old_id)
    assert old.rank == Decimal("1234")
    assert old.evidence_year is None
    assert old.round_no is None
    assert old.quota is None

print("MIGRATION_0008: PASS")
print("LEGACY_PREDICTION_PRESERVATION: PASS")


def seed(db, exam, year, rnd, quota, category, rank, code):

    batch = DataImport(
        filename="synthetic-scope-test.csv",
        uploaded_by=user_id,
        status="published",
        rows=[],
        errors=[]
    )
    db.add(batch)
    db.flush()

    source = AdmissionSource(
        import_id=batch.id,
        exam=exam, year=year, round=str(rnd),
        quota=quota, status="published", is_current=True,
        upload_sha256="0"*64
    )
    db.add(source)
    db.flush()

    db.add(AdmissionCutoff(
        source_id=source.id,
        college_code=code,
        college="Synthetic test institution "+code,
        branch_code="CSE",
        branch="Computer Science and Engineering",
        category=category,
        closing_rank=Decimal(rank)
    ))


with SessionLocal() as db:

    seed(db,"KCET",2025,1,"GENERAL","GM","100.123456","GENERAL")
    seed(db,"KCET",2025,1,"HK","GMH","200.123456","HK")
    seed(db,"KCET",2025,2,"GENERAL","GM","300","ROUND2")
    seed(db,"KCET",2024,1,"GENERAL","GM","400","YEAR2024")
    seed(db,"KCET",2026,1,"GENERAL","S1G","500","NEWCATEGORY")
    seed(db,"COMEDK",2026,4,"GENERAL","GM","600","COMEDK4")

    db.commit()

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id=user_id, role="student"
)

client = TestClient(app)

base = {
    "exam": "KCET",
    "rank": "100.123456",
    "category": "GM",
    "evidence_year": 2025,
    "round_no": 1,
    "quota": "GENERAL",
    "interests": ["Software Development"]
}

cases = [
    ({}, "GENERAL"),
    ({"quota":"HK","category":"GMH"}, "HK"),
    ({"round_no":2}, "ROUND2"),
    ({"evidence_year":2024}, "YEAR2024"),
    ({"evidence_year":2026,"category":"S1G"}, "NEWCATEGORY"),
    ({
        "exam":"COMEDK","rank":"600",
        "evidence_year":2026,"round_no":4
    }, "COMEDK4")
]

for changes, code in cases:

    payload = {**base, **changes}

    response = client.post(
        "/api/v1/predictions/coverage", json=payload
    )

    assert response.status_code == 200, response.text
    assert response.json()["can_continue"]
    assert response.json()["matching_programmes"] == 1

    response = client.post(
        "/api/v1/predictions/draft", json=payload
    )

    assert response.status_code == 201, response.text

    prediction_id = response.json()["id"]

    with SessionLocal() as db:

        p = db.get(Prediction, prediction_id)

        assert p.evidence_year == payload["evidence_year"]
        assert p.round_no == payload["round_no"]
        assert p.quota == payload["quota"]

        result = generate_result(db,p)

        assert result["is_demo"] is True
        assert result["matching_programmes"] == 1

        item = result["recommendations"][0]

        assert item["college_code"] == code
        assert item["category"] == payload["category"]
        assert item["quota"] == payload["quota"]
        assert item["year"] == payload["evidence_year"]
        assert item["round"] == str(payload["round_no"])
        assert item["official_course_code"] is None
        assert item["admission_probability"] is None

        if code == "GENERAL":
            assert item["closing_rank"] == "100.123456"
            assert item["fit"] == "historically_within"
            assert item["interest_score"] > 0

        json.dumps(result)

        p.result = result
        viewed = view_result(p)

        assert viewed["recommendations"][0]["programme_id"] == (
            item["internal_programme_id"]
        )

    print("EXACT_SCOPE_CASE:", code, "| PASS")


invalid = [
    {"quota":"HK","category":"GM"},
    {"quota":"GENERAL","category":"GMH"},
    {"evidence_year":2026,"category":"SCG"},
    {"evidence_year":2025,"category":"S1G"},
    {"round_no":4},
    {"evidence_year":2027},
    {"round_no":None},
    {"exam":"COMEDK","rank":"100","quota":"HK","category":"GMH"},
    {"exam":"COMEDK","rank":"100","round_no":4}
]

for overrides in invalid:

    response = client.post(
        "/api/v1/predictions/draft",
        json={**base, **overrides}
    )

    assert response.status_code == 422, response.text

print("VALID_SCOPED_CASES:", len(cases))
print("INVALID_SCOPED_CASES:", len(invalid))


missing = [
    {"round_no":3},
    {"category":"2AG"},
    {"evidence_year":2022},
    {"evidence_year":2026,"round_no":3}
]

for overrides in missing:

    response = client.post(
        "/api/v1/predictions/coverage",
        json={**base, **overrides}
    )

    assert response.status_code == 200
    assert response.json()["matching_programmes"] == 0
    assert not response.json()["can_continue"]

print("MISSING_COVERAGE_NO_FALLBACK: PASS")

# Confirm that checkout stops before a payment is created.

payload = {**base, "round_no":3}

response = client.post(
    "/api/v1/predictions/draft", json=payload
)

assert response.status_code == 201

response = client.post(
    "/api/v1/payments/create-order",
    json={"prediction_id": response.json()["id"]}
)

assert response.status_code == 409, response.text
assert "coverage" in response.json()["detail"]

with engine.connect() as conn:

    assert conn.scalar(
        text("SELECT count(*) FROM payments")
    ) == 0

print("EMPTY_COVERAGE_PAYMENT_BLOCK: PASS")

# Simulated production environment: no live DB or provider.

settings = get_settings()
settings.environment = "production"

response = client.post(
    "/api/v1/predictions/coverage", json=base
)

assert response.status_code == 200
assert response.json()["coverage_status"] == "PRODUCTION_RELEASE_BLOCKED"
assert not response.json()["can_continue"]

settings.environment = "demo"

print("PRODUCTION_PREFLIGHT_BLOCK: PASS")
print("EXACT_DECIMAL_RESULT: PASS")
print("INTEREST_RELEVANCE: PASS")
print("PROGRAMME_IDENTITY_IN_RESULT: PASS")
print("LIVE_DATABASE_MIGRATION: NO")
print("PAYMENT_PROVIDER_CALLS: NONE")
print("STUDENT_SCOPED_ENGINE: PASS")

app.dependency_overrides.clear()
engine.dispose()
