
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import current_user

from app.core.programme_identity import internal_programme_identity
from app.core.production_release import (
    PRODUCTION_RELEASE_READY,
    production_release_blocked
)

from app.features.predictions.service import (
    has_verified_coverage,
    generate_result
)

from app.features.payments import routes as payments

from app.main import app

settings = get_settings()

assert settings.environment == "production"
assert PRODUCTION_RELEASE_READY is False
assert production_release_blocked(settings)

# Programme identities cannot imply official equivalence.

base = {
    "exam": "KCET",
    "year": 2026,
    "college_code": "TEST_ONLY",
    "college": "Synthetic institution",
    "branch": "Computer Science"
}

first = internal_programme_identity(**base)

same = internal_programme_identity(**base)

assert first == same
assert len(first["internal_programme_id"]) == 64

assert first["official_course_code"] is None
assert first["source_branch_code"] is None
assert first["official_identity_approved"] is False

different_year = internal_programme_identity(
    **{**base, "year": 2025}
)

different_branch = internal_programme_identity(
    **{**base, "branch": "Electronics Engineering"}
)

different_code = internal_programme_identity(
    **base, source_code="TEST_BRANCH"
)

assert len({
    item["internal_programme_id"]
    for item in (
        first,
        different_year,
        different_branch,
        different_code
    )
}) == 4

assert different_code["official_course_code"] is None

print("PROGRAMME_IDENTITY_TESTS: PASS")

# Fail if a production hold unexpectedly accesses a database.

class GuardDatabase:

    def __init__(self):
        self.calls = []

    def get(self, model, key):

        self.calls.append(("get", key))

        assert key == "test-prediction"

        return SimpleNamespace(
            id=key,
            user_id="student-test",
            exam="KCET",
            category="GM",
            status="awaiting_payment"
        )

    def __getattr__(self, name):
        raise AssertionError(
            "Unexpected database access: " + name
        )


db = GuardDatabase()

assert not has_verified_coverage(db, "KCET", "GM")

result = generate_result(
    db,
    SimpleNamespace(
        exam="KCET",
        rank=1000,
        category="GM"
    )
)

assert result["recommendations"] == []
assert result["is_demo"] is False

assert result["coverage_status"] == (
    "PRODUCTION_RELEASE_BLOCKED"
)

assert db.calls == []

print("PRODUCTION_RECOMMENDATION_GUARD: PASS")

def unexpected_gateway(*args, **kwargs):
    raise AssertionError(
        "Cashfree must not be called during release hold"
    )

payments.cashfree.create_order = unexpected_gateway

app.dependency_overrides[get_db] = lambda: db

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(
        id="student-test",
        role="student"
    )
)

# No lifespan: no startup bootstrap.
client = TestClient(app)

response = client.post(
    "/api/v1/payments/create-order",
    json={
        "prediction_id": "test-prediction",
        "phone": "9999999999"
    }
)

assert response.status_code == 409, response.text

assert "not released" in response.json()["detail"]

assert db.calls == [
    ("get", "test-prediction")
]

print("REAL_PAYMENT_CREATION_BLOCKED: PASS")

response = client.post(
    "/api/v1/admin/data/imports/test-source/publish", json={}
)

assert response.status_code == 403, response.text

print("STUDENT_PUBLICATION_DENIED: PASS")

app.dependency_overrides[current_user] = (
    lambda: SimpleNamespace(
        id="admin-test",
        role="super_admin"
    )
)

response = client.post(
    "/api/v1/admin/data/imports/test-source/publish", json={}
)

assert response.status_code == 409, response.text

assert "not released" in response.json()["detail"]

print("PRODUCTION_ADMIN_PUBLICATION_BLOCKED: PASS")

assert db.calls == [
    ("get", "test-prediction")
]

app.dependency_overrides.clear()

assert not production_release_blocked(
    SimpleNamespace(demo=True)
)

print("DEMO_RELEASE_POLICY_UNCHANGED: PASS")
print("DATABASE_WRITES: NONE")
print("PAYMENT_PROVIDER_CALLS: NONE")
print("PUBLICATION: NONE")
print("PRODUCTION_RELEASE_GUARDS: PASS")
