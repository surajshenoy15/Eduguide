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
from app.core.ranks import rank_text
from app.core.models import (
    CandidateAdmissionSource,
    CandidateAdmissionRecord
)
from app.core.programme_identity import internal_programme_identity
from app.main import app

settings = get_settings()

assert settings.demo
assert make_url(settings.database_url) == url

def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

identity_dir = Path("/identity")

summary = load(
    identity_dir / "identity-registry-summary.json"
)

registry_path = identity_dir / "programme-registry.json.gz"
references = identity_dir / "candidate-programme-references.jsonl.gz"

manifest_path = Path("/review/source-review-manifest.json")

assert sha(registry_path) == summary["registry_sha256"]
assert sha(references) == summary["references_sha256"]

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
    item["slot"]: item
    for item in manifest["datasets"]
}

assert len(datasets) == 44

with gzip.open(registry_path, "rt", encoding="utf-8") as handle:

    registry_data = json.load(handle)

assert registry_data["production_approved"] is False

registry = {
    item["identity"]["internal_programme_id"]: item
    for item in registry_data["programmes"]
}

assert len(registry) == 12851

for pid, item in registry.items():

    identity = item["identity"]

    assert item["production_approved"] is False

    assert internal_programme_identity(
        identity["exam"],
        identity["year"],
        identity["college_code"],
        identity["college"],
        identity["branch"],
        identity["source_branch_code"]
    ) == identity

    assert identity["official_course_code"] is None

print("INPUT_CHECKSUMS: PASS")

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

# Atomic PostgreSQL COPY ingestion.

started = time.perf_counter()

slot_counts = Counter()
programme_counts = Counter()
category_counts = Counter()
samples = {}

missing = 0
fractional = 0

with engine.begin() as conn:

    for slot, meta in datasets.items():

        for field in (
            "source_approved",
            "production_approved",
            "publication_authorized"
        ):
            assert meta[field] is False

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

    driver = conn.connection.driver_connection

    with driver.cursor() as cursor:

        with cursor.copy("""
            COPY candidate_admission_records
            (slot, programme_id, category, closing_rank,
             csv_record_number, payload)
            FROM STDIN
        """) as copy:

            with gzip.open(
                references, "rt", encoding="utf-8"
            ) as handle:

                for line in handle:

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

                    missing += int(
                        identity["source_branch_code"] is None
                    )

                    fractional += int(rank % 1 != 0)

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

                    if ref.get("scope") != "NON_ENGINEERING_REVIEW":

                        key = (slot, ref["category"])

                        category_counts[key] += 1
                        samples.setdefault(key, rank_text(rank))

                    if sum(slot_counts.values()) % 50000 == 0:

                        print(
                            "IMPORTED:", sum(slot_counts.values()),
                            flush=True
                        )

    assert sum(slot_counts.values()) == 261778
    assert missing == 101778

    for slot, meta in datasets.items():
        assert slot_counts[slot] == meta["expected_records"]

    for pid, entry in registry.items():
        assert programme_counts[pid] == entry["records"]

print("TRANSACTIONAL_CANDIDATE_IMPORT: PASS")
print("INGESTION_SECONDS:", round(
    time.perf_counter() - started, 3
))

with engine.connect() as conn:

    assert conn.scalar(text(
        "SELECT count(*) FROM candidate_admission_sources"
    )) == 44

    assert conn.scalar(text(
        "SELECT count(*) FROM candidate_admission_records"
    )) == 261778

    assert dict(conn.execute(text("""
        SELECT slot, count(*)
        FROM candidate_admission_records
        GROUP BY slot
    """)).all()) == dict(slot_counts)

    assert conn.scalar(text("""
        SELECT count(*) FROM candidate_admission_records
        WHERE closing_rank <> trunc(closing_rank)
    """)) == fractional

    assert conn.scalar(text("""
        SELECT count(*) FROM candidate_admission_records
        WHERE payload->'identity'->>'source_branch_code' IS NULL
    """)) == missing

print("CANDIDATE_RECORDS: 261778")
print("CANDIDATE_DATASETS: 44")
print("MISSING_SOURCE_CODES_PRESERVED:", missing)
print("FRACTIONAL_RANKS:", fractional)
print("DATABASE_INVENTORY: PASS")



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

print("PERSISTENT_CANDIDATE_IMPORT: PASS")
print("PRODUCTION_APPROVED_RECORDS: 0")
print("PUBLICATION: NONE")

engine.dispose()
