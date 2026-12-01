import sys
import json
import uuid
import hashlib

from pathlib import Path
from datetime import datetime, timezone

from sqlalchemy import select, func, text
from sqlalchemy.engine import make_url

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import engine, SessionLocal
from app.core.security import make_token

from app.core.models import (
    User,
    CareerUpdate,
    CareerUpdatePreference,
    CandidateAdmissionSource,
    CandidateAdmissionRecord,
    AdmissionCutoff,
    Payment
)

from app.features.career.pipeline import (
    PREFIX,
    RETENTION,
    redis_client,
    latest_snapshot
)

from app.features.career.notifications import (
    prepare_updates,
    feature_enabled
)

from app.workers.career_tasks import notify_daily

from app.main import app

settings = get_settings()
url = make_url(settings.database_url)

assert settings.demo
assert feature_enabled()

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

    assert conn.scalar(
        text("SELECT version_num FROM alembic_version")
    ) == "0010_career_notifications"

cache = redis_client()

assert cache.ping()

STUDENT = "integration-student"
OTHER = "integration-other"

DOMAIN = "Artificial Intelligence"

feed_url = "/api/v1/career/updates"

snapshot = json.loads(
    Path("/tmp/career.json").read_text(
        encoding="utf-8"
    )
)["snapshot"]


def notification_count(db, user_id=None):

    query = select(
        func.count()
    ).select_from(CareerUpdate)

    if user_id is not None:

        query = query.where(
            CareerUpdate.user_id == user_id
        )

    return db.scalar(query)


def get_ids(db, user_id):

    return set(
        db.scalars(
            select(CareerUpdate.evidence_id)
            .where(CareerUpdate.user_id == user_id)
        ).all()
    )


def check_inventory(db):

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


def check_original_preferences(db):

    student = db.get(
        CareerUpdatePreference, STUDENT
    )

    other = db.get(
        CareerUpdatePreference, OTHER
    )

    assert student is not None
    assert student.enabled is True
    assert student.domains == [DOMAIN]

    assert other is not None
    assert other.enabled is False

    assert notification_count(db, OTHER) == 0


mode = sys.argv[1]

# ==========================================
# 3. Diagnose original failure without writes
# ==========================================

if mode == "diagnose":

    with SessionLocal() as db:

        check_inventory(db)
        check_original_preferences(db)

        existing = notification_count(
            db, STUDENT
        )

        total = notification_count(db)

        print(
            "ORIGINAL_STUDENT_NOTIFICATION_ROWS:",
            existing
        )

        print(
            "TOTAL_EXISTING_NOTIFICATION_ROWS:",
            total
        )

    result = cache.get(
        PREFIX+"notifications:"+snapshot["id"]
    )

    print(
        "ORIGINAL_WORKER_RESULT:",
        result or "MISSING"
    )

    replay = prepare_updates(
        snapshot,
        datetime.fromisoformat(
            snapshot["observed_at"]
        )
    )

    assert len(replay) == 127

    eligible_ai = [
        row for row in replay
        if DOMAIN in row["domains"]
    ]

    print(
        "ORIGINAL_AI_ELIGIBLE_EVIDENCE:",
        len(eligible_ai)
    )

    if result:

        old = json.loads(result)

        if old.get("created") == 0 and existing > 0:

            print(
                "DIAGNOSIS: "
                "ROWS_EXIST_BUT_CREATED_COUNT_ZERO"
            )

        elif existing == 0:

            print(
                "DIAGNOSIS: "
                "NO_PERSISTED_NOTIFICATION_ROWS"
            )

        else:

            print(
                "DIAGNOSIS: "
                "REQUIRES_FURTHER_COMPARISON"
            )

    print("NOTIFICATION_DIAGNOSTICS: PASS")

    cache.close()
    engine.dispose()
    sys.exit(0)


# ==========================================
# 4. Confirm notification storage after restart
# ==========================================

if mode == "restart":

    recovery_user = sys.argv[2]

    expected_total = int(sys.argv[3])

    expected_user_count = int(sys.argv[4])

    with SessionLocal() as db:

        check_inventory(db)
        check_original_preferences(db)

        assert notification_count(db) == expected_total

        assert notification_count(
            db,recovery_user
        ) == expected_user_count

        assert db.get(
            CareerUpdatePreference,
            recovery_user
        ).enabled

    cached = latest_snapshot(cache)

    assert cached is not None

    assert cached["snapshot"]["id"] == snapshot["id"]

    with SessionLocal() as db:

        token = make_token(
            db.get(User,recovery_user)
        )

    client = TestClient(app)

    try:

        client.cookies.set(
            "eduguide_session", token
        )

        response = client.get(feed_url)

        assert response.status_code == 200

        assert len(
            response.json()["items"]
        ) == expected_user_count

    finally:

        client.close()

    print("NOTIFICATION_ROWS_AFTER_RESTART:",expected_total)
    print("PERSISTENT_NOTIFICATION_FEED: PASS")

    cache.close()
    engine.dispose()

    sys.exit(0)


assert mode == "test"

# ==========================================
# 5. Choose fresh evidence for delivery test
# ==========================================

clock = datetime.now(timezone.utc)

evidence_mode = "REAL_RECORDED_SOURCE"

try:

    candidates = prepare_updates(
        snapshot,clock
    )

except ValueError:

    candidates = []

if not any(
    DOMAIN in row["domains"]
    for row in candidates
):

    # Do not alter dates of old real-world evidence.
    # Use an explicitly synthetic test record if
    # the original source snapshot is now stale.

    evidence_mode = "SYNTHETIC_TEST_ONLY"

    url = (
        "https://example.com/"
        "eduguide-integration-test-"
        +uuid.uuid4().hex
    )

    evidence_id = hashlib.sha256(
        ("news|"+url).encode()
    ).hexdigest()[:20]

    item = {
        "id":evidence_id,
        "title":"Artificial intelligence synthetic integration test",
        "kind":"news",
        "provider":"Synthetic test fixture",
        "url":url,
        "source_date":clock.date().isoformat(),
        "observed_at":clock.isoformat(),
        "verification":"SYNTHETIC_TEST_ONLY"
    }

    snapshot = {
        "observed_at":clock.isoformat(),
        "status":"PARTIAL",
        "publication":"NONE",
        "production_approved":False,
        "unique_evidence":1,
        "evidence":[item],
        "domains":[{
            "domain":DOMAIN,
            "evidence_ids":[evidence_id]
        }]
    }

    snapshot["id"] = hashlib.sha256(
        json.dumps(
            snapshot,sort_keys=True
        ).encode()
    ).hexdigest()

    candidates = prepare_updates(
        snapshot,clock
    )

    # Store test fixture separately.
    # Do not replace the actual latest snapshot.

    cache.set(
        PREFIX+"snapshot:"+snapshot["id"],
        json.dumps(snapshot),
        ex=RETENTION
    )

expected_ids = {
    row["evidence_id"]
    for row in candidates
    if DOMAIN in row["domains"]
}

assert expected_ids

print(
    "DELIVERY_EVIDENCE_MODE:",
    evidence_mode
)

# ==========================================
# 6. Test fresh subscriber and existing data
# ==========================================

recovery_user = "r-"+uuid.uuid4().hex

assert len(recovery_user) == 34

assert len(recovery_user) <= User.__table__.c.id.type.length

client = TestClient(app)

with SessionLocal() as db:

    check_inventory(db)
    check_original_preferences(db)

    original_ids = get_ids(db,STUDENT)

    before_total = notification_count(db)

    db.add(User(
        id=recovery_user,
        email=recovery_user+"@example.com",
        role="student"
    ))

    db.commit()

    token = make_token(
        db.get(User,recovery_user)
    )

client.cookies.set(
    "eduguide_session",token
)

response = client.post(
    feed_url+"/preferences",
    json={
        "enabled":True,
        "domains":[DOMAIN]
    }
)

assert response.status_code == 200, response.text

# Actual Redis broker -> Celery worker -> PostgreSQL.

task = notify_daily.delay(
    snapshot["id"]
)

result = task.get(
    timeout=90,
    propagate=True
)

print(
    "RECOVERY_WORKER_RESULT:",
    json.dumps(result)
)

assert result["status"] == "COMPLETE"

assert result["email_sent"] == 0

with SessionLocal() as db:

    after_total = notification_count(db)

    new_ids = get_ids(
        db,recovery_user
    )

    current_original_ids = get_ids(
        db,STUDENT
    )

    assert original_ids.issubset(
        current_original_ids
    )

    assert new_ids

    assert new_ids.issubset(
        expected_ids
    )

    assert len(new_ids) == min(
        8,len(expected_ids)
    )

    assert result["created"] == (
        after_total-before_total
    ), (
        "Returned insert count differs from database",
        result,
        before_total,
        after_total
    )

    assert result["created"] > 0

    check_original_preferences(db)

print("POSTGRES_INSERT_COUNT_RECONCILIATION: PASS")
print("ORIGINAL_NOTIFICATIONS_PRESERVED: PASS")

# ==========================================
# 7. Verify actual student notification feed
# ==========================================

response = client.get(feed_url)

assert response.status_code == 200

items = response.json()["items"]

assert {
    row["id"] for row in items
} == new_ids

assert all(
    DOMAIN in row["domains"]
    for row in items
)

first_id = items[0]["id"]

response = client.post(
    feed_url+"/"+first_id+"/read",
    json={}
)

assert response.status_code == 200

# Run exactly the same task again.

duplicate = notify_daily.delay(
    snapshot["id"]
).get(
    timeout=90,
    propagate=True
)

print(
    "DUPLICATE_WORKER_RESULT:",
    json.dumps(duplicate)
)

assert duplicate["status"] == "COMPLETE"
assert duplicate["created"] == 0

with SessionLocal() as db:

    assert notification_count(
        db
    ) == after_total

    assert db.get(
        CareerUpdate,
        (recovery_user,first_id)
    ).is_read is True

    check_original_preferences(db)

    check_inventory(db)

print("REAL_POSTGRES_NOTIFICATION_DELIVERY: PASS")
print("REAL_CELERY_DUPLICATE_PREVENTION: PASS")
print("READ_STATUS_PRESERVED_ON_RETRY: PASS")
print("REAL_OPT_OUT_PROTECTION: PASS")

print("RECOVERY_USER_ID:",recovery_user)
print("RECOVERY_USER_NOTIFICATIONS:",len(new_ids))
print("NOTIFICATION_TOTAL:",after_total)

print("PAYMENT_PROVIDER_CALLS: NONE")
print("EMAILS_SENT: 0")

client.close()
cache.close()
engine.dispose()

print("NOTIFICATION_RECOVERY_V1: PASS")

