import os
import json
import gzip
import hashlib
import uuid

from pathlib import Path
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import create_engine, insert
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fastapi.testclient import TestClient

from app.core.database import Base, get_db
from app.core.config import get_settings
from app.core.security import current_user

from app.core.models import (
    User,
    DataImport,
    AdmissionSource,
    AuditLog,
    CandidateAdmissionSource,
    CandidateAdmissionRecord
)

from app.features.predictions.dynamic_forecast import preview

from app.main import app

assert get_settings().demo

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)

Base.metadata.create_all(engine)

Session = sessionmaker(bind=engine)

email = "forecast-test@example.com"

admin = "forecast-test-admin"

with Session() as db:

    db.add(User(
        id=admin,
        email=email,
        role="super_admin"
    ))

    db.commit()


def historical(db, year, rnd, rank):

    slot = f"SYNTHETIC-COMEDK-{year}-R{rnd}"

    db.add(CandidateAdmissionSource(
        slot=slot,
        exam="COMEDK",
        year=year,
        round_no=rnd,
        quota="GENERAL",
        csv_sha256="a"*64,
        document_stage="HISTORICAL_REVIEW_REQUIRED",
        manifest_data={}
    ))

    db.flush()

    db.add(CandidateAdmissionRecord(
        slot=slot,
        programme_id="b"*64,
        category="GM",
        closing_rank=Decimal(rank),
        csv_record_number=1,
        payload={
            "identity":{
                "college_code":"TEST",
                "college":"Synthetic Test College",
                "branch":"Computer Science and Engineering",
                "source_branch_code":"CS"
            },
            "reference":{
                "scope":"ENGINEERING_CANDIDATE"
            }
        }
    ))

    db.commit()


def uploaded(db, rank, digest):

    import_id = uuid.uuid4().hex
    source_id = uuid.uuid4().hex

    row = {
        "exam":"COMEDK",
        "year":2026,
        "round":1,
        "quota":"GENERAL",
        "college_code":"TEST",
        "college":"Synthetic Test College",
        "branch":"Computer Science and Engineering",
        "branch_code":"CS",
        "category":"GM",
        "closing_rank":str(rank),
        "source_sha256":digest
    }

    db.add(DataImport(
        id=import_id,
        filename="synthetic-test.pdf",
        status="pdf_candidate",
        rows=[row],
        errors=[],
        uploaded_by=admin
    ))

    db.flush()

    db.add(AdmissionSource(
        id=source_id,
        import_id=import_id,
        upload_sha256=digest,
        document_sha256=digest,
        exam="COMEDK",
        year=2026,
        round="Round 1",
        quota="GENERAL",
        status="pdf_candidate",
        is_current=False
    ))

    db.flush()

    db.add(AuditLog(
        actor_id=admin,
        action="stage_cutoff_pdf_v1",
        resource=source_id,
        details={
            "exam":"COMEDK",
            "year":2026,
            "round_no":1,
            "quota":"GENERAL",
            "records":1,
            "pdf_sha256":digest,
            "document_stage":"POST_ROUND_ALLOTMENT",
            "technical_validation":"PASS",
            "production_approved":False,
            "issues":[],
            "independent_cell_verification":{
                "status":"PASS",
                "mismatch_count":0,
                "matched_numeric_cells":1
            }
        }
    ))

    db.commit()


def predict(db, as_of=1):

    return preview(
        db, "COMEDK", 2026, 2,
        as_of, "GENERAL", "GM"
    )


# --------------------------------------
# 1. Synthetic model-behaviour tests
# --------------------------------------

with Session() as db:

    historical(db, 2024, 1, 10000)
    historical(db, 2024, 2, 11000)
    historical(db, 2025, 1, 10000)
    historical(db, 2025, 2, 13000)

    before = predict(db)

    assert before["results"][0][
        "experimental_estimate"
    ] == "12000"

    print("HISTORICAL_BASELINE: 12000")

    uploaded(db, 15000, "c"*64)

    after = predict(db)

    assert after["results"][0][
        "experimental_estimate"
    ] == "18000"

    assert after["results"][0]["method"] == (
        "CURRENT_ROUND_ADJUSTED_MEDIAN"
    )

    print("NEW_PDF_ADJUSTED_ESTIMATE: 18000")
    print("NEW_UPLOAD_AUTOMATICALLY_CONSUMED: PASS")

    # A future target-round observation must be ignored.

    historical(db, 2026, 2, 999999)

    assert predict(db)["results"][0][
        "experimental_estimate"
    ] == "18000"

    historical(db, 2026, 3, 999999)

    assert predict(db)["results"][0][
        "experimental_estimate"
    ] == "18000"

    assert predict(db, 0)["results"][0][
        "experimental_estimate"
    ] == "12000"

    print("FUTURE_ROUND_LEAKAGE_PREVENTION: PASS")

    uploaded(db, 15000, "d"*64)

    same = predict(db)

    assert not same["conflicting_versions"]

    assert same["results"][0][
        "experimental_estimate"
    ] == "18000"

    print("EQUIVALENT_SOURCE_VERSION_HANDLING: PASS")

    uploaded(db, 17000, "e"*64)

    conflict = predict(db)

    assert len(conflict["conflicting_versions"]) == 1

    assert conflict["results"][0][
        "experimental_estimate"
    ] == "12000"

    print("CONFLICTING_VERSION_ISOLATION: PASS")

    assert conflict["production_approved"] is False

    assert conflict["payment_allowed"] is False

    assert conflict["results"][0][
        "admission_probability"
    ] is None

# --------------------------------------
# 2. API authorization tests
# --------------------------------------

def test_db():

    with Session() as db:
        yield db


app.dependency_overrides[get_db] = test_db

client = TestClient(app)

url = (
    "/api/v1/admin/data/forecast-preview"
    "?exam=COMEDK&year=2026&round_no=2"
    "&as_of_round=1&quota=GENERAL&category=GM"
)

assert client.get(url).status_code == 401

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id=admin,
    role="student"
)

assert client.get(url).status_code == 403

app.dependency_overrides[current_user] = lambda: SimpleNamespace(
    id=admin,
    role="super_admin"
)

os.environ["EDUGUIDE_ENABLE_CANDIDATE_PREVIEW"] = "0"

assert client.get(url).status_code == 409

os.environ["EDUGUIDE_ENABLE_CANDIDATE_PREVIEW"] = "1"

assert client.get(url).status_code == 200

assert client.get(
    url.replace("as_of_round=1", "as_of_round=2")
).status_code == 422

print("FORECAST_API_AUTHORIZATION: PASS")
print("FORECAST_FEATURE_FLAG: PASS")

app.dependency_overrides.clear()

client.close()
engine.dispose()

# --------------------------------------
# 3. Use the actual historical registry.
# Read-only fixtures; separate temporary DB.
# --------------------------------------

root = Path("/fixtures")

identity_dir = root / (
    "production-identity-v1-20261127-211043-356694"
)

review_dir = root / (
    "production-source-preparation-v1-20261127-210704-008780"
)

registry_path = (
    identity_dir / "programme-registry.json.gz"
)

references_path = (
    identity_dir / "candidate-programme-references.jsonl.gz"
)

summary = json.loads(
    (identity_dir / "identity-registry-summary.json")
    .read_text(encoding="utf-8-sig")
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


assert sha(registry_path) == summary["registry_sha256"]

assert sha(references_path) == summary["references_sha256"]

manifest_path = (
    review_dir / "source-review-manifest.json"
)

assert sha(manifest_path) == (
    "3af2c46021ede445d1dd5a36821b198e4413b0d517b3565f2a351b885f5eae2a"
)

manifest = json.loads(
    manifest_path.read_text(encoding="utf-8-sig")
)

datasets = {
    item["slot"]:item
    for item in manifest["datasets"]
}

with gzip.open(
    registry_path, "rt", encoding="utf-8"
) as handle:

    catalogue = json.load(handle)

registry = {
    item["identity"]["internal_programme_id"]:
        item["identity"]
    for item in catalogue["programmes"]
}

real_engine = create_engine("sqlite://")

Base.metadata.create_all(real_engine)

real_count = 0

with real_engine.begin() as conn:

    conn.execute(
        insert(CandidateAdmissionSource),
        [
            {
                "slot":slot,
                "exam":meta["exam"],
                "year":meta["year"],
                "round_no":meta["round"],
                "quota":meta["quota"],
                "csv_sha256":meta["csv_sha256"],
                "document_stage":meta["document_stage"],
                "manifest_data":meta
            }
            for slot, meta in datasets.items()
        ]
    )

    pending = []

    with gzip.open(
        references_path, "rt", encoding="utf-8"
    ) as handle:

        for line in handle:

            ref = json.loads(line)

            if ref["category"] not in {"GM", "GMH", "KKR"}:
                continue

            pid = ref["internal_programme_id"]

            pending.append({
                "slot":ref["slot"],
                "programme_id":pid,
                "category":ref["category"],
                "closing_rank":Decimal(ref["closing_rank"]),
                "csv_record_number":ref["csv_record_number"],
                "payload":{
                    "identity":registry[pid],
                    "reference":ref
                }
            })

            real_count += 1

            if len(pending) >= 1000:

                conn.execute(
                    insert(CandidateAdmissionRecord),
                    pending
                )

                pending.clear()

    if pending:

        conn.execute(
            insert(CandidateAdmissionRecord),
            pending
        )

RealSession = sessionmaker(bind=real_engine)

cases = [
    ("COMEDK", "GENERAL", "GM"),
    ("KCET", "GENERAL", "GM"),
    ("KCET", "HK", "GMH")
]

with RealSession() as db:

    for exam, quota, category in cases:

        result = preview(
            db, exam, 2027, 2,
            0, quota, category, 200
        )

        assert result["programmes_examined"] > 0

        assert result["production_approved"] is False

        for item in result["results"]:

            assert all(
                x["year"] < 2027
                for x in item["historical_observations"]
            )

            assert not item["current_year_observations"]

            assert item["admission_probability"] is None

        print(
            "REAL_HISTORICAL_FORECAST:",
            exam, quota, category,
            "PROGRAMMES:", result["programmes_examined"],
            "ESTIMATES:", result["programmes_with_estimates"]
        )

real_engine.dispose()

print("REAL_HISTORICAL_RECORDS_TESTED:", real_count)
print("REAL_REGISTRY_INTEGRATION: PASS")
print("PRODUCTION_PUBLICATION: NONE")
print("LIVE_DATABASE_WRITES: NONE")
print("DYNAMIC_ADMISSION_INTELLIGENCE_V1: PASS")
