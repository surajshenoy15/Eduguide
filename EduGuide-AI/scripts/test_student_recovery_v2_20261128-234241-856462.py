import os
import uuid
import hashlib

from pathlib import Path
from decimal import Decimal
from time import perf_counter

from sqlalchemy import select,func,text
from sqlalchemy.engine import make_url

from fastapi.testclient import TestClient

import pypdfium2 as pdfium

from app.core.config import get_settings
from app.core.database import engine,SessionLocal
from app.core.security import make_token

from app.core.models import (
    User,
    Prediction,
    Payment,
    LegalDocument,
    CandidateAdmissionRecord
)

from app.features.legal.routes import selected_document

from app.features.predictions.student_intelligence import (
    enabled,
    VERSION
)

from app.main import app

settings = get_settings()

url = make_url(settings.database_url)

assert settings.demo
assert enabled()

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

suffix = uuid.uuid4().hex[:20]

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
        id="report-"+suffix,
        email="report-"+suffix+"@example.com",
        role="student"
    )

    db.add(student)

    # Create only clearly labelled local test
    # legal drafts if none already exist.

    for kind in ["terms","privacy"]:

        if selected_document(db,kind) is None:

            content = (
                "DRAFT DEVELOPMENT TEST ONLY. "
                "This fixture exists exclusively to test "
                "EduGuide's local consent workflow. "
                "It is not an approved public policy."
            )

            db.add(LegalDocument(
                kind=kind,
                version="local-"+suffix+"-demo",
                title="Local test "+kind,
                content=content,
                status="draft",
                content_hash=hashlib.sha256(
                    content.encode()
                ).hexdigest()
            ))

    db.commit()

    student_id = student.id
    token = make_token(student)

client = TestClient(app)

base = "/api/v1"

coverage_url = base+"/predictions/coverage"

documents = client.get(
    base+"/legal/documents"
)

assert documents.status_code == 200, documents.text

legal = documents.json()["documents"]

# ==========================================
# 8. Anonymous preflight and budget protection
# ==========================================

kcet = {
    "exam":"KCET",
    "rank":"15000.5",
    "category":"GM",
    "evidence_year":2026,
    "round_no":1,
    "quota":"GENERAL",
    "location":"Bengaluru",
    "budget":"Any",
    "interests":["Artificial Intelligence"]
}

comedk = {
    **kcet,
    "exam":"COMEDK",
    "rank":"15000"
}

budget_test = client.post(
    coverage_url,
    json={
        **kcet,
        "budget":"Below \u20b91 lakh"
    }
)

assert budget_test.status_code == 200

assert budget_test.json()["can_continue"] is False

assert budget_test.json()["excluded_unknown_fee"] > 0

print("UNKNOWN_KCET_FEE_CHECKOUT_PROTECTION: PASS")

for data in [comedk,kcet]:

    response = client.post(
        coverage_url,json=data
    )

    assert response.status_code == 200, response.text

    coverage = response.json()

    assert coverage["can_continue"]

    assert coverage["production_approved"] is False

    assert coverage["payment_allowed"] is False

    assert coverage["target_year"] == 2027

    assert coverage["target_round"] == 1

    print(
        "ANONYMOUS_STUDENT_PREFLIGHT:",
        data["exam"],
        coverage["matching_programmes"]
    )

print("ANONYMOUS_COVERAGE: PASS")

# ==========================================
# 9. Complete two real local student journeys
# ==========================================

client.cookies.set(
    "eduguide_session",token
)

reports = []

for data in [comedk,kcet]:

    response = client.post(
        base+"/predictions/draft",
        json=data
    )

    assert response.status_code == 201, response.text

    prediction_id = response.json()["id"]

    # Consent required before checkout.

    response = client.post(
        base+"/payments/create-order",
        json={"prediction_id":prediction_id}
    )

    assert response.status_code == 409, response.text

    receipt = client.post(
        base+"/legal/acceptances",
        json={
            "prediction_id":prediction_id,
            "terms_version":legal["terms"]["version"],
            "privacy_version":legal["privacy"]["version"],
            "terms_accepted":True,
            "disclaimer_ack":True,
            "optional_email_opt_in":False
        }
    )

    assert receipt.status_code == 201, receipt.text

    response = client.post(
        base+"/payments/create-order",
        json={"prediction_id":prediction_id}
    )

    assert response.status_code == 200, response.text

    order = response.json()

    assert order["demo"] is True

    order_id = order["order_id"]

    # Repeated checkout must reuse the same order.

    repeated = client.post(
        base+"/payments/create-order",
        json={"prediction_id":prediction_id}
    )

    assert repeated.status_code == 200

    assert repeated.json()["order_id"] == order_id

    started = perf_counter()

    confirmed = client.post(
        base+"/payments/demo/confirm/"+order_id
    )

    elapsed = round(
        perf_counter()-started,3
    )

    assert confirmed.status_code == 200, confirmed.text

    assert confirmed.json()["status"] == "PAID"

    assert confirmed.json()["report_status"] == (
        "paid"
    ), confirmed.text

    detail_url = (
        base+"/predictions/"+prediction_id
    )

    report = client.get(detail_url)

    assert report.status_code == 200, report.text

    result = report.json()["result"]

    assert result["version"] == VERSION

    assert result["candidate_data"] is True

    assert result["preview_only"] is True

    assert result["production_approved"] is False

    assert result["payment_allowed"] is False

    assert result["target_year"] == 2027

    rows = result["recommendations"]

    assert len(rows) >= 2

    assert len(rows) <= 40

    assert len({
        row["programme_id"] for row in rows
    }) == len(rows)

    assert result["student_selection_policy"] == (
        "REFERENCE_YEAR_ROUND_EVIDENCE_REQUIRED"
    )

    for row in rows:

        history = row["historical_observations"]

        assert any(
            observation["year"] == data["evidence_year"]
            and observation["round"] == data["round_no"]
            for observation in history
        )

        if len(history) < 2:

            assert row["experimental_estimate"] is None

            assert row["method"] == (
                "INSUFFICIENT_COMPARABLE_HISTORY"
            )

        else:

            assert row["experimental_estimate"] is not None

    # The archived KCET selection contains
    # genuinely comparable multi-year identities.

    if data["exam"] == "KCET":

        assert any(
            row["experimental_estimate"] is not None
            for row in rows
        )

    print(
        "REFERENCE_YEAR_COHORT:",
        data["exam"],
        "| ELIGIBLE:",
        result["reference_year_programmes"],
        "| OLDER_ONLY_EXCLUDED:",
        result["excluded_older_only_programmes"],
        "| ESTIMATES:",
        sum(
            row["experimental_estimate"] is not None
            for row in rows
        )
    )

    for row in rows:

        assert row["city"] == "Bengaluru"

        assert row["category"] == data["category"]

        assert row["quota"] == data["quota"]

        assert row["admission_probability"] is None

        assert row["placement_percentage"] is None

        assert row["current_vacancies"] is None

        historical = max(
            row["historical_observations"],
            key=lambda x:(x["year"],x["round"])
        )

        assert Decimal(
            row["closing_rank_exact"]
        ) == Decimal(
            historical["closing_rank"]
        )

        assert row["year"] < result["target_year"]

        assert row["historical_source_references"]

        if data["exam"] == "KCET":

            assert row["fee_evidence"] is None

    if data["exam"] == "COMEDK":

        assert any(
            row["fee_evidence"] is not None
            for row in rows
        )

    with SessionLocal() as db:

        saved = db.get(Prediction,prediction_id)

        assert saved.status == "paid"

        assert Decimal(str(saved.rank)) == Decimal(
            data["rank"]
        )

        original_snapshot = saved.result

        assert db.scalar(
            select(func.count())
            .select_from(Payment)
            .where(
                Payment.prediction_id == prediction_id
            )
        ) == 1

    # Verify actual PDF bytes and extracted content.

    pdf = client.get(
        base+"/reports/"+prediction_id+"/pdf"
    )

    assert pdf.status_code == 200, pdf.text[:500]

    assert pdf.content.startswith(b"%PDF-")

    document = pdfium.PdfDocument(pdf.content)

    texts = []

    try:

        for i in range(len(document)):

            page = document[i]

            textpage = page.get_textpage()

            try:

                texts.append(
                    textpage.get_text_range()
                )

            finally:

                textpage.close()
                page.close()

        pages = len(document)

    finally:

        document.close()

    extracted = " ".join(
        " ".join(texts).split()
    )

    assert "DEVELOPMENT ONLY" in extracted
    assert "Experimental forecast:" in extracted

    if any(
        row["experimental_estimate"] is None
        for row in rows
    ):

        assert "Insufficient comparable history" in extracted

    if data["exam"] == "COMEDK":

        assert "Listed annual fee: INR" in extracted
        assert "Fee source:" in extracted

        print("COMEDK_PDF_FEE_EVIDENCE: PASS")
    assert "Historical closing rank:" in extracted
    assert "Forecast target: 2027 Round 1" in extracted
    assert "admission is not guaranteed" in extracted.lower()

    assert extracted.count(
        "Historical closing rank:"
    ) == len(rows)

    # Preserve generated reports for visual inspection.

    Path(
        "/tmp/"+data["exam"]+"-student-report.pdf"
    ).write_bytes(pdf.content)

    # Duplicate payment confirmation cannot
    # alter the purchased recommendation snapshot.

    duplicate = client.post(
        base+"/payments/demo/confirm/"+order_id
    )

    assert duplicate.status_code == 200

    with SessionLocal() as db:

        assert db.get(
            Prediction,prediction_id
        ).result == original_snapshot

    # Existing shortlist and comparison workflow.

    ids = [
        rows[0]["programme_id"],
        rows[1]["programme_id"]
    ]

    shortlist = client.put(
        detail_url+"/shortlist",
        json={"programme_ids":ids}
    )

    assert shortlist.status_code == 200, shortlist.text

    assert shortlist.json()["programme_ids"] == ids

    comparison = client.post(
        detail_url+"/compare",
        json={"programme_ids":ids}
    )

    assert comparison.status_code == 200

    assert comparison.json()["count"] == 2

    assert client.post(
        base+"/payments/create-order",
        json={"prediction_id":prediction_id}
    ).status_code == 409

    print(
        "STUDENT_REPORT:",
        data["exam"],
        "| RECOMMENDATIONS:",len(rows),
        "| ESTIMATES:",sum(
            row["experimental_estimate"] is not None
            for row in rows
        ),
        "| FEE_EVIDENCE:",sum(
            bool(row["fee_evidence"])
            for row in rows
        ),
        "| CAREER_LINKED:",sum(
            bool(row["career_evidence"])
            for row in rows
        ),
        "| PDF_PAGES:",pages,
        "| CONFIRM_HTTP_SECONDS:",elapsed
    )

    print(
        "CAREER_STATUS:",
        data["exam"],
        result["career_evidence_status"]
    )

    reports.append(prediction_id)

print("LEGAL_CONSENT_ENFORCEMENT: PASS")
print("ACTUAL_SIMULATED_CHECKOUT: PASS")
print("REAL_HISTORICAL_CANDIDATE_REPORTS: PASS")
print("HISTORICAL_AND_FORECAST_SEPARATION: PASS")
print("PDF_CONTENT_VERIFICATION: PASS")
print("SHORTLIST_AND_COMPARISON: PASS")
print("IMMUTABLE_REPORT_RETRY: PASS")

# ==========================================
# 10. Report ownership and feature gate
# ==========================================

with SessionLocal() as db:

    other = User(
        id="other-"+suffix,
        email="other-"+suffix+"@example.com",
        role="student"
    )

    db.add(other)
    db.commit()

    other_token = make_token(other)

client.cookies.clear()

client.cookies.set(
    "eduguide_session",other_token
)

for identifier in reports:

    assert client.get(
        base+"/predictions/"+identifier
    ).status_code == 404

    assert client.get(
        base+"/reports/"+identifier+"/pdf"
    ).status_code == 404

print("CROSS_STUDENT_REPORT_PROTECTION: PASS")

os.environ[
    "EDUGUIDE_ENABLE_UNIFIED_STUDENT_DEMO"
] = "0"

assert not enabled()

print("EXPLICIT_DEMO_FEATURE_GATE: PASS")

with SessionLocal() as db:

    assert db.scalar(
        select(func.count())
        .select_from(CandidateAdmissionRecord)
    ) == baseline_records

    assert db.scalar(
        select(func.count())
        .select_from(Payment)
    ) == baseline_payments+2

print("HISTORICAL_RECORDS_UNCHANGED: PASS")
print("SIMULATED_PAYMENTS_CREATED: 2")
print("CASHFREE_PROVIDER_CALLS: 0")
print("REAL_MONEY_COLLECTED: 0")

client.close()
engine.dispose()

print("REFERENCE_YEAR_SELECTION: PASS")
print("INSUFFICIENT_HISTORY_HANDLING: PASS")
print("UNIFIED_STUDENT_REPORT_V1: PASS")
print("UNIFIED_STUDENT_RECOVERY_V2: PASS")
