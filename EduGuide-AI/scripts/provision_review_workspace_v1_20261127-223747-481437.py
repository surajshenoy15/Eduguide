import sys
import os
import json

from sqlalchemy import select,text
from sqlalchemy.engine import make_url
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import engine,SessionLocal
from app.core.models import User
from app.core.security import hash_password,verify_password
from app.review_workspace import app

credentials = json.loads(sys.stdin.read())

email = credentials["email"]
password = credentials["password"]

assert email == "reviewer@example.com"
assert len(password) >= 12
assert len(password) <= 128

settings = get_settings()
url = make_url(settings.database_url)

assert settings.demo
assert url.host == "eduguide-candidate-db"
assert url.database == "candidate_admission_test"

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

    for table in (
        "admission_sources","admission_cutoffs","payments"
    ):
        assert conn.scalar(
            text("SELECT count(*) FROM "+table)
        ) == 0

    review_count = conn.scalar(text("""
        SELECT count(*) FROM audit_logs
        WHERE action='candidate_source_review_v1'
    """))

with SessionLocal() as db:

    user = db.scalar(select(User).where(User.email==email))

    if user:

        assert user.role=="super_admin"
        assert user.password_hash
        assert verify_password(password,user.password_hash), (
            "Existing reviewer password does not match"
        )

        print("LOCAL_REVIEWER_ACCOUNT: REUSED")

    else:

        user=User(
            email=email,
            role="super_admin",
            password_hash=hash_password(password)
        )

        db.add(user)
        db.commit()

        print("LOCAL_REVIEWER_ACCOUNT: CREATED")

client=TestClient(
    app,
    base_url="http://127.0.0.1:8012"
)

queue="/api/v1/admin/admissions/candidate-sources"

assert client.get(queue).status_code==401

response=client.post(
    "/api/v1/auth/admin/login",
    json={"email":email,"password":password}
)

assert response.status_code==200,response.text
assert response.json()["user"]["role"]=="super_admin"

response=client.get("/api/v1/auth/me")

assert response.status_code==200
assert response.json()["user"]["email"]==email

response=client.get(queue)

assert response.status_code==200,response.text

inventory=response.json()

assert inventory["dataset_count"]==44
assert inventory["approved_records"]==0
assert inventory["publication_authorized"] is False

assert sum(
    row["expected_records"]
    for row in inventory["datasets"]
)==261778

source=inventory["datasets"][0]

response=client.get(queue+"/"+source["slot"])

assert response.status_code==200
assert response.json()["production_approved"] is False

# Reject a bogus review without recording anything.

response=client.post(
    queue+"/"+source["slot"]+"/review",
    json={
        "csv_sha256":"0"*64,
        "verdict":"NEEDS_CORRECTION",
        "notes":"Synthetic invalid checksum security test."
    }
)

assert response.status_code==409,response.text

# Explicitly test that the staging workspace has no
# usable payment, OTP or publication endpoints.

blocked=[
    "/api/v1/payments/create-order",
    "/api/v1/auth/otp/request",
    "/api/v1/admin/data/imports/fake/publish",
    "/api/v1/predictions/draft"
]

for path in blocked:
    assert client.post(path,json={}).status_code==404,path

response=client.post(
    "/api/v1/auth/logout",
    json={},
    headers={"Origin":"https://example.invalid"}
)

assert response.status_code==403

assert client.get(queue).status_code==200

response=client.get("/admin/source-review")
assert response.status_code==200
assert "/assets/" in response.text

assert client.post(
    "/api/v1/auth/logout",json={}
).status_code==200

assert client.get(queue).status_code==401

with engine.connect() as conn:

    assert conn.scalar(text("""
        SELECT count(*) FROM audit_logs
        WHERE action='candidate_source_review_v1'
    """))==review_count

    assert conn.scalar(text(
        "SELECT count(*) FROM candidate_admission_records"
    ))==261778

print("REAL_ADMIN_AUTHENTICATION: PASS")
print("AUTHENTICATED_SOURCE_INVENTORY: PASS")
print("SOURCE_DETAIL_ACCESS: PASS")
print("CHECKSUM_REVIEW_REJECTION: PASS")
print("PAYMENT_AND_PUBLICATION_ENDPOINTS_ABSENT: PASS")
print("ORIGIN_PROTECTION: PASS")
print("FRONTEND_SERVED: PASS")
print("REVIEW_RECORDS_CREATED_BY_TEST: 0")
print("PERSISTENT_DATA_REUSED: YES")
print("ADMIN_REVIEW_WORKSPACE: PASS")

client.close()
engine.dispose()
