"""Separate student and staff sign-ins, server-side sessions, and no way to a report without paying."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import sessions
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.models import Payment, Prediction, User, UserSession
from test_student_flow import accept_current_legal, student_login
from test_super_admin import API, ROOT, checkout, fresh_limits, leave_no_trace, root  # noqa: F401

STUDENT, STAFF = "eduguide_session", "eduguide_console"


def staff_row(email):
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.email == email, User.role != "student")).id


# ---------- one email, two accounts ----------

def test_same_email_can_be_a_student_and_a_super_admin(client):
    client.cookies.clear()
    email = "both-sides@example.org"
    student = student_login(client, email)
    client.cookies.clear()
    root(client)
    made = client.post(f"{API}/admin/staff", json={"email": email, "name": "Both Sides", "role": "super_admin"})
    assert made.status_code == 201, made.text
    assert made.json()["id"] != student["id"]
    assert client.post(f"{API}/admin/staff", json={"email": email, "name": "Again", "role": "admin"}).status_code == 409

    # the emailed student code still opens only the student account
    from app.core import otp_store
    otp_store._mem.pop("otp:" + email, None)
    client.cookies.clear()
    again = student_login(client, email)
    assert again["id"] == student["id"] and again["role"] == "student"
    assert client.get(f"{API}/admin/staff").status_code == 404

    # blocking the student leaves the staff account working
    token = made.json()["invite"]["link"].split("#")[1]
    assert client.post(f"{API}/auth/admin/setup", json={"token": token, "password": "a-long-password"}).status_code == 200
    assert client.put(f"{API}/admin/students/{student['id']}/status", json={"is_active": False}).status_code == 200
    assert client.get(f"{API}/auth/admin/me").status_code == 200
    assert client.get(f"{API}/auth/me").status_code == 401


def test_console_sign_in_does_not_sign_in_to_the_website(client):
    root(client)
    assert client.get(f"{API}/auth/admin/me").json()["user"]["role"] == "super_admin"
    assert client.get(f"{API}/auth/me").status_code == 401
    student_login(client, "side-by-side@example.org")       # both at once, in one browser
    assert client.get(f"{API}/auth/me").json()["user"]["email"] == "side-by-side@example.org"
    assert client.get(f"{API}/auth/admin/me").json()["user"]["email"] == ROOT["email"]
    client.post(f"{API}/auth/logout", json={})
    assert client.get(f"{API}/auth/me").status_code == 401
    assert client.get(f"{API}/auth/admin/me").status_code == 200


# ---------- sessions ----------

def test_cookies_are_locked_down_and_only_a_hash_is_stored(client, monkeypatch):
    client.cookies.clear()
    r = client.post(f"{API}/auth/admin/login", json=ROOT)
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(STAFF + "=") and "HttpOnly" in cookie and "SameSite=strict" in cookie and "Max-Age" not in cookie
    token = client.cookies[STAFF]
    with SessionLocal() as db:
        stored = db.scalars(select(UserSession.token_hash)).all()
    assert token not in stored and sessions._digest(token) in stored
    monkeypatch.setattr(get_settings(), "cookie_secure", True)
    assert sessions.cookie_name("student") == "__Host-eduguide_session"


def test_signing_out_kills_the_cookie_for_good(client):
    root(client)
    copied = client.cookies[STAFF]
    client.post(f"{API}/auth/admin/logout", json={})
    client.cookies.clear()
    client.cookies.set(STAFF, copied)
    assert client.get(f"{API}/auth/admin/me").status_code == 401


def test_idle_and_old_sessions_expire(client):
    for field, back in (("last_seen_at", timedelta(hours=2)), ("expires_at", timedelta(seconds=1))):
        root(client)
        with SessionLocal() as db:
            row = db.scalar(select(UserSession).where(UserSession.token_hash == sessions._digest(client.cookies[STAFF])))
            setattr(row, field, sessions.now() - back)
            db.commit()
        assert client.get(f"{API}/auth/admin/me").status_code == 401, field


def test_super_admin_sees_and_ends_devices(client):
    root(client)
    me = staff_row(ROOT["email"])
    other = client.cookies[STAFF]
    client.cookies.clear()
    root(client)
    rows = client.get(f"{API}/admin/staff/{me}/sessions").json()["sessions"]
    assert sum(s["current"] for s in rows) == 1 and all(s["device"] for s in rows)
    with SessionLocal() as db:
        target = db.scalar(select(UserSession.id).where(UserSession.token_hash == sessions._digest(other)))
    left = client.post(f"{API}/admin/staff/{me}/sessions/{target}/end", json={}).json()["sessions"]
    assert target not in [s["id"] for s in left]
    client.cookies.clear()
    client.cookies.set(STAFF, other)
    assert client.get(f"{API}/auth/admin/me").status_code == 401


def test_student_can_sign_out_other_devices(client):
    client.cookies.clear()
    student_login(client, "two-phones@example.org")
    first = client.cookies[STUDENT]
    from app.core import otp_store
    otp_store._mem.pop("otp:two-phones@example.org", None)
    client.cookies.clear()
    student_login(client, "two-phones@example.org")
    assert len(client.get(f"{API}/auth/sessions").json()["sessions"]) == 2
    assert client.post(f"{API}/auth/sessions/end-others", json={}).json()["ended"] == 1
    assert client.get(f"{API}/auth/me").status_code == 200
    client.cookies.clear()
    client.cookies.set(STUDENT, first)
    assert client.get(f"{API}/auth/me").status_code == 401


# ---------- nothing to find, nothing to bypass ----------

def test_endpoints_are_not_advertised(client):
    client.cookies.clear()
    for path in ("/docs", "/redoc", "/openapi.json", f"{API}/admin/staff", f"{API}/admin/payments", f"{API}/admin/nothing-here"):
        assert client.get(path).status_code == 404, path
    config = client.get(f"{API}/config/public")
    assert set(config.json()) == {"price_inr", "payment_simulated"}
    assert config.headers["cache-control"] == "no-store" and config.headers["x-content-type-options"] == "nosniff"


def test_every_private_endpoint_refuses_strangers(client):
    """Walks the whole API, so a new endpoint added without a login check fails here."""
    from app.main import app
    public = ("/auth/otp", "/auth/admin/login", "/auth/admin/setup", "/auth/logout", "/auth/admin/logout", "/predictions/simple/locations",
              "/predictions/simple/options", "/predictions/simple/coverage", "/predictions/coverage", "/payments/webhook", "/career/",
              "/legal/documents", "/guide", "/assistant/", "/health", "/api/v1/config/public")
    still_private = ("/career/updates",)
    guards = {"current_user", "current_staff"}

    def names(dependant):
        found = set()
        for d in dependant.dependencies:
            found |= {getattr(d.call, "__name__", "")} | names(d)
        return found

    def walk(routes):
        for route in routes:
            inner = getattr(route, "original_router", None) or getattr(route, "router", None)
            if hasattr(route, "dependant"):
                yield route
            elif inner is not None:
                yield from walk(inner.routes)

    seen = 0
    for route in walk(app.routes):
        seen += 1
        path = route.path if route.path == "/api/v1/config/public" else route.path.removeprefix("/api/v1")
        open_to_all = path.startswith(public) and not path.startswith(still_private)
        assert open_to_all or names(route.dependant) & guards, f"{route.path} has no login check"
    assert seen > 70


def test_a_report_never_opens_without_a_confirmed_payment(client):
    report, order = checkout(client, "no-free-lunch@example.org")
    reads = [("get", f"predictions/{report}", None), ("get", f"predictions/{report}/shortlist", None), ("get", f"reports/{report}/pdf", None),
             ("post", f"reports/{report}/email", {}), ("post", f"reports/{report}/list-pdf", {"programme_ids": ["x"]}),
             ("post", "chat/sessions", {"prediction_id": report})]

    def codes():
        return {client.request(m, f"{API}/{p}", json=b).status_code for m, p, b in reads}
    assert codes() == {402}
    # even if the report's own status were changed, the missing payment still blocks it
    with SessionLocal() as db:
        db.get(Prediction, report).status = "paid"
        db.commit()
    assert codes() == {402}
    with SessionLocal() as db:
        db.get(Prediction, report).status = "draft"
        db.commit()


def test_price_and_owner_cannot_be_changed_from_the_browser(client):
    report, order = checkout(client, "owner@example.org")
    for extra in ({"amount": 1}, {"amount_paise": 100}, {"price_inr": 1}):
        assert client.post(f"{API}/payments/create-order", json={"prediction_id": report, "phone": "9876543210", **extra}).status_code == 422
    client.cookies.clear()
    student_login(client, "stranger@example.org")
    assert client.post(f"{API}/payments/demo/confirm/{order['order_id']}", json={}).status_code == 404
    assert client.post(f"{API}/payments/create-order", json={"prediction_id": report, "phone": "9876543210"}).status_code == 404
    assert client.get(f"{API}/predictions/{report}").status_code == 404
    with SessionLocal() as db:
        assert db.scalar(select(Payment).where(Payment.order_id == order["order_id"])).status == "PENDING"


def test_test_mode_gives_nothing_away_on_a_public_site(client, monkeypatch):
    report, order = checkout(client, "public-demo@example.org")
    monkeypatch.setattr(get_settings(), "frontend_url", "https://eduguide.example.in")
    headers = {"origin": "https://eduguide.example.in"}
    client.cookies.set("__Host-" + STUDENT, client.cookies[STUDENT])       # https sites use the stricter cookie name
    assert client.post(f"{API}/payments/demo/confirm/{order['order_id']}", json={}, headers=headers).status_code == 503
    assert client.post(f"{API}/payments/create-order", json={"prediction_id": report, "phone": "9876543210"}, headers=headers).status_code == 503
    code = client.post(f"{API}/auth/otp/request", json={"email": "someone-else@example.org"}, headers=headers)
    assert code.status_code == 503 and "demo_code" not in code.text


@pytest.mark.parametrize("url,local", [("http://localhost:5173", True), ("http://192.168.1.20:5173", True), ("http://app.test", True),
                                       ("https://eduguide.in", False), ("http://localhost.evil.com", False), ("http://8.8.8.8", False)])
def test_what_counts_as_a_local_site(monkeypatch, url, local):
    monkeypatch.setattr(get_settings(), "frontend_url", url)
    assert get_settings().local_site is local


# ---------- college facts ----------

def test_college_facts_carry_a_year_and_skip_what_is_unknown():
    from app.features.predictions.college_facts import college_facts
    facts = college_facts("KCET", {"college_code": "E005", "college": "R. V. College of Engineering, Bangalore(AUTONOMOUS) R.V. VIDYANIKETAN POST"})
    assert facts["nirf"]["band"] == "101 to 150" and facts["nirf"]["year"] == 2025
    assert facts["placement"]["median_inr"] == 1050000 and facts["placement"]["url"].startswith("https://")
    assert facts["demand"]["top_percent"] <= 3 and facts["autonomous"]
    assert college_facts("KCET", {"college_code": "E999", "college": "Unknown College"}) == {}
    # a separate campus doesn't borrow the main campus's figures
    north = college_facts("KCET", {"college_code": "E222", "college": "Cambridge Institute Of Technology, North Campus, Devanahalli"})
    assert "placement" not in north


def test_nirf_201_to_300_matches_the_official_list():
    """India Rankings 2025, Engineering, band 201 to 300: the six Karnataka institutions on it."""
    from app.features.predictions.college_facts import college_facts
    for name in ("B M S Institute of Technology & Management, Yelahanka", "Dayananda Sagar College of Engineering, Bangalore",
                 "JSS Science and Technology University-Mysuru", "P E S College of Engineering, Mandya",
                 "Presidency University, Bengaluru", "REVA University, Bangalore"):
        assert college_facts("KCET", {"college_code": "X", "college": name})["nirf"]["band"] == "201 to 300", name


def test_opened_career_links_reach_the_console(client):
    client.cookies.clear()
    student_login(client, "jobseeker@example.org")
    job = {"kind": "job", "title": "Graduate Engineer", "provider": "Acme", "url": "https://acme.example/jobs/1", "stage": "entry_level"}
    assert client.post(f"{API}/career/opened", json=job).status_code == 204
    client.cookies.clear()
    assert client.post(f"{API}/career/opened", json={**job, "kind": "research", "title": "A paper", "url": "https://doi.org/10.1/x"}).status_code == 204
    assert client.post(f"{API}/career/opened", json={**job, "url": "javascript:alert(1)"}).status_code == 422
    root(client)
    data = client.get(f"{API}/admin/career-clicks").json()
    mine = [r for r in data["items"] if r["url"] == job["url"]]
    assert mine and mine[0]["who"] == "jobseeker@example.org" and mine[0]["device"]
    assert any(r["kind"] == "research" and r["who"] is None for r in data["items"])
