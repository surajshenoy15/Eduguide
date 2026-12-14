"""Roles and controls, live price, Cashfree checkout and refunds, and the transaction trail."""
import base64
import hashlib
import hmac
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.client_info import describe_device
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.models import AppSetting, Payment, Prediction, Refund, User
from app.integrations import cashfree
from test_student_flow import accept_current_legal, student_login

API = "/api/v1"
ROOT = {"email": "root-test@example.com", "password": "StrongTestPassword123!"}


@pytest.fixture(autouse=True, scope="module")
def leave_no_trace(client):
    from app.core import otp_store
    before = {k: dict(v) for k, v in otp_store._mem.items() if k.startswith("rate:")}
    yield
    for key in [k for k in otp_store._mem if k.startswith("rate:")]:
        del otp_store._mem[key]
    otp_store._mem.update(before)
    client.cookies.clear()
    with SessionLocal() as db:
        for row in db.scalars(select(AppSetting)):
            db.delete(row)
        db.commit()


@pytest.fixture(autouse=True)
def fresh_limits():
    from app.core import otp_store
    for key in [k for k in otp_store._mem if k.startswith("rate:") or k.startswith("cool")]:
        otp_store._mem.pop(key, None)


def root(client):
    client.cookies.clear()
    assert client.post(f"{API}/auth/admin/login", json=ROOT).status_code == 200


def add_admin(client, email, permissions, role="admin"):
    """Super admin adds someone, who then chooses a password from the link. Ends signed in as them."""
    root(client)
    r = client.post(f"{API}/admin/staff", json={"email": email, "name": "Test Person", "role": role, "permissions": permissions})
    assert r.status_code == 201, r.text
    token = r.json()["invite"]["link"].split("#")[1]
    client.cookies.clear()
    assert client.post(f"{API}/auth/admin/setup/check", json={"token": token}).json()["email"] == email
    done = client.post(f"{API}/auth/admin/setup", json={"token": token, "password": "a-long-password"})
    assert done.status_code == 200, done.text
    return r.json()["id"], token


def checkout(client, email):
    """A student opens checkout; returns (prediction id, order response)."""
    client.cookies.clear()
    student_login(client, email)
    draft = client.post(f"{API}/predictions/draft", json={"exam": "KCET", "rank": 18000, "category": "GM",
                                                          "interests": [], "location": "Any", "budget": "Any"})
    accept_current_legal(client, draft.json()["id"])
    order = client.post(f"{API}/payments/create-order", json={"prediction_id": draft.json()["id"], "phone": "9876543210"})
    assert order.status_code == 200, order.text
    return draft.json()["id"], order.json()


# ---------- roles ----------

def test_controls_decide_what_an_admin_can_open(client):
    staff_id, token = add_admin(client, "limited@example.org", ["payments"])
    me = client.get(f"{API}/auth/admin/me").json()["user"]
    assert me["role"] == "admin" and me["permissions"] == ["payments"]
    assert client.get(f"{API}/admin/payments").status_code == 200
    for path in ("students", "logs", "pricing", "system", "staff", "trends", "data/imports"):
        assert client.get(f"{API}/admin/{path}").status_code == 403, path
    assert client.get(f"{API}/admin/overview").json()["revenue_inr"] is not None
    # a setup link works once
    assert client.post(f"{API}/auth/admin/setup", json={"token": token, "password": "another-password"}).status_code == 400

    root(client)
    client.put(f"{API}/admin/staff/{staff_id}", json={"permissions": ["students"]})
    client.cookies.clear()
    client.post(f"{API}/auth/admin/login", json={"email": "limited@example.org", "password": "a-long-password"})
    assert client.get(f"{API}/admin/students").status_code == 200
    assert client.get(f"{API}/admin/payments").status_code == 403
    assert client.get(f"{API}/admin/overview").json()["revenue_inr"] is None


def test_deactivating_signs_out_at_once(client):
    staff_id, _ = add_admin(client, "leaver@example.org", ["payments"])
    session = dict(client.cookies)
    root(client)
    assert client.put(f"{API}/admin/staff/{staff_id}", json={"is_active": False}).json()["is_active"] is False
    client.cookies.clear()
    client.cookies.update(session)
    assert client.get(f"{API}/admin/payments").status_code == 401
    client.cookies.clear()
    login = client.post(f"{API}/auth/admin/login", json={"email": "leaver@example.org", "password": "a-long-password"})
    assert login.status_code == 403 and "deactivated" in login.json()["detail"]


def test_only_super_admins_manage_staff_and_one_always_remains(client):
    add_admin(client, "everything@example.org", ["payments", "refunds", "students", "pricing", "logs", "data", "research", "system"])
    assert client.get(f"{API}/admin/staff").status_code == 403
    root(client)
    team = client.get(f"{API}/admin/staff").json()["staff"]
    me = next(s for s in team if s["is_you"])
    assert client.put(f"{API}/admin/staff/{me['id']}", json={"is_active": False}).status_code == 409
    assert client.put(f"{API}/admin/staff/{me['id']}", json={"role": "admin"}).status_code == 409
    assert me["last_login"]["device"]


def test_deactivated_student_cannot_sign_in(client):
    client.cookies.clear()
    user = student_login(client, "blocked-student@example.org")
    root(client)
    assert client.put(f"{API}/admin/students/{user['id']}/status", json={"is_active": False}).status_code == 200
    client.cookies.clear()
    code = client.post(f"{API}/auth/otp/request", json={"email": "blocked-student@example.org"}).json()["demo_code"]
    assert client.post(f"{API}/auth/otp/verify", json={"email": "blocked-student@example.org", "code": code}).status_code == 403


def test_setup_link_is_not_a_session(client):
    root(client)
    link = client.post(f"{API}/admin/staff", json={"email": "link@example.org", "name": "Link Person", "role": "super_admin"}).json()["invite"]["link"]
    client.cookies.clear()
    token = link.split("#")[1]
    client.cookies.set("eduguide_session", token)
    client.cookies.set("eduguide_console", token)
    assert client.get(f"{API}/auth/me").status_code == 401
    assert client.get(f"{API}/auth/admin/me").status_code == 401
    client.cookies.clear()


# ---------- price ----------

def test_price_change_reaches_site_chatbot_and_checkout(client):
    root(client)
    assert client.put(f"{API}/admin/pricing", json={"price_inr": 0}).status_code == 422
    changed = client.put(f"{API}/admin/pricing", json={"price_inr": 30, "note": "Season offer"}).json()
    assert changed["price_inr"] == 30 and changed["history"][0]["from"] == 49 and changed["history"][0]["by"] == ROOT["email"]
    assert client.get(f"{API}/config/public").json()["price_inr"] == 30
    answer = client.post(f"{API}/assistant/chat", json={"messages": [{"role": "user", "content": "how much does a report cost"}]}).text
    assert "₹30" in answer and "{price}" not in answer

    report, order = checkout(client, "price-student@example.org")
    assert order["amount_inr"] == 30
    student = dict(client.cookies)
    root(client)
    client.put(f"{API}/admin/pricing", json={"price_inr": 49})
    client.cookies.clear()
    client.cookies.update(student)
    again = client.post(f"{API}/payments/create-order", json={"prediction_id": report, "phone": "9876543210"}).json()
    assert again["amount_inr"] == 49 and again["order_id"] != order["order_id"]
    with SessionLocal() as db:
        assert db.scalar(select(Payment).where(Payment.order_id == order["order_id"])).status == "CLOSED"


# ---------- Cashfree ----------

class FakeCashfree:
    """Answers like Cashfree's sandbox and remembers what it was asked."""
    def __init__(self):
        self.calls, self.refund_status, self.lose_reply, self.refuse = [], "PENDING", False, None
        self.refunds = {}

    def __call__(self, request: httpx.Request):
        body = json.loads(request.content) if request.content else None
        path = request.url.path.removeprefix("/pg")
        self.calls.append((request.method, path, body, request.headers))
        if request.method == "POST" and path == "/orders":
            return httpx.Response(200, json={"cf_order_id": "cf1", "order_status": "ACTIVE", "payment_session_id": "session_x"})
        if path.endswith("/payments"):
            return httpx.Response(200, json=[
                {"payment_status": "FAILED", "payment_message": "Insufficient funds", "payment_time": "2026-12-12T10:00:00+05:30"},
                {"payment_status": "SUCCESS", "cf_payment_id": 555, "bank_reference": "UTR123", "payment_group": "upi",
                 "payment_method": {"upi": {"channel": "link", "upi_id": "student.name@okaxis"}}}])
        if request.method == "POST" and path.endswith("/refunds"):
            if self.refuse:
                return httpx.Response(400, json={"message": self.refuse})
            self.refunds[body["refund_id"]] = body
            if self.lose_reply:
                raise httpx.ReadTimeout("lost")
            return httpx.Response(200, json={"cf_refund_id": "rfnd_9", "refund_id": body["refund_id"], "refund_status": self.refund_status})
        if "/refunds/" in path:
            refund_id = path.rsplit("/", 1)[1]
            if refund_id not in self.refunds:
                return httpx.Response(404, json={"message": "refund not found"})
            return httpx.Response(200, json={"cf_refund_id": "rfnd_9", "refund_id": refund_id, "refund_status": self.refund_status, "refund_arn": "ARN77"})
        return httpx.Response(200, json={"order_status": "TERMINATED"})


@pytest.fixture
def gateway(monkeypatch):
    settings = get_settings()
    for key, value in {"cashfree_client_id": "test-id", "cashfree_client_secret": "test-secret", "cashfree_environment": "sandbox"}.items():
        monkeypatch.setattr(settings, key, value)
    fake = FakeCashfree()
    real = httpx.Client
    monkeypatch.setattr(cashfree.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake), **kw))
    return fake


def webhook(client, event, data):
    raw = json.dumps({"type": event, "data": data}).encode()
    signature = base64.b64encode(hmac.new(b"test-secret", b"123" + raw, hashlib.sha256).digest()).decode()
    return client.post(f"{API}/payments/webhook", content=raw,
                       headers={"x-webhook-timestamp": "123", "x-webhook-signature": signature, "content-type": "application/json"})


def pay(client, email):
    report, order = checkout(client, email)
    assert order["payment_session_id"] == "session_x"
    data = {"order": {"order_id": order["order_id"], "order_amount": order["amount_inr"], "order_currency": "INR"},
            "payment": {"payment_status": "SUCCESS", "cf_payment_id": 555}}
    for _ in range(2):      # Cashfree repeats webhooks
        assert webhook(client, "PAYMENT_SUCCESS_WEBHOOK", data).status_code == 200
    return report, order["order_id"], data


def test_sandbox_keys_turn_on_real_checkout_but_demo_never_takes_real_money(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "cashfree_client_id", "x")
    monkeypatch.setattr(settings, "cashfree_client_secret", "y")
    assert not settings.payment_simulated and settings.test_payments
    monkeypatch.setattr(settings, "cashfree_environment", "production")
    assert settings.payment_simulated


def test_full_refund_goes_back_once_and_is_fully_recorded(client, gateway):
    report, order_id, paid = pay(client, "refund-student@example.org")
    student = dict(client.cookies)
    root(client)
    detail = client.get(f"{API}/admin/payments/{order_id}").json()
    assert detail["status"] == "PAID" and detail["method"] == "UPI" and detail["bank_reference"] == "UTR123"
    assert "student.name" not in json.dumps(detail) and detail["gateway"]["method_details"]["upi"].endswith("@okaxis")
    assert [e["event"] for e in detail["events"]].count("payment_succeeded") == 1

    after = client.post(f"{API}/admin/payments/{order_id}/refund", json={"reason": "Student asked", "close_report": True}).json()
    method, path, body, headers = next(c for c in gateway.calls if c[0] == "POST" and c[1].endswith("/refunds"))
    assert path == f"/orders/{order_id}/refunds" and body["refund_amount"] == 49 and headers["x-idempotency-key"] == body["refund_id"]
    assert after["refunds"][0]["status"] == "PENDING" and after["refundable_inr"] == 0 and after["status"] == "PAID"
    # nothing left to refund while the first is in progress
    assert client.post(f"{API}/admin/payments/{order_id}/refund", json={"reason": "again"}).status_code == 409

    notice = {"refund": {"refund_id": body["refund_id"], "cf_refund_id": "rfnd_9", "refund_status": "SUCCESS", "refund_arn": "ARN77"}}
    for _ in range(3):
        assert webhook(client, "REFUND_STATUS_WEBHOOK", notice).status_code == 200
    webhook(client, "PAYMENT_SUCCESS_WEBHOOK", paid)        # a late success notice must not undo the refund
    done = client.get(f"{API}/admin/payments/{order_id}").json()
    assert done["status"] == "REFUNDED" and done["refunded_inr"] == 49 and done["refunds"][0]["by"] == ROOT["email"]
    events = [e["event"] for e in done["events"]]
    assert events.count("refund_completed") == 1 and {"order_created", "details_captured", "refund_requested"} <= set(events)
    requested = next(e for e in done["events"] if e["event"] == "refund_requested")
    assert requested["device"] and requested["ip"] and requested["actor"] == ROOT["email"]
    assert client.get(f"{API}/admin/payments").json()["totals"]["refunded_inr"] >= 49
    client.cookies.clear()
    client.cookies.update(student)
    assert client.get(f"{API}/predictions/{report}").status_code == 410


def test_partial_refund_lost_reply_and_refusal(client, gateway):
    report, order_id, _ = pay(client, "partial-student@example.org")
    student = dict(client.cookies)
    root(client)
    url = f"{API}/admin/payments/{order_id}"
    assert client.post(f"{url}/refund", json={"amount_inr": 500, "reason": "too much"}).status_code == 422

    gateway.refuse = "Refund amount exceeds balance"
    failed = client.post(f"{url}/refund", json={"amount_inr": 10, "reason": "goodwill"}).json()
    assert failed["refunds"][0]["status"] == "FAILED" and "balance" in failed["refunds"][0]["message"] and failed["refundable_inr"] == 49

    gateway.refuse, gateway.lose_reply, gateway.refund_status = None, True, "SUCCESS"
    waiting = client.post(f"{url}/refund", json={"amount_inr": 10, "reason": "goodwill"}).json()
    assert waiting["refunds"][0]["status"] == "PENDING" and waiting["refundable_inr"] == 39
    checked = client.post(f"{url}/refund/{waiting['refunds'][0]['refund_id']}/check").json()
    assert checked["refunds"][0]["status"] == "SUCCESS" and checked["status"] == "PART_REFUNDED" and checked["refunded_inr"] == 10
    client.cookies.clear()
    client.cookies.update(student)
    assert client.get(f"{API}/predictions/{report}").status_code == 200      # a part refund keeps the report


def test_refund_needs_its_own_control_and_webhooks_need_a_signature(client, gateway):
    _, order_id, _ = pay(client, "guarded-student@example.org")
    add_admin(client, "viewer@example.org", ["payments"])
    assert client.get(f"{API}/admin/payments/{order_id}").json()["can_refund"] is False
    assert client.post(f"{API}/admin/payments/{order_id}/refund", json={"reason": "not allowed"}).status_code == 403
    forged = client.post(f"{API}/payments/webhook", json={"type": "REFUND_STATUS_WEBHOOK"}, headers={"x-webhook-signature": "x", "x-webhook-timestamp": "1"})
    assert forged.status_code == 401
    with SessionLocal() as db:
        payment = db.scalar(select(Payment).where(Payment.order_id == order_id))
        assert not db.scalar(select(Refund).where(Refund.payment_id == payment.id))


def test_failed_attempts_are_recorded(client, gateway):
    _, order = checkout(client, "declined-student@example.org")
    webhook(client, "PAYMENT_FAILED_WEBHOOK", {"order": {"order_id": order["order_id"]}, "payment": {"payment_status": "FAILED"},
                                               "error_details": {"error_description": "Bank declined the payment"}})
    root(client)
    detail = client.get(f"{API}/admin/payments/{order['order_id']}").json()
    assert detail["status"] == "PENDING"
    assert any(e["event"] == "payment_failed" and "declined" in e["message"] for e in detail["events"])


# ---------- My list and Compare ----------

def test_my_list_pdf_keeps_the_students_order(client):
    report, order = checkout(client, "list-student@example.org")
    client.post(f"{API}/payments/demo/confirm/{order['order_id']}")
    rows = client.get(f"{API}/predictions/{report}").json()["result"]["recommendations"]
    assert rows[0]["display"]["band"] in ("Long shot", "Reach", "Target", "Safer") and rows[0]["display"]["college"]
    ids = [r["programme_id"] for r in rows][:3][::-1]
    pdf = client.post(f"{API}/reports/{report}/list-pdf", json={"programme_ids": ids})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and len(pdf.content) > 2000
    assert client.post(f"{API}/reports/{report}/list-pdf", json={"programme_ids": ["nope"]}).status_code == 422


def test_ask_ai_compares_the_chosen_seats(client):
    seats = [{"college": "Alpha College", "code": "E001", "branch": "Computer Science", "city": "Mysuru", "last_cutoff": 20000, "last_year": 2026, "band": "Safer"},
             {"college": "Beta College", "code": "E002", "branch": "Computer Science", "city": "Bengaluru", "last_cutoff": 8000, "last_year": 2026, "band": "Reach"}]
    r = client.post(f"{API}/assistant/chat", json={"messages": [{"role": "user", "content": "Which suits me better?"}],
                                                   "compare": {"exam": "KCET", "rank": 9629, "category": "GM", "seats": seats}})
    assert r.status_code == 200 and "put **Beta College (E002)** first" in r.text and "Alpha College" in r.text and "8,000" in r.text


@pytest.mark.parametrize("ua,expected", [
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36", "Chrome 142 on Windows, computer"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1", "Safari 18 on iPhone, phone"),
    ("Mozilla/5.0 (Linux; Android 14; SM-A146B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Mobile Safari/537.36", "Chrome 141 on Android 14 (SM-A146B), phone"),
    ("curl/8.5.0", "curl/8.5.0"), ("", "Unknown device")])
def test_device_names(ua, expected):
    assert describe_device(ua) == expected


def test_staff_actions_are_listed_once_with_device(client):
    root(client)
    client.post(f"{API}/admin/staff", json={"email": "once@example.org", "name": "Listed Once", "role": "admin", "permissions": ["logs"]})
    items = client.get(f"{API}/admin/logs", params={"category": "admin", "q": "once@example.org"}).json()["items"]
    added = [i for i in items if i["event"] == "staff_added"]
    assert len(added) == 1 and added[0]["device"]
