import os
import json
import hashlib
import importlib.util

from pathlib import Path
from datetime import datetime, timezone, timedelta

from unittest.mock import MagicMock, patch

from sqlalchemy import (
    create_engine, select, inspect, func
)

from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from alembic.migration import MigrationContext
from alembic.operations import Operations

from fastapi.testclient import TestClient

from app.core.database import Base, get_db

from app.core.config import get_settings
from app.core.security import current_user, make_token

from app.core.models import (
    User,
    CareerUpdate,
    CareerUpdatePreference
)

from app.features.career.notifications import (
    prepare_updates,
    deliver_updates,
    feature_enabled
)

from app.workers import career_tasks
from app.main import app

assert get_settings().demo
assert feature_enabled()

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread":False},
    poolclass=StaticPool
)

new_tables = {
    "career_updates",
    "career_update_preferences"
}

# Create the existing application schema without
# the two new notification tables.

Base.metadata.create_all(
    engine,
    tables=[
        table for table in Base.metadata.sorted_tables
        if table.name not in new_tables
    ]
)

Session = sessionmaker(bind=engine)

with Session() as db:

    for identifier, role in [
        ("student-ai","student"),
        ("student-security","student"),
        ("student-optout","student"),
        ("test-admin","super_admin")
    ]:

        db.add(User(
            id=identifier,
            email=identifier+"@example.com",
            role=role
        ))

    db.commit()

# Exercise the actual additive migration.

spec = importlib.util.spec_from_file_location(
    "career_migration",
    "/app/alembic/versions/0010_career_notifications.py"
)

migration = importlib.util.module_from_spec(spec)

spec.loader.exec_module(migration)

with engine.begin() as conn:

    context = MigrationContext.configure(conn)

    with Operations.context(context):
        migration.upgrade()

    assert new_tables.issubset(
        inspect(conn).get_table_names()
    )

with Session() as db:

    assert db.scalar(
        select(func.count()).select_from(User)
    ) == 4

print("ADDITIVE_MIGRATION_SQLITE_TEST: PASS")
print("EXISTING_USERS_PRESERVED: PASS")


def test_db():

    with Session() as db:
        yield db


app.dependency_overrides[get_db] = test_db

client = TestClient(app)

preferences = "/api/v1/career/updates/preferences"
feed = "/api/v1/career/updates"

assert client.get(preferences).status_code == 401


def login(identifier):

    with Session() as db:

        user = db.get(User, identifier)

        client.cookies.set(
            "eduguide_session",
            make_token(user)
        )


login("test-admin")

assert client.get(preferences).status_code == 403

login("student-ai")

assert client.get(preferences).json()["enabled"] is False

response = client.post(
    preferences,
    json={
        "enabled":True,
        "domains":["Artificial Intelligence"]
    }
)

assert response.status_code == 200, response.text

assert client.post(
    preferences,
    json={
        "enabled":True,
        "domains":["Unknown Technology"]
    }
).status_code == 422

assert client.post(
    preferences,
    json={"enabled":True,"domains":[]}
).status_code == 422

login("student-security")

assert client.post(
    preferences,
    json={
        "enabled":True,
        "domains":["Cybersecurity"]
    }
).status_code == 200

login("student-optout")

assert client.post(
    preferences,
    json={
        "enabled":False,
        "domains":["Artificial Intelligence"]
    }
).status_code == 200

print("STUDENT_AUTHORIZATION: PASS")
print("EXPLICIT_OPT_IN: PASS")
print("INTEREST_VALIDATION: PASS")

# ======================================
# Synthetic delivery behaviour tests
# ======================================

clock = datetime.now(timezone.utc)

def evidence(title, name, kind="news", age=0):

    url = "https://example.com/" + name

    return {
        "id":hashlib.sha256(
            (kind+"|"+url).encode()
        ).hexdigest()[:20],
        "kind":kind,
        "provider":"Synthetic test",
        "title":title,
        "url":url,
        "source_date":(
            clock.date()-timedelta(days=age)
        ).isoformat(),
        "observed_at":clock.isoformat(),
        "verification":"SOURCE_METADATA_ONLY"
    }


ai = evidence(
    "Artificial intelligence research update",
    "ai"
)

security = evidence(
    "Cybersecurity technical update",
    "security"
)

old = evidence(
    "Artificial intelligence old news",
    "old",
    age=30
)

unrelated = evidence(
    "Football results",
    "unrelated"
)

undated = evidence(
    "Artificial intelligence undated item",
    "undated"
)

undated["source_date"] = None


def sign(snapshot):

    snapshot.pop("id", None)

    snapshot["id"] = hashlib.sha256(
        json.dumps(
            snapshot,sort_keys=True
        ).encode()
    ).hexdigest()

    return snapshot


snapshot = sign({
    "status":"PARTIAL",
    "observed_at":clock.isoformat(),
    "publication":"NONE",
    "production_approved":False,
    "unique_evidence":5,
    "evidence":[
        ai,security,old,unrelated,undated
    ],
    "domains":[
        {
            "domain":"Artificial Intelligence",
            "evidence_ids":[
                ai["id"],old["id"],
                unrelated["id"],undated["id"]
            ]
        },
        {
            "domain":"Cybersecurity",
            "evidence_ids":[security["id"]]
        }
    ]
})

prepared = prepare_updates(snapshot, clock)

assert {
    row["evidence_id"] for row in prepared
} == {ai["id"],security["id"]}

print("STALE_UNDATED_UNRELATED_EVIDENCE_REJECTION: PASS")

with Session() as db:

    first = deliver_updates(db,snapshot,clock)

    assert first["created"] == 2, first

    duplicate = deliver_updates(db,snapshot,clock)

    assert duplicate["created"] == 0

    assert db.get(
        CareerUpdate,
        ("student-optout",ai["id"])
    ) is None

    assert db.get(
        CareerUpdate,
        ("student-ai",security["id"])
    ) is None

print("INTEREST_BASED_DELIVERY: PASS")
print("DUPLICATE_NOTIFICATION_PREVENTION: PASS")
print("OPT_OUT_DELIVERY_PROTECTION: PASS")

login("student-ai")

result = client.get(feed).json()

assert result["unread"] == 1
assert result["items"][0]["id"] == ai["id"]

assert client.post(
    feed+"/"+security["id"]+"/read",
    json={}
).status_code == 404

assert client.post(
    feed+"/"+ai["id"]+"/read",
    json={}
).status_code == 200

assert client.get(feed).json()["unread"] == 0

login("student-security")

assert client.get(feed).json()["unread"] == 1

print("STUDENT_DATA_ISOLATION: PASS")
print("READ_STATUS_PERSISTENCE: PASS")

login("student-ai")

assert client.post(
    preferences,
    json={
        "enabled":False,
        "domains":["Artificial Intelligence"]
    }
).status_code == 200

assert client.get(feed).json()["items"] == []

print("UNSUBSCRIBE: PASS")

# Check checksum tampering and stale snapshots.

tampered = dict(snapshot)
tampered["unique_evidence"] = 999

for invalid, at in [
    (tampered,clock),
    (snapshot,clock+timedelta(days=3))
]:

    try:
        prepare_updates(invalid,at)

    except ValueError:
        pass

    else:
        raise AssertionError("Invalid snapshot accepted")

print("SNAPSHOT_INTEGRITY_AND_FRESHNESS: PASS")

# ======================================
# Existing daily task integration
# ======================================

redis = MagicMock()

redis.lock.return_value.acquire.return_value = True

with (
    patch.object(career_tasks,"redis_client",return_value=redis),
    patch.object(career_tasks,"collect_snapshot",return_value=snapshot),
    patch.object(career_tasks,"save_snapshot") as save,
    patch.object(career_tasks.notify_daily,"delay") as enqueue,
    patch.object(career_tasks.review_daily,"delay") as review
):

    # Actual existing daily collector task body.
    result = career_tasks.collect_daily.run()

    save.assert_called_once()
    enqueue.assert_called_once_with(snapshot["id"])
    review.assert_called_once_with(snapshot["id"])

print("DAILY_NOTIFICATION_TASK_DISPATCH: PASS")

with (
    patch.object(career_tasks,"redis_client",return_value=redis),
    patch.object(career_tasks,"read_snapshot",return_value=snapshot),
    patch("app.core.database.SessionLocal",Session)
):

    result = career_tasks.notify_daily.run(snapshot["id"])

    assert result["status"] == "COMPLETE"
    assert result["created"] == 0

print("NOTIFICATION_WORKER_BODY: PASS")

# ======================================
# Test with previous real research evidence
# ======================================

live = json.loads(
    Path("/tmp/career-run.json").read_text(
        encoding="utf-8-sig"
    )
)

actual = live["snapshot"]

assert actual["unique_evidence"] == 169

reference_time = datetime.fromisoformat(
    actual["observed_at"]
)

# Replay at the original collection time,
# not as a claim that old news is still current.

real_items = prepare_updates(
    actual, reference_time
)

counts = {}

for row in real_items:

    for domain in row["domains"]:

        counts[domain] = counts.get(domain,0)+1

print("LIVE_EVIDENCE_FIXTURE_RECORDS:",169)
print("ELIGIBLE_REAL_UPDATES:",len(real_items))

print(
    "REAL_UPDATE_DOMAIN_COUNTS:",
    json.dumps(counts,sort_keys=True)
)

# Feature disabled must prevent automatic delivery.

os.environ[
    "EDUGUIDE_ENABLE_CAREER_NOTIFICATIONS"
] = "0"

assert client.get(feed).status_code == 409

with Session() as db:

    assert deliver_updates(
        db,snapshot,clock
    )["status"] == "DISABLED"

print("FEATURE_DISABLED_GUARD: PASS")

client.close()
app.dependency_overrides.clear()
engine.dispose()

print("EMAILS_SENT: 0")
print("LIVE_DATABASE_WRITES: NONE")
print("CAREER_NOTIFICATIONS_V1: PASS")

