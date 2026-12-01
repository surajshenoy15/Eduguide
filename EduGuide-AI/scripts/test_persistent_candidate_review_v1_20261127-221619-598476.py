import os
import gzip
import json
import hashlib

from pathlib import Path
from types import SimpleNamespace
from collections import Counter

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings
from app.core.database import engine, get_db
from app.core.models import CandidateAdmissionSource, AuditLog
from app.core.security import current_user

from app.features.career.branch_discovery import classify_branch
from app.features.predictions.candidate_preview import (
    REQUIRED_REVIEW_CHECKS
)

from app.main import app

url = make_url(os.environ["DATABASE_URL"])

assert url.host == "eduguide-candidate-db"
assert url.database == "candidate_admission_test"
assert url.username == "candidate_test"
assert get_settings().demo

# Confirm persistent database inventory after restart.

with engine.connect() as conn:

    assert conn.scalar(text(
        "SELECT current_database()"
    )) == "candidate_admission_test"

    assert conn.scalar(text(
        "SELECT version_num FROM alembic_version"
    )) == "0009_candidate_admission"

    assert conn.scalar(text(
        "SELECT count(*) FROM candidate_admission_sources"
    )) == 44

    assert conn.scalar(text(
        "SELECT count(*) FROM candidate_admission_records"
    )) == 261778

    assert conn.scalar(text("""
        SELECT count(*) FROM candidate_admission_records
        WHERE closing_rank <> trunc(closing_rank)
    """)) == 3175

    for table in (
        "admission_sources", "admission_cutoffs",
        "payments", "predictions", "audit_logs"
    ):

        assert conn.scalar(
            text("SELECT count(*) FROM " + table)
        ) == 0

print("PERSISTENT_DATABASE_RESTART: PASS")

# Test improved academic classification.

directory = Path("/identity")
registry_path = directory / "programme-registry.json.gz"

summary = json.loads(
    (directory / "identity-registry-summary.json").read_text(
        encoding="utf-8-sig"
    )
)

assert hashlib.sha256(
    registry_path.read_bytes()
).hexdigest() == summary["registry_sha256"]

with gzip.open(
    registry_path, "rt", encoding="utf-8"
) as handle:
    registry = json.load(handle)

counts = Counter()
records = Counter()

for item in registry["programmes"]:

    family = classify_branch(
        item["identity"]["branch"]
    ) or "UNCLASSIFIED"

    counts[family] += 1
    records[family] += item["records"]

assert sum(counts.values()) == 12851
assert sum(records.values()) == 261778

classified = 12851 - counts["UNCLASSIFIED"]

assert classified > 9864

assert classify_branch("Computers") == "COMPUTING"
assert classify_branch("Civil") == "INFRASTRUCTURE"
assert classify_branch("Info.Science") == "COMPUTING"
assert classify_branch("Comp. Sc. Engg- Data Sc.") == "AI_DATA"
assert classify_branch("Artificial Intel, Data Sc") == "AI_DATA"

print("CLASSIFIED_PROGRAMMES:", classified)
print("UNCLASSIFIED_PROGRAMMES:", counts["UNCLASSIFIED"])
print("CLASSIFIED_CUTOFF_RECORDS:", 261778-records["UNCLASSIFIED"])
print("ACADEMIC_ALIAS_TESTS: PASS")

# Test real staging queue without writing review records.

client = TestClient(app)

queue = "/api/v1/admin/admissions/candidate-sources"

os.environ["EDUGUIDE_ENABLE_CANDIDATE_PREVIEW"] = "1"

assert client.get(queue).status_code == 401

def role(name):

    app.dependency_overrides[current_user] = (
        lambda: SimpleNamespace(
            id="synthetic-" + name,
            role=name
        )
    )

role("student")

assert client.get(queue).status_code == 403

role("data_admin")

response = client.get(queue)

assert response.status_code == 200, response.text

payload = response.json()

assert payload["dataset_count"] == 44
assert payload["approved_records"] == 0

assert all(
    item["review_status"] == "PENDING_REVIEW"
    for item in payload["datasets"]
)

assert sum(
    item["expected_records"]
    for item in payload["datasets"]
) == 261778

print("REAL_SOURCE_REVIEW_QUEUE: PASS")

# Confirm candidate recommendation still works.

response = client.post(
    "/api/v1/admin/admissions/candidate-preview",
    json={
        "exam": "KCET",
        "rank": "10000",
        "category": "GM",
        "evidence_year": 2025,
        "round_no": 1,
        "quota": "GENERAL",
        "interests": ["Software Development"],
        "acknowledge_candidate": True
    }
)

assert response.status_code == 200, response.text
assert response.json()["recommendations"]
assert response.json()["payment_allowed"] is False

print("REAL_CANDIDATE_RECOMMENDATION: PASS")

# ==========================================
# Test review submissions in separate
# in-memory SQLite. No fictitious reviews
# are written to the real staging database.
# ==========================================

test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)

CandidateAdmissionSource.__table__.create(test_engine)
AuditLog.__table__.create(test_engine)

TestSession = sessionmaker(bind=test_engine)

fixture_slot = "SYNTHETIC-REVIEW-TEST"

fixture_url = "https://www.comedk.org/test-fixture.pdf"

with TestSession() as db:

    db.add(CandidateAdmissionSource(
        slot=fixture_slot,
        exam="COMEDK",
        year=2025,
        round_no=1,
        quota="GENERAL",
        csv_sha256="a"*64,
        document_stage="SYNTHETIC_TEST",
        manifest_data={
            "expected_records": 5,
            "official_url_candidates": [fixture_url],
            "pdf_sha256_candidates": ["b"*64],
            "pdf_paths": ["synthetic-test.pdf"],
            "blockers": ["TEST_ONLY"]
        }
    ))

    db.commit()


def temporary_db():

    with TestSession() as db:
        yield db


app.dependency_overrides[get_db] = temporary_db

review = queue + "/" + fixture_slot + "/review"

base = {
    "csv_sha256": "a"*64,
    "verdict": "READY_FOR_RELEASE_REVIEW",
    "notes": "Synthetic review submission used only for API validation.",
    "official_url": fixture_url,
    "document_sha256": "b"*64,
    "publication_date": "2025-08-01",
    "reviewed_records": 5,
    "checks": {
        key: True for key in REQUIRED_REVIEW_CHECKS
    }
}

role("data_admin")

assert client.post(
    review, json=base
).status_code == 403

role("super_admin")

invalid = [
    ({"csv_sha256": "c"*64}, 409),
    ({"checks": {}}, 422),
    ({"official_url": "https://example.invalid/test"}, 422),
    ({"document_sha256": "c"*64}, 422),
    ({"publication_date": "2099-01-01"}, 422),
    ({"reviewed_records": 4}, 422)
]

for overrides, status in invalid:

    response = client.post(
        review, json={**base, **overrides}
    )

    assert response.status_code == status, response.text

with TestSession() as db:

    assert db.scalar(
        text("SELECT count(*) FROM audit_logs")
    ) == 0

response = client.post(
    review,
    json={
        "csv_sha256": "a"*64,
        "verdict": "NEEDS_CORRECTION",
        "notes": "Synthetic test: additional source review required."
    }
)

assert response.status_code == 201, response.text

response = client.post(review, json=base)

assert response.status_code == 201, response.text

assert response.json()["production_approved"] is False
assert response.json()["publication_authorized"] is False

response = client.get(
    queue + "/" + fixture_slot
)

assert response.status_code == 200, response.text

assert len(
    response.json()["review_history"]
) == 2

with TestSession() as db:

    assert db.scalar(text(
        "SELECT count(*) FROM audit_logs"
    )) == 2

print("INVALID_REVIEW_CASES:", len(invalid))
print("SUPER_ADMIN_REVIEW_AUTHORIZATION: PASS")
print("REVIEW_CHECKSUM_BINDING: PASS")
print("REVIEW_HISTORY_PRESERVATION: PASS")
print("REVIEW_CANNOT_PUBLISH: PASS")

app.dependency_overrides.clear()

settings = get_settings()

role("super_admin")

settings.environment = "production"

try:

    assert client.get(queue).status_code == 404

finally:

    settings.environment = "demo"

app.dependency_overrides.clear()

with engine.connect() as conn:

    assert conn.scalar(text(
        "SELECT count(*) FROM audit_logs"
    )) == 0

print("REAL_STAGING_REVIEW_WRITES: 0")
print("PRODUCTION_REVIEW_DISABLED: PASS")
print("PERSISTENT_CANDIDATE_REVIEW: PASS")

test_engine.dispose()
engine.dispose()
