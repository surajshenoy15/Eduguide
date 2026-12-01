import os
import sys
import json
import hashlib

from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
from time import perf_counter

from sqlalchemy import select, func, text
from sqlalchemy.engine import make_url

from alembic.config import Config
from alembic import command

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import engine, SessionLocal

from app.core.models import (
    User,
    Prediction,
    Payment,
    AdmissionSource,
    AdmissionCutoff,
    DataImport,
    CandidateAdmissionSource,
    CandidateAdmissionRecord,
    CareerUpdatePreference,
    CareerUpdate
)

from app.core.security import make_token

from app.features.predictions.dynamic_forecast import (
    load_versions,
    resolve_versions
)

from app.features.career.pipeline import (
    redis_client,
    save_snapshot,
    latest_snapshot
)

from app.features.career.notifications import prepare_updates

from app.workers.career_tasks import notify_daily

from app.main import app


# ==========================================
# 1. Never operate on the production database
# ==========================================

settings = get_settings()

url = make_url(settings.database_url)

assert settings.demo

assert url.host == "eduguide-candidate-db"
assert url.database == "candidate_admission_test"
assert url.username == "candidate_test"

assert settings.redis_url == (
    "redis://integration-cache:6379/0"
)

assert not settings.cashfree_client_id
assert not settings.cashfree_client_secret
assert not settings.brevo_api_key
assert not settings.r2_bucket

with engine.connect() as conn:

    assert conn.scalar(
        text("SELECT current_database()")
    ) == "candidate_admission_test"

print("ISOLATED_DATABASE_GUARD: PASS")

mode = sys.argv[1]

ADMIN = "integration-admin"
STUDENT = "integration-student"
OTHER = "integration-other"

forecast_url = "/api/v1/admin/data/forecast-preview"

pdf_url = "/api/v1/admin/data/pdf-imports"

preferences_url = "/api/v1/career/updates/preferences"

feed_url = "/api/v1/career/updates"


def database_counts():

    with SessionLocal() as db:

        assert db.scalar(
            select(func.count())
            .select_from(CandidateAdmissionSource)
        ) == 44

        assert db.scalar(
            select(func.count())
            .select_from(CandidateAdmissionRecord)
        ) == 261778

        assert db.scalar(
            select(func.count())
            .select_from(AdmissionCutoff)
        ) == 0

        assert db.scalar(
            select(func.count())
            .select_from(Payment)
        ) == 0

        assert db.scalar(
            select(func.count())
            .select_from(AdmissionSource)
            .where(AdmissionSource.is_current.is_(True))
        ) == 0

    print("CANDIDATE_RECORDS: 261778")
    print("CANDIDATE_SOURCES: 44")
    print("PUBLISHED_ADMISSION_RECORDS: 0")
    print("PAYMENTS_CREATED: 0")


if mode == "migrate":

    with engine.connect() as conn:

        revision = conn.scalar(
            text("SELECT version_num FROM alembic_version")
        )

        assert revision == "0009_candidate_admission"

    command.upgrade(
        Config("/app/alembic.ini"),
        "0010_career_notifications"
    )

    with engine.connect() as conn:

        assert conn.scalar(
            text("SELECT version_num FROM alembic_version")
        ) == "0010_career_notifications"

    database_counts()

    print("POSTGRESQL_MIGRATION_0010: PASS")

    sys.exit(0)


with engine.connect() as conn:

    assert conn.scalar(
        text("SELECT version_num FROM alembic_version")
    ) == "0010_career_notifications"

database_counts()

cache = redis_client()

assert cache.ping()

client = TestClient(app)


def login(identifier):

    with SessionLocal() as db:

        user = db.get(User, identifier)

        assert user is not None

        client.cookies.clear()

        client.cookies.set(
            "eduguide_session",
            make_token(user)
        )


def forecast(exam, quota, category):

    started = perf_counter()

    response = client.get(
        forecast_url,
        params={
            "exam":exam,
            "year":2027,
            "round_no":1,
            "as_of_round":0,
            "quota":quota,
            "category":category,
            "location":"Bengaluru",
            "rank":"15000",
            "interests":"Artificial Intelligence",
            "include_intelligence":True,
            "limit":40
        }
    )

    elapsed = perf_counter()-started

    assert response.status_code == 200, (
        response.status_code,response.text[:1000]
    )

    payload = response.json()

    assert payload["production_approved"] is False
    assert payload["payment_allowed"] is False

    assert payload["college_intelligence_enabled"]

    assert payload["results"]

    assert all(
        row["city"] == "Bengaluru"
        for row in payload["results"]
    )

    assert all(
        row["admission_probability"] is None
        and row["placement_percentage"] is None
        and row["current_vacancies"] is None
        for row in payload["results"]
    )

    print(
        "AUTHENTICATED_FORECAST:",
        exam,
        "| CATEGORY:",category,
        "| PROGRAMMES:",payload["programmes_examined"],
        "| ESTIMATES:",payload["programmes_with_estimates"],
        "| CAREER_STATUS:",payload["career_evidence_status"],
        "| HTTP_SECONDS:",round(elapsed,3),
        flush=True
    )

    return payload,elapsed


# ==========================================
# 2. Persistence check after restart
# ==========================================

if mode == "restart":

    with SessionLocal() as db:

        source = db.scalar(
            select(AdmissionSource)
            .where(
                AdmissionSource.exam == "COMEDK",
                AdmissionSource.year == 2026,
                AdmissionSource.round == "Round 2"
            )
        )

        assert source is not None
        assert source.is_current is False

        batch = db.get(
            DataImport,source.import_id
        )

        assert len(batch.rows) == 181

        archived = Path(
            "/app/data/uploads"
        ) / batch.object_key

        assert hashlib.sha256(
            archived.read_bytes()
        ).hexdigest() == source.document_sha256

        preference = db.get(
            CareerUpdatePreference,STUDENT
        )

        assert preference.enabled is True

        assert preference.domains == [
            "Artificial Intelligence"
        ]

        draft = db.scalar(
            select(Prediction)
            .where(Prediction.user_id == STUDENT)
        )

        assert draft is not None
        assert draft.status != "paid"

        assert Decimal(str(draft.rank)) == Decimal("15000.5")

    cached = latest_snapshot(cache)

    assert cached is not None

    print("PERSISTENT_PDF_ARCHIVE: PASS")
    print("PERSISTENT_STUDENT_PREFERENCES: PASS")
    print("PERSISTENT_STUDENT_DRAFT: PASS")
    print("PERSISTENT_REDIS_SNAPSHOT: PASS")

    login(STUDENT)

    assert client.get(
        preferences_url
    ).status_code == 200

    assert client.get(
        feed_url
    ).status_code == 200

    print("DATABASE_RESTART_INTEGRATION: PASS")

    client.close()
    cache.close()
    engine.dispose()

    sys.exit(0)


assert mode == "initial"


# ==========================================
# 3. Create isolated test accounts
# ==========================================

with SessionLocal() as db:

    for identifier,role in [
        (ADMIN,"super_admin"),
        (STUDENT,"student"),
        (OTHER,"student")
    ]:

        assert db.get(User,identifier) is None

        db.add(User(
            id=identifier,
            email=identifier+"@example.com",
            role=role
        ))

    db.commit()

assert client.get(
    forecast_url,
    params={
        "exam":"COMEDK",
        "year":2027,
        "round_no":1
    }
).status_code == 401

login(STUDENT)

assert client.get(
    forecast_url,
    params={
        "exam":"COMEDK",
        "year":2027,
        "round_no":1
    }
).status_code == 403

print("REAL_JWT_AUTHORIZATION: PASS")


# ==========================================
# 4. Replay previously collected career data
# ==========================================

career = json.loads(
    Path("/tmp/career.json").read_text(
        encoding="utf-8"
    )
)

snapshot = career["snapshot"]

assert snapshot["unique_evidence"] == 348

original_clock = datetime.fromisoformat(
    snapshot["observed_at"]
)

assert len(
    prepare_updates(snapshot,original_clock)
) == 127

save_snapshot(cache,snapshot)

assert latest_snapshot(cache)["snapshot"]["id"] == snapshot["id"]

print("REAL_REDIS_SNAPSHOT_STORAGE: PASS")

try:

    current_updates = prepare_updates(
        snapshot,
        datetime.now(timezone.utc)
    )

    snapshot_fresh = True

except ValueError:

    current_updates = []
    snapshot_fresh = False

print("CAREER_FIXTURE_FRESH:",snapshot_fresh)


# ==========================================
# 5. Authenticated recommendation API
# ==========================================

login(ADMIN)

elapsed_times = []

for exam,quota,category in [
    ("COMEDK","GENERAL","GM"),
    ("KCET","GENERAL","GM"),
    ("KCET","HK","GMH")
]:

    payload,elapsed = forecast(
        exam,quota,category
    )

    elapsed_times.append(elapsed)

    if snapshot_fresh and current_updates:

        assert payload["career_evidence_status"] == (
            "EVIDENCE_AVAILABLE"
        )

print("PERSISTENT_FORECAST_API: PASS")

print(
    "MAX_FORECAST_HTTP_SECONDS:",
    round(max(elapsed_times),3)
)

print(
    "FIVE_SECOND_TARGET_MET:",
    max(elapsed_times) <= 5
)


# ==========================================
# 6. Actual PDF upload -> forecast integration
# ==========================================

fixture_root = Path("/fixtures") / (
    "admission-2026-acquisition-v1-"
    "20261126-192043-934266"
) / "sources"

documents = list(
    fixture_root.glob("COMEDK-2026-R2-*.pdf")
)

assert len(documents) == 1

document = documents[0]

# Capture the original candidate versions.

with SessionLocal() as db:

    before,excluded = load_versions(
        db,"COMEDK",2026,2,"GENERAL","KKR"
    )

    old_records = before[(2026,2)][0]["records"]

    assert old_records

print(
    "PRE_UPLOAD_R2_CANDIDATE_RECORDS:",
    len(old_records)
)

upload = client.post(
    pdf_url,
    files={
        "file":(
            document.name,
            document.read_bytes(),
            "application/pdf"
        )
    },
    data={
        "exam":"COMEDK",
        "year":"2026",
        "round_no":"2",
        "quota":"GENERAL"
    }
)

assert upload.status_code == 201, (
    upload.status_code,upload.text[:1500]
)

uploaded = upload.json()

assert uploaded["records"] == 181

assert uploaded["technical_validation"] == "PASS"

assert uploaded[
    "independent_cell_verification"
]["status"] == "PASS"

assert uploaded["production_approved"] is False

source_id = uploaded["id"]

print("ACTUAL_ADMIN_PDF_UPLOAD: PASS")
print("ACTUAL_PDF_RECORDS:",uploaded["records"])

with SessionLocal() as db:

    versions,excluded = load_versions(
        db,"COMEDK",2026,2,"GENERAL","KKR"
    )

    uploaded_versions = [
        row
        for row in versions.get((2026,2),[])
        if row["source"] == source_id
    ]

    assert len(uploaded_versions) == 1, (
        "Actual PDF not consumed by forecast adapter",
        excluded
    )

    actual_records = uploaded_versions[0]["records"]

    assert actual_records

    assert actual_records == old_records, (
        "Existing and uploaded source records differ",
        len(old_records),
        len(actual_records)
    )

    resolved,conflicts = resolve_versions(versions)

    assert not any(
        row["year"] == 2026 and row["round"] == 2
        for row in conflicts
    )

    assert source_id in {
        row["source"]
        for row in resolved[(2026,2)]["sources"]
    }

    # The uploaded R2 must not affect a forecast
    # made before R2 became available.

    earlier,_ = load_versions(
        db,"COMEDK",2026,1,"GENERAL","KKR"
    )

    assert not any(
        row["source"] == source_id
        for entries in earlier.values()
        for row in entries
    )

print("ACTUAL_UPLOADED_PDF_CONSUMPTION: PASS")
print("EQUIVALENT_VERSION_RECONCILIATION: PASS")
print("ACTUAL_UPLOAD_FUTURE_LEAKAGE_GUARD: PASS")

response = client.get(
    forecast_url,
    params={
        "exam":"COMEDK",
        "year":2026,
        "round_no":3,
        "as_of_round":2,
        "quota":"GENERAL",
        "category":"KKR",
        "rank":"15000",
        "include_intelligence":True,
        "limit":100
    }
)

assert response.status_code == 200, response.text[:1000]

assert response.json()["payment_allowed"] is False

print("POST_UPLOAD_FORECAST_HTTP: PASS")


# ==========================================
# 7. Student prediction workflow
# ==========================================

login(STUDENT)

student_input = {
    "exam":"KCET",
    "rank":"15000.5",
    "category":"GM",
    "evidence_year":2026,
    "round_no":2,
    "quota":"GENERAL",
    "location":"Bengaluru",
    "budget":"Any",
    "interests":["Artificial Intelligence"]
}

response = client.post(
    "/api/v1/predictions/draft",
    json=student_input
)

assert response.status_code == 201, response.text[:1000]

prediction_id = response.json()["id"]

with SessionLocal() as db:

    draft = db.get(Prediction,prediction_id)

    assert draft.user_id == STUDENT

    assert Decimal(str(draft.rank)) == Decimal("15000.5")

    assert draft.location == "Bengaluru"

    assert draft.status != "paid"

assert client.get(
    "/api/v1/predictions/"+prediction_id
).status_code == 402

login(OTHER)

assert client.get(
    "/api/v1/predictions/"+prediction_id
).status_code == 404

print("PERSISTENT_STUDENT_DRAFT: PASS")
print("UNPAID_REPORT_ACCESS_DENIED: PASS")
print("CROSS_STUDENT_REPORT_ISOLATION: PASS")


# ==========================================
# 8. Real Celery notification delivery
# ==========================================

login(STUDENT)

response = client.post(
    preferences_url,
    json={
        "enabled":True,
        "domains":["Artificial Intelligence"]
    }
)

assert response.status_code == 200, response.text

login(OTHER)

response = client.post(
    preferences_url,
    json={
        "enabled":False,
        "domains":["Artificial Intelligence"]
    }
)

assert response.status_code == 200

if snapshot_fresh and current_updates:

    task = notify_daily.delay(snapshot["id"])

    delivered = task.get(
        timeout=90,
        propagate=True
    )

    assert delivered["status"] == "COMPLETE"

    assert delivered["created"] > 0

    assert delivered["email_sent"] == 0

    print(
        "CELERY_NOTIFICATION_DELIVERY:",
        delivered["created"]
    )

    duplicate = notify_daily.delay(
        snapshot["id"]
    ).get(
        timeout=90,
        propagate=True
    )

    assert duplicate["created"] == 0

    login(STUDENT)

    feed = client.get(feed_url)

    assert feed.status_code == 200

    items = feed.json()["items"]

    assert items

    assert all(
        "Artificial Intelligence" in row["domains"]
        for row in items
    )

    login(OTHER)

    assert client.get(
        feed_url
    ).json()["items"] == []

    with SessionLocal() as db:

        assert db.scalar(
            select(func.count())
            .select_from(CareerUpdate)
            .where(CareerUpdate.user_id == OTHER)
        ) == 0

    print("REAL_POSTGRES_NOTIFICATION_DELIVERY: PASS")
    print("REAL_CELERY_DUPLICATE_PREVENTION: PASS")
    print("REAL_OPT_OUT_PROTECTION: PASS")

else:

    print(
        "REAL_NOTIFICATION_DELIVERY: "
        "SKIPPED_STALE_OR_EMPTY_FIXTURE"
    )

database_counts()

print("PRODUCTION_PUBLICATION: NONE")
print("PAYMENT_PROVIDER_CALLS: NONE")
print("EMAILS_SENT: 0")

client.close()
cache.close()
engine.dispose()

print("PERSISTENT_INTEGRATION_INITIAL: PASS")
