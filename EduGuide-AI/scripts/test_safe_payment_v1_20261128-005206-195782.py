import uuid

from decimal import Decimal
from unittest.mock import patch
from sqlalchemy import select,func,text
from sqlalchemy.engine import make_url

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.database import engine,SessionLocal

from app.core.models import (
    User,
    Prediction,
    Payment,
    CandidateAdmissionRecord
)

from app.core.security import make_token

from app.features.payments import service

from app.main import app

settings = get_settings()

url = make_url(settings.database_url)

assert settings.demo

assert url.host == "eduguide-candidate-db"
assert url.database == "candidate_admission_test"
assert url.username == "candidate_test"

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

print("ISOLATED_PAYMENT_TEST_DATABASE: PASS")

suffix = uuid.uuid4().hex[:20]

student_id = "pay-test-"+suffix
other_id = "pay-other-"+suffix

order_id = "egu_test_"+suffix

# All transactions below are local simulated
# payments. No provider order is created.

with SessionLocal() as db:

    baseline_records = db.scalar(
        select(func.count())
        .select_from(CandidateAdmissionRecord)
    )

    baseline_payments = db.scalar(
        select(func.count())
        .select_from(Payment)
    )

    assert baseline_records == 261778

    student = User(
        id=student_id,
        email=student_id+"@example.com",
        role="student"
    )

    other = User(
        id=other_id,
        email=other_id+"@example.com",
        role="student"
    )

    db.add_all([student,other])

    db.flush()

    prediction = Prediction(
        user_id=student.id,
        exam="KCET",
        rank=Decimal("15000.5"),
        category="GM",
        location="Bengaluru",
        budget="Any",
        interests=["Artificial Intelligence"],
        evidence_year=2026,
        round_no=2,
        quota="GENERAL"
    )

    db.add(prediction)
    db.flush()

    payment = Payment(
        user_id=student.id,
        prediction_id=prediction.id,
        order_id=order_id,
        amount_paise=settings.prediction_price_paise,
        status="PENDING"
    )

    db.add(payment)
    db.commit()

    prediction_id = prediction.id
    payment_id = payment.id

    student_token = make_token(student)
    other_token = make_token(other)

client = TestClient(app)

confirm = "/api/v1/payments/demo/confirm/"+order_id
verify = "/api/v1/payments/verify/"+order_id
retry = "/api/v1/payments/retry-report/"+prediction_id
detail = "/api/v1/predictions/"+prediction_id
pdf = "/api/v1/reports/"+prediction_id+"/pdf"


def login(token):

    client.cookies.clear()

    client.cookies.set(
        "eduguide_session",token
    )


def assert_persisted(status):

    with SessionLocal() as db:

        p = db.get(Prediction,prediction_id)

        payment = db.get(Payment,payment_id)

        assert payment.status == "PAID"

        assert p.status == status

        assert payment.amount_paise > 0

        assert db.scalar(
            select(func.count())
            .select_from(Payment)
            .where(
                Payment.prediction_id == prediction_id
            )
        ) == 1


assert client.post(retry).status_code == 401

login(other_token)

assert client.post(confirm).status_code == 404
assert client.post(retry).status_code == 404

login(student_token)

assert client.get(detail).status_code == 402

assert client.post(retry).status_code == 409

print("UNPAID_AND_CROSS_ACCOUNT_PROTECTION: PASS")

# Simulate a backend failure AFTER payment receipt.

with patch.object(
    service,
    "generate_result",
    side_effect=RuntimeError("Simulated report engine failure")
):

    result = client.post(confirm)

    assert result.status_code == 200, result.text

    assert result.json()["status"] == "PAID"

    assert result.json()["report_status"] == (
        "paid_pending_report"
    )

assert_persisted("paid_pending_report")

print("PAYMENT_SURVIVES_REPORT_FAILURE: PASS")

assert client.get(detail).status_code == 409
assert client.get(pdf).status_code == 409

response = client.post(
    "/api/v1/payments/create-order",
    json={"prediction_id":prediction_id}
)

assert response.status_code == 409, response.text

assert_persisted("paid_pending_report")

history = client.get("/api/v1/predictions")

assert history.status_code == 200

assert any(
    row["id"] == prediction_id
    and row["status"] == "paid_pending_report"
    for row in history.json()
)

print("SECOND_CHECKOUT_BLOCKED: PASS")
print("PENDING_REPORT_VISIBLE_IN_HISTORY: PASS")

# An empty report must not be treated as delivered.

with patch.object(
    service,
    "generate_result",
    return_value={
        "recommendations":[],
        "coverage_status":"NO_DATA"
    }
):

    response = client.post(retry)

    assert response.status_code == 200

    assert response.json()["report_status"] == (
        "paid_pending_report"
    )

assert_persisted("paid_pending_report")

print("EMPTY_REPORT_NOT_MARKED_READY: PASS")

# Test the existing report rendering contract
# with a clearly labelled synthetic fixture.

synthetic_result = {
    "version":"synthetic-payment-test",
    "is_demo":True,
    "source_years":[2025],
    "notice":"Synthetic test fixture only",
    "methodology":"Payment recovery test",
    "recommendations":[{
        "college":"Synthetic test college",
        "college_code":"TEST",
        "branch":"Computer Science",
        "branch_code":"CS",
        "quota":"GENERAL",
        "category":"GM",
        "closing_rank":20000,
        "year":2025,
        "round":"Round 2",
        "fit":"historically_within",
        "interest_note":"Synthetic test only",
        "interest_score":25,
        "source_url":None,
        "history":[]
    }]
}

with patch.object(
    service,
    "generate_result",
    return_value=synthetic_result
) as generate:

    result = client.post(retry)

    assert result.status_code == 200, result.text

    assert result.json()["report_status"] == "paid"

    assert result.json()["payment_required"] is False

    generate.assert_called_once()

assert_persisted("paid")

with SessionLocal() as db:

    original_result = db.get(
        Prediction,prediction_id
    ).result

    assert original_result == synthetic_result

print("SUCCESSFUL_REPORT_RETRY_WITHOUT_REPAYMENT: PASS")

# Duplicate callbacks must not overwrite a
# previously purchased report.

with patch.object(
    service,
    "generate_result",
    side_effect=AssertionError("Paid report was recomputed")
) as generate:

    assert client.post(confirm).status_code == 200

    assert client.post(retry).json()[
        "report_status"
    ] == "paid"

    assert client.post(verify).json()[
        "report_status"
    ] == "paid"

    generate.assert_not_called()

with SessionLocal() as db:

    assert db.get(
        Prediction,prediction_id
    ).result == original_result

print("DUPLICATE_PAYMENT_CONFIRMATION_IDEMPOTENT: PASS")
print("PURCHASED_REPORT_SNAPSHOT_PRESERVED: PASS")

response = client.get(detail)

assert response.status_code == 200, response.text

assert response.json()["result"]["is_demo"] is True

response = client.get(pdf)

assert response.status_code == 200, response.text

assert response.content.startswith(b"%PDF-")

print("EXISTING_REPORT_JSON_ACCESS: PASS")
print("EXISTING_PDF_DOWNLOAD: PASS")

login(other_token)

assert client.get(detail).status_code == 404
assert client.get(pdf).status_code == 404

print("PAID_REPORT_OWNERSHIP_PROTECTION: PASS")

with SessionLocal() as db:

    assert db.scalar(
        select(func.count())
        .select_from(CandidateAdmissionRecord)
    ) == baseline_records

    assert db.scalar(
        select(func.count())
        .select_from(Payment)
    ) == baseline_payments+1

client.close()
engine.dispose()

print("HISTORICAL_RECORDS_UNCHANGED: PASS")
print("SIMULATED_PAYMENTS_CREATED: 1")
print("ACTUAL_PAYMENT_PROVIDER_CALLS: 0")
print("REAL_MONEY_COLLECTED: 0")
print("SAFE_PAYMENT_V1: PASS")
