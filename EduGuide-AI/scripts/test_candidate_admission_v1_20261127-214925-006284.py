import os
import json
import gzip
import hashlib
import time

from decimal import Decimal
from pathlib import Path
from collections import Counter
from types import SimpleNamespace

from sqlalchemy import text, select
from sqlalchemy.engine import make_url
from psycopg.types.json import Json

from alembic.config import Config
from alembic import command
from fastapi.testclient import TestClient

url = make_url(os.environ["DATABASE_URL"])

assert url.host == "eduguide-candidate-db"
assert url.database == "candidate_admission_test"
assert url.username == "candidate_test"

from app.core.config import get_settings
from app.core.database import engine, SessionLocal
from app.core.security import current_user
from app.core.admission_scope import allowed_categories
from app.core.models import (
    CandidateAdmissionSource, CandidateAdmissionRecord
)
from app.core.programme_identity import internal_programme_identity
from app.main import app

settings = get_settings()

assert settings.demo
assert make_url(settings.database_url) == url

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

identity_dir = Path("/identity")
review_dir = Path("/review")

summary = load(
    identity_dir / "identity-registry-summary.json"
)

registry_path = identity_dir / "programme-registry.json.gz"
references_path = identity_dir / "candidate-programme-references.jsonl.gz"
manifest_path = review_dir / "source-review-manifest.json"

assert sha(registry_path) == summary["registry_sha256"]
assert sha(references_path) == summary["references_sha256"]

assert sha(manifest_path) == (
    "3af2c46021ede445d1dd5a36821b198e4413b0d517b3565f2a351b885f5eae2a"
)

assert summary["records"] == 261778
assert summary["internal_programmes"] == 12851
assert summary["approved_records"] == 0
assert summary["ambiguous_reference_rows"] == 0

manifest = load(manifest_path)

assert manifest["approved_records"] == 0
assert manifest["publication_authorized"] is False

datasets = {
    x["slot"]: x
    for x in manifest["datasets"]
}

assert len(datasets) == 44

with gzip.open(registry_path, "rt", encoding="utf-8") as file:
    registry_data = json.load(file)

assert registry_data["production_approved"] is False

registry = {
    x["identity"]["internal_programme_id"]: x
    for x in registry_data["programmes"]
}

assert len(registry) == 12851

for pid, item in registry.items():

    identity = item["identity"]

    assert item["production_approved"] is False
    assert identity["official_course_code"] is None
    assert identity["official_identity_approved"] is False

    rebuilt = internal_programme_identity(
        identity["exam"],
        identity["year"],
        identity["college_code"],
        identity["college"],
        identity["branch"],
        identity["source_branch_code"]
    )

    assert rebuilt == identity

print("INPUT_REGISTRY_CHECKSUMS: PASS")

with engine.connect() as conn:
    assert conn.scalar(text(
        "SELECT current_database()"
    )) == "candidate_admission_test"

    assert conn.scalar(text(
        "SELECT to_regclass('public.alembic_version')"
    )) is None

command.upgrade(
    Config("/app/alembic.ini"),
    "0009_candidate_admission"
)

print("MIGRATION_0009: PASS")

# ========================================
# Transactional bulk ingestion
# ========================================

started = time.perf_counter()

slot_counts = Counter()
programme_counts = Counter()
category_counts = Counter()

samples = {}
missing_codes = 0
fractional_ranks = 0

with engine.begin() as conn:

    for slot, meta in datasets.items():

        assert meta["source_approved"] is False
        assert meta["production_approved"] is False
        assert meta["publication_authorized"] is False

        conn.execute(
            CandidateAdmissionSource.__table__.insert(),
            {
                "slot": slot,
                "exam": meta["exam"],
                "year": meta["year"],
                "round_no": meta["round"],
                "quota": meta["quota"],
                "csv_sha256": meta["csv_sha256"],
                "document_stage": meta["document_stage"],
                "manifest_data": meta
            }
        )

    # PostgreSQL COPY avoids one network round trip per record.

    driver = conn.connection.driver_connection

    with driver.cursor() as cursor:

        with cursor.copy("""
            COPY candidate_admission_records
            (slot, programme_id, category, closing_rank,
             csv_record_number, payload)
            FROM STDIN
        """) as copy:

            with gzip.open(
                references_path, "rt", encoding="utf-8"
            ) as file:

                for line in file:

                    ref = json.loads(line)

                    slot = ref["slot"]
                    pid = ref["internal_programme_id"]

                    meta = datasets[slot]
                    entry = registry[pid]
                    identity = entry["identity"]

                    assert ref["production_approved"] is False
                    assert ref["csv_sha256"] == meta["csv_sha256"]
                    assert ref["round"] == meta["round"]
                    assert ref["quota"] == meta["quota"]
                    assert identity["exam"] == meta["exam"]
                    assert identity["year"] == meta["year"]
                    assert slot in entry["source_slots"]

                    rank = Decimal(ref["closing_rank"])

                    assert rank.is_finite()
                    assert Decimal(1) <= rank <= Decimal(5000000)

                    assert rank == rank.quantize(
                        Decimal("0.000001")
                    )

                    if meta["exam"] == "COMEDK":
                        assert rank % 1 == 0

                    fractional_ranks += int(rank % 1 != 0)

                    missing_codes += int(
                        identity["source_branch_code"] is None
                    )

                    copy.write_row((
                        slot,
                        pid,
                        ref["category"],
                        rank,
                        ref["csv_record_number"],
                        Json({
                            "identity": identity,
                            "reference": ref
                        })
                    ))

                    slot_counts[slot] += 1
                    programme_counts[pid] += 1

                    key = (slot, ref["category"])

                    if ref.get("scope") != "NON_ENGINEERING_REVIEW":

                        category_counts[key] += 1

                        samples.setdefault(
                            key, ref["closing_rank"]
                        )

    assert sum(slot_counts.values()) == 261778
    assert missing_codes == 101778

    for slot, meta in datasets.items():
        assert slot_counts[slot] == meta["expected_records"]

    for pid, entry in registry.items():
        assert programme_counts[pid] == entry["records"]

elapsed = round(time.perf_counter() - started, 3)

print("TRANSACTIONAL_CANDIDATE_IMPORT: PASS")
print("INGESTION_SECONDS:", elapsed)

with engine.connect() as conn:

    count = conn.scalar(text(
        "SELECT count(*) FROM candidate_admission_records"
    ))

    assert count == 261778

    counts = dict(conn.execute(text("""
        SELECT slot, count(*)
        FROM candidate_admission_records
        GROUP BY slot
    """)).all())

    assert counts == dict(slot_counts)

    actual_fractional = conn.scalar(text("""
        SELECT count(*)
        FROM candidate_admission_records
        WHERE closing_rank <> trunc(closing_rank)
    """))

    assert actual_fractional == fractional_ranks

    actual_missing = conn.scalar(text("""
        SELECT count(*)
        FROM candidate_admission_records
        WHERE payload->'identity'->>'source_branch_code' IS NULL
    """))

    assert actual_missing == 101778

    # Candidate ranks must remain separate from real publication.

    assert conn.scalar(text(
        "SELECT count(*) FROM admission_sources"
    )) == 0

    assert conn.scalar(text(
        "SELECT count(*) FROM admission_cutoffs"
    )) == 0

    assert conn.scalar(text(
        "SELECT count(*) FROM payments"
    )) == 0

print("CANDIDATE_RECORDS:", count)
print("CANDIDATE_DATASETS:", len(datasets))
print("MISSING_SOURCE_CODES_PRESERVED:", actual_missing)
print("FRACTIONAL_RANKS:", actual_fractional)
print("DATABASE_INVENTORY: PASS")
print("PUBLISHED_ADMISSION_RECORDS: 0")

# ========================================
# Admin authorization and feature flag
# ========================================

client = TestClient(app)

path = "/api/v1/admin/admissions/candidate-preview"

base = {
    "exam": "KCET",
    "rank": "10000",
    "category": "GM",
    "evidence_year": 2025,
    "round_no": 1,
    "quota": "GENERAL",
    "acknowledge_candidate": True
}

os.environ.pop(
    "EDUGUIDE_ENABLE_CANDIDATE_PREVIEW", None
)

response = client.post(path, json=base)

assert response.status_code == 401, response.text

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id="candidate-admin-test",
    role="super_admin"
)

response = client.post(path, json=base)

assert response.status_code == 404, response.text

os.environ["EDUGUIDE_ENABLE_CANDIDATE_PREVIEW"] = "1"

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id="candidate-student-test",
    role="student"
)

response = client.post(path, json=base)

assert response.status_code == 403, response.text

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id="candidate-admin-test",
    role="super_admin"
)

response = client.post(
    path,
    json={**base, "acknowledge_candidate": False}
)

assert response.status_code == 409, response.text

print("ADMIN_AUTHORIZATION: PASS")
print("DEFAULT_DISABLED: PASS")
print("CANDIDATE_ACKNOWLEDGEMENT: PASS")

# ========================================
# Real historical recommendation tests
# ========================================

timings = []
tested = []
unsupported = []

for slot, meta in sorted(datasets.items()):

    categories = allowed_categories(
        meta["exam"], meta["year"], meta["quota"]
    )

    available = [
        category for category in categories
        if category_counts[(slot, category)]
    ]

    if not available:

        unsupported.append(slot)
        print("NO_SUPPORTED_CATEGORY:", slot)
        continue

    preferred = "GMH" if meta["quota"] == "HK" else "GM"

    category = (
        preferred if preferred in available
        else available[0]
    )

    key = (slot, category)

    rank = samples[key]

    payload = {
        "exam": meta["exam"],
        "rank": rank,
        "category": category,
        "evidence_year": meta["year"],
        "round_no": meta["round"],
        "quota": meta["quota"],
        "acknowledge_candidate": True
    }

    start = time.perf_counter()

    response = client.post(path, json=payload)

    ms = round(
        (time.perf_counter() - start) * 1000, 3
    )

    assert response.status_code == 200, response.text

    result = response.json()

    assert result["preview_only"] is True
    assert result["production_approved"] is False
    assert result["payment_allowed"] is False
    assert result["can_continue"] is False
    assert result["admission_probability"] is None
    assert result["matching_programmes"] == category_counts[key]
    assert result["source"]["slot"] == slot

    assert result["recommendations"]
    assert len(result["recommendations"]) <= 40

    with SessionLocal() as db:

        stored = {
            item.programme_id: item
            for item in db.scalars(
                select(CandidateAdmissionRecord).where(
                    CandidateAdmissionRecord.slot == slot,
                    CandidateAdmissionRecord.category == category
                )
            ).all()
        }

        for row in result["recommendations"]:

            saved = stored[row["internal_programme_id"]]

            assert Decimal(row["closing_rank"]) == saved.closing_rank
            assert row["official_course_code"] is None
            assert row["source_csv_sha256"] == meta["csv_sha256"]
            assert row["csv_record_number"] == saved.csv_record_number

            assert row["category"] == category
            assert row["quota"] == meta["quota"]
            assert row["year"] == meta["year"]
            assert row["round"] == str(meta["round"])

            student_rank = Decimal(rank)

            expected = (
                "historically_within"
                if student_rank <= saved.closing_rank
                else "near_historical_cutoff"
                if student_rank <= saved.closing_rank * Decimal("1.15")
                else "historically_above"
            )

            assert row["fit"] == expected

    timings.append(ms)

    tested.append({
        "slot": slot,
        "category": category,
        "matching_programmes": result["matching_programmes"],
        "response_ms": ms
    })

    print(
        "REAL_DATA_CASE:", slot,
        "| CATEGORY:", category,
        "| MATCHES:", result["matching_programmes"],
        "| MS:", ms,
        "| PASS",
        flush=True
    )

assert len(tested) + len(unsupported) == 44

# Require coverage across both exams, both KCET quotas,
# and every historical year.

assert {
    datasets[x["slot"]]["exam"] for x in tested
} == {"KCET", "COMEDK"}

assert {
    datasets[x["slot"]]["year"] for x in tested
} == set(range(2022, 2027))

assert any(
    datasets[x["slot"]]["quota"] == "HK"
    for x in tested
)

# Missing 2026 KCET Round 3 must not fall back.

response = client.post(path, json={
    **base,
    "evidence_year": 2026,
    "round_no": 3
})

assert response.status_code == 200

result = response.json()

assert result["coverage_status"] == "SOURCE_UNAVAILABLE"
assert not result["recommendations"]

# Public student coverage must not read candidate tables.

student_payload = {
    key: value for key, value in base.items()
    if key != "acknowledge_candidate"
}

response = client.post(
    "/api/v1/predictions/coverage",
    json=student_payload
)

assert response.status_code == 200
assert response.json()["can_continue"] is False
assert response.json()["matching_programmes"] == 0

# Even a configured feature flag cannot expose this
# candidate preview in production.

settings.environment = "production"

response = client.post(path, json=base)

assert response.status_code == 404, response.text

response = client.post(
    "/api/v1/predictions/coverage",
    json=student_payload
)

assert response.status_code == 200

assert response.json()["coverage_status"] == (
    "PRODUCTION_RELEASE_BLOCKED"
)

settings.environment = "demo"

with engine.connect() as conn:

    for table in (
        "admission_sources",
        "admission_cutoffs",
        "predictions",
        "payments"
    ):

        assert conn.scalar(
            text("SELECT count(*) FROM " + table)
        ) == 0

print("MISSING_SOURCE_NO_FALLBACK: PASS")
print("PUBLIC_STUDENT_CANDIDATE_ISOLATION: PASS")
print("PRODUCTION_CANDIDATE_PREVIEW_DENIED: PASS")
print("PRODUCTION_PAYMENT_RELEASE_HOLD: PASS")

print("REAL_DATA_DATASETS_TESTED:", len(tested))
print("UNSUPPORTED_CATEGORY_DATASETS:", len(unsupported))
print("MAX_PREVIEW_REQUEST_MS:", max(timings))
print("APPROVED_RECORDS: 0")
print("LIVE_DATABASE_WRITES: NONE")
print("PAYMENT_PROVIDER_CALLS: NONE")
print("PUBLICATION: NONE")
print("CANDIDATE_ADMISSION_INTEGRATION: PASS")

app.dependency_overrides.clear()
engine.dispose()
