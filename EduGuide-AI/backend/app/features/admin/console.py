"""Super admin controls: team and roles, the report price, transactions and refunds."""
import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import sessions
from app.core.activity import log_event
from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import AuditLog, Payment, PaymentEvent, Prediction, Refund, User
from app.core.pricing import MAX_INR, MIN_INR, price_inr, set_price
from app.core.security import (PERMISSIONS, ROLE_DEFAULTS, SETUP_HOURS, STAFF_ROLES, admin_user, has_permission,
                               make_setup_token, permissions_of, requires, super_admin)
from app.features.payments.refunds import check_refund, refundable_paise, start_refund
from app.features.payments.trail import capture_gateway_details
from .logs import WINDOWS, _iso, _since

router = APIRouter(tags=["Super admin"])


def audit(db: Session, staff: User, action: str, resource: str, message: str, details: dict | None = None):
    db.add(AuditLog(actor_id=staff.id, action=action, resource=resource[:150], details=details or {}))
    log_event("admin", action, message, user=staff, resource=resource, details=details)


# ---------- team and roles (super admin only) ----------

class NewStaff(BaseModel):
    email: EmailStr
    name: str = Field(min_length=2, max_length=120)
    role: str = Field(pattern="^(super_admin|admin)$")
    permissions: list[str] = []


class StaffChange(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    role: str | None = Field(default=None, pattern="^(super_admin|admin|data_admin)$")
    permissions: list[str] | None = None
    is_active: bool | None = None


def _known(permissions: list[str]) -> list[str]:
    unknown = set(permissions) - set(PERMISSIONS)
    if unknown:
        raise HTTPException(422, f"Unknown control: {', '.join(sorted(unknown))}")
    chosen = [p for p in PERMISSIONS if p in permissions]
    if "refunds" in chosen and "payments" not in chosen:     # a refund starts from a transaction
        chosen.insert(0, "payments")
    return chosen


def _staff_out(u: User):
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "permissions": permissions_of(u),
            "is_active": u.is_active, "invited": not u.password_hash, "last_login": u.last_login, "created_at": _iso(u.created_at)}


def _staff(db: Session, staff_id: str) -> User:
    user = db.get(User, staff_id)
    if not user or user.role not in STAFF_ROLES:
        raise HTTPException(404, "Staff member not found")
    return user


def _invite(user: User) -> dict:
    """Email a set-password link. The link is also returned so it can be shared if email fails."""
    # After '#', so the token never reaches a server log.
    link = get_settings().frontend_url.rstrip("/") + "/admin/setup#" + make_setup_token(user)
    sent = False
    try:
        from app.integrations.brevo import send_email
        from app.integrations.email_templates import staff_invite_email
        subject, html, text = staff_invite_email(link, user.name, user.role, SETUP_HOURS)
        send_email(user.email, subject, html, text, tags=["staff-invite"])
        sent = not get_settings().email_simulated
    except Exception:
        pass
    return {"link": link, "emailed": sent, "expires_hours": SETUP_HOURS}


@router.get("/staff")
def list_staff(db: Session = Depends(get_db), me: User = Depends(super_admin)):
    rows = db.scalars(select(User).where(User.role.in_(STAFF_ROLES)).order_by(User.created_at)).all()
    return {"staff": [{**_staff_out(u), "is_you": u.id == me.id} for u in rows],
            "permissions": [{"key": k, "label": v[0], "help": v[1]} for k, v in PERMISSIONS.items()],
            "defaults": ROLE_DEFAULTS}


@router.post("/staff", status_code=201)
def add_staff(body: NewStaff, db: Session = Depends(get_db), me: User = Depends(super_admin)):
    email = str(body.email).lower()
    # A student account with this email is separate and stays as it is.
    if db.scalar(select(User).where(User.email == email, User.role.in_(STAFF_ROLES))):
        raise HTTPException(409, "This person is already on the team.")
    user = User(email=email, name=body.name.strip(), role=body.role, created_by=me.id,
                permissions=None if body.role == "super_admin" else _known(body.permissions))
    db.add(user)
    db.flush()
    audit(db, me, "staff_added", email, f"{me.email} added {email} as {body.role.replace('_', ' ')}",
          {"role": body.role, "controls": permissions_of(user)})
    db.commit()
    return {**_staff_out(user), "invite": _invite(user)}


@router.put("/staff/{staff_id}")
def change_staff(staff_id: str, body: StaffChange, db: Session = Depends(get_db), me: User = Depends(super_admin)):
    # Lock every super admin row: two super admins demoting each other at once must not leave none.
    supers = db.scalars(select(User).where(User.role == "super_admin", User.is_active.is_(True)).with_for_update()).all()
    user = _staff(db, staff_id)
    losing = user.role == "super_admin" and (body.is_active is False or (body.role and body.role != "super_admin"))
    if losing and user.id == me.id:
        raise HTTPException(409, "You can't remove your own super admin access. Ask another super admin.")
    if losing and user.is_active and len(supers) <= 1:
        raise HTTPException(409, "At least one active super admin is needed.")

    before = _staff_out(user)
    if body.name is not None:
        user.name = body.name.strip()
    if body.role is not None:
        user.role = body.role
        if body.role == "super_admin":
            user.permissions = None
    if body.permissions is not None and user.role != "super_admin":
        user.permissions = _known(body.permissions)
    if body.is_active is not None:
        user.is_active = body.is_active
    after = _staff_out(user)
    if before["is_active"] and not after["is_active"]:
        user.token_version = (user.token_version or 0) + 1      # unused password links stop working
        sessions.end_all(db, user.id, 'deactivated')
    changes = {k: {"from": before[k], "to": after[k]} for k in ("name", "role", "permissions", "is_active") if before[k] != after[k]}
    if changes:
        action = ("staff_deactivated" if not after["is_active"] else "staff_activated") if "is_active" in changes else "staff_updated"
        audit(db, me, action, user.email, f"{me.email} {action.removeprefix('staff_')} {user.email}", changes)
    db.commit()
    return after


@router.post("/staff/{staff_id}/invite")
def resend_invite(staff_id: str, db: Session = Depends(get_db), me: User = Depends(super_admin)):
    user = _staff(db, staff_id)
    if not user.is_active:
        raise HTTPException(409, "Activate this account first.")
    user.token_version = (user.token_version or 0) + 1      # earlier links and sessions stop working
    sessions.end_all(db, user.id, 'password link sent')
    audit(db, me, "staff_link_sent", user.email, f"{me.email} sent {user.email} a new password link")
    db.commit()
    return _invite(user)


@router.post("/staff/{staff_id}/sign-out")
def sign_out_staff(staff_id: str, db: Session = Depends(get_db), me: User = Depends(super_admin)):
    user = _staff(db, staff_id)
    count = sessions.end_all(db, user.id, 'signed out by staff')
    audit(db, me, "staff_signed_out", user.email, f"{me.email} signed {user.email} out of all devices", {"devices": count})
    db.commit()
    return {"signed_out": count}


@router.get("/staff/{staff_id}/sessions")
def staff_sessions(staff_id: str, request: Request, db: Session = Depends(get_db), me: User = Depends(super_admin)):
    return {"sessions": sessions.active(db, _staff(db, staff_id).id, request.state.session_id)}


@router.post("/staff/{staff_id}/sessions/{session_id}/end")
def end_staff_session(staff_id: str, session_id: str, request: Request, db: Session = Depends(get_db), me: User = Depends(super_admin)):
    user = _staff(db, staff_id)
    sessions.end_one(db, user.id, session_id, 'signed out by staff')
    audit(db, me, "staff_signed_out", user.email, f"{me.email} signed {user.email} out of one device")
    db.commit()
    return {"sessions": sessions.active(db, user.id, request.state.session_id)}


class StudentStatus(BaseModel):
    is_active: bool


@router.put("/students/{user_id}/status")
def student_status(user_id: str, body: StudentStatus, db: Session = Depends(get_db), me: User = Depends(admin_user)):
    user = db.get(User, user_id)
    if not user or user.role != "student":
        raise HTTPException(404, "Student not found")
    if user.is_active != body.is_active:
        user.is_active = body.is_active
        if not body.is_active:
            sessions.end_all(db, user.id, 'blocked')
        action = "student_activated" if body.is_active else "student_deactivated"
        audit(db, me, action, user.email, f"{me.email} {'unblocked' if body.is_active else 'blocked'} student {user.email}")
        db.commit()
    return {"id": user.id, "is_active": user.is_active}


@router.post("/students/{user_id}/sign-out")
def sign_out_student(user_id: str, db: Session = Depends(get_db), me: User = Depends(admin_user)):
    user = db.get(User, user_id)
    if not user or user.role != "student":
        raise HTTPException(404, "Student not found")
    count = sessions.end_all(db, user.id, 'signed out by staff')
    audit(db, me, "student_signed_out", user.email, f"{me.email} signed student {user.email} out of all devices", {"devices": count})
    db.commit()
    return {"signed_out": count}


# ---------- price ----------

class PriceChange(BaseModel):
    price_inr: int = Field(ge=MIN_INR, le=MAX_INR)
    note: str = Field(default="", max_length=200)


@router.get("/career-clicks")
def career_clicks(window: str | None = "7d", kind: str | None = None, q: str | None = Query(None, max_length=120),
                  db: Session = Depends(get_db), me: User = Depends(admin_user)):
    """Who opened which job, internship, paper or news link, from where."""
    from app.core.activity import flush
    from app.core.models import ActivityLog
    flush(1.5)
    query = select(ActivityLog).where(ActivityLog.category == "outbound")
    if since := _since(window):
        query = query.where(ActivityLog.created_at >= since)
    if kind:
        query = query.where(ActivityLog.event == "opened_" + kind)
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(ActivityLog.message.ilike(like), ActivityLog.actor_email.ilike(like), ActivityLog.resource.ilike(like)))
    rows = db.scalars(query.order_by(ActivityLog.created_at.desc()).limit(500)).all()
    top = {}
    for r in rows:
        d = r.details or {}
        key = d.get("url") or r.resource
        item = top.setdefault(key, {"title": d.get("title"), "provider": d.get("provider"), "kind": d.get("kind"), "url": key, "opens": 0, "people": set()})
        item["opens"] += 1
        item["people"].add(r.actor_email or r.ip or "?")
    ranked = sorted(top.values(), key=lambda x: -x["opens"])[:15]
    return {"items": [{"at": _iso(r.created_at), "kind": (r.details or {}).get("kind"), "title": (r.details or {}).get("title"),
                       "provider": (r.details or {}).get("provider"), "url": (r.details or {}).get("url"), "domain": (r.details or {}).get("domain"),
                       "stage": (r.details or {}).get("stage"), "job_location": (r.details or {}).get("location"),
                       "who": r.actor_email, "ip": r.ip, "device": r.device, "location": r.location} for r in rows],
            "top": [{**x, "people": len(x["people"])} for x in ranked],
            "totals": {"opens": len(rows), "people": len({r.actor_email or r.ip for r in rows}),
                       "signed_in": len({r.actor_email for r in rows if r.actor_email})}}


@router.get("/pricing")
def pricing(db: Session = Depends(get_db), me: User = Depends(admin_user)):
    rows = db.execute(select(AuditLog, User.email).join(User, User.id == AuditLog.actor_id, isouter=True)
                      .where(AuditLog.action == "price_changed").order_by(AuditLog.created_at.desc()).limit(50)).all()
    return {"price_inr": price_inr(db), "min_inr": MIN_INR, "max_inr": MAX_INR,
            "history": [{"at": _iso(a.created_at), "by": email, **(a.details or {})} for a, email in rows]}


@router.put("/pricing")
def change_price(body: PriceChange, db: Session = Depends(get_db), me: User = Depends(admin_user)):
    old = price_inr(db)
    if old != body.price_inr:
        set_price(db, body.price_inr, me.id)
        audit(db, me, "price_changed", "college-intelligence", f"Price changed from Rs {old:g} to Rs {body.price_inr}",
              {"from": old, "to": body.price_inr, "note": body.note.strip()})
        db.commit()
    return pricing(db, me)


# ---------- transactions ----------

def _payment_out(p: Payment, email=None, exam=None, rank=None):
    return {"order_id": p.order_id, "prediction_id": p.prediction_id, "user_id": p.user_id, "email": email, "exam": exam,
            "rank": f"{rank.normalize():f}" if rank is not None else None,
            "status": "PART_REFUNDED" if p.status == "PAID" and p.refunded_paise else p.status,
            "amount_inr": p.amount_paise / 100, "refunded_inr": (p.refunded_paise or 0) / 100, "method": p.method,
            "bank_reference": p.bank_reference, "provider_payment_id": p.cf_payment_id, "phone": p.payer_phone,
            "date": _iso(p.created_at), "paid_at": _iso(p.paid_at)}


def _payments_query(q, status, window):
    query = (select(Payment, User.email, Prediction.exam, Prediction.rank).join(User, Payment.user_id == User.id)
             .join(Prediction, Payment.prediction_id == Prediction.id, isouter=True))
    if status == "PART_REFUNDED":
        query = query.where(Payment.status == "PAID", Payment.refunded_paise > 0)
    elif status:
        query = query.where(Payment.status == status)
    if since := _since(window):
        query = query.where(Payment.created_at >= since)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Payment.order_id.ilike(like), User.email.ilike(like), Payment.cf_payment_id.ilike(like),
                                Payment.bank_reference.ilike(like), Payment.payer_phone.ilike(like)))
    return query


@router.get("/payments")
def payments(q: str | None = Query(None, max_length=120), status: str | None = None, window: str | None = None,
             page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
             db: Session = Depends(get_db), me: User = Depends(admin_user)):
    query = _payments_query((q or "").strip() or None, status or None, window)
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.execute(query.order_by(Payment.created_at.desc()).limit(page_size).offset((page - 1) * page_size)).all()
    since = _since(window)
    in_window = [Payment.created_at >= since] if since else []
    collected = db.scalar(select(func.coalesce(func.sum(Payment.amount_paise), 0))
                          .where(Payment.status.in_(("PAID", "REFUNDED")), *in_window)) or 0
    refunded = db.scalar(select(func.coalesce(func.sum(Payment.refunded_paise), 0)).where(*in_window)) or 0
    counts = dict(db.execute(select(Payment.status, func.count()).where(*in_window).group_by(Payment.status)).all())
    return {"items": [_payment_out(*row) for row in rows], "total": total, "page": page, "pages": max(1, -(-total // page_size)),
            "totals": {"collected_inr": int(collected) / 100, "refunded_inr": int(refunded) / 100,
                       "net_inr": (int(collected) - int(refunded)) / 100, "counts": counts},
            "gateway": "simulated" if get_settings().payment_simulated else f"cashfree-{get_settings().cashfree_environment}",
            "can_refund": has_permission(me, "refunds")}


@router.get("/payments/export")
def export_payments(q: str | None = None, status: str | None = None, window: str | None = None,
                    db: Session = Depends(get_db), me: User = Depends(admin_user)):
    rows = db.execute(_payments_query((q or "").strip() or None, status or None, window)
                      .order_by(Payment.created_at.desc()).limit(20000)).all()
    columns = ["date", "order_id", "email", "phone", "exam", "rank", "status", "amount_inr", "refunded_inr", "method",
               "bank_reference", "provider_payment_id", "paid_at"]
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(columns)
    for row in rows:
        data = _payment_out(*row)
        # A leading = + - @ would run as a formula when the file is opened in Excel.
        writer.writerow([("'" + v if isinstance(v, str) and v[:1] in "=+-@" else v) for v in (data[c] for c in columns)])
    audit(db, me, "payments_exported", "payments", f"{me.email} exported {len(rows)} transactions", {"rows": len(rows)})
    db.commit()
    return StreamingResponse(iter([out.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="eduguide-transactions.csv"'})


def _payment(db: Session, order_id: str) -> Payment:
    payment = db.scalar(select(Payment).where(Payment.order_id == order_id))
    if not payment:
        raise HTTPException(404, "Transaction not found")
    return payment


@router.get("/payments/{order_id}")
def payment_detail(order_id: str, db: Session = Depends(get_db), me: User = Depends(admin_user)):
    p = _payment(db, order_id)
    student, prediction = db.get(User, p.user_id), db.get(Prediction, p.prediction_id)
    refunds = db.execute(select(Refund, User.email).join(User, User.id == Refund.initiated_by, isouter=True)
                         .where(Refund.payment_id == p.id).order_by(Refund.created_at.desc())).all()
    events = db.scalars(select(PaymentEvent).where(PaymentEvent.payment_id == p.id)
                        .order_by(PaymentEvent.created_at.desc())).all()
    return {**_payment_out(p, student.email if student else None, prediction.exam if prediction else None,
                           prediction.rank if prediction else None),
            "gateway": p.gateway or {}, "refundable_inr": refundable_paise(db, p) / 100,
            "simulated": get_settings().payment_simulated, "can_refund": has_permission(me, "refunds"),
            "student": {"id": student.id, "email": student.email, "joined": _iso(student.created_at)} if student else None,
            "report": {"id": prediction.id, "exam": prediction.exam, "category": prediction.category, "round": prediction.round_no,
                       "location": prediction.location, "status": prediction.status,
                       "branch": (prediction.result or {}).get("selected_branch_label")
                                 or (prediction.result or {}).get("selected_branch")} if prediction else None,
            "refunds": [{"refund_id": r.refund_id, "cf_refund_id": r.cf_refund_id, "amount_inr": r.amount_paise / 100,
                         "reason": r.reason, "status": r.status, "message": r.message, "close_report": r.close_report,
                         "by": email, "gateway": r.gateway or {}, "created_at": _iso(r.created_at), "updated_at": _iso(r.updated_at)}
                        for r, email in refunds],
            "events": [{"id": e.id, "at": _iso(e.created_at), "event": e.event, "source": e.source, "status": e.status,
                        "amount_inr": e.amount_paise / 100 if e.amount_paise is not None else None, "message": e.message,
                        "actor": e.actor_email, "ip": e.ip, "device": e.device, "location": e.location,
                        "user_agent": e.user_agent, "request_id": e.request_id, "data": e.data or {}} for e in events]}


class RefundRequest(BaseModel):
    amount_inr: float | None = Field(default=None, gt=0)      # empty means everything that's left
    reason: str = Field(min_length=3, max_length=300)
    close_report: bool = True


@router.post("/payments/{order_id}/refund")
def refund_payment(order_id: str, body: RefundRequest, db: Session = Depends(get_db), me: User = Depends(requires("refunds"))):
    amount = None if body.amount_inr is None else round(body.amount_inr * 100)
    start_refund(db, _payment(db, order_id), me, amount, body.reason.strip(), body.close_report)
    return payment_detail(order_id, db, me)


@router.post("/payments/{order_id}/refund/{refund_id}/check")
def refund_status(order_id: str, refund_id: str, db: Session = Depends(get_db), me: User = Depends(admin_user)):
    payment = _payment(db, order_id)
    refund = db.scalar(select(Refund).where(Refund.refund_id == refund_id, Refund.payment_id == payment.id))
    if not refund:
        raise HTTPException(404, "Refund not found")
    check_refund(db, refund)
    return payment_detail(order_id, db, me)


@router.post("/payments/{order_id}/sync")
def sync_payment(order_id: str, db: Session = Depends(get_db), me: User = Depends(admin_user)):
    """Fetch the latest from Cashfree; settles a payment whose webhook never arrived."""
    from app.features.payments.service import finalize_paid
    from app.integrations import cashfree
    p = _payment(db, order_id)
    if get_settings().payment_simulated:
        raise HTTPException(409, "Checkout is simulated, so there is nothing to fetch from Cashfree.")
    if p.status == "PENDING":
        try:
            remote = cashfree.get_order(order_id)
        except Exception:
            raise HTTPException(502, "Cashfree is not answering right now. Try again in a minute.")
        if remote.get("order_status") == "PAID" and remote.get("order_currency") == "INR" \
                and round(float(remote.get("order_amount", 0)) * 100) == p.amount_paise:
            finalize_paid(db, p)
    if p.status in ("PAID", "REFUNDED"):
        capture_gateway_details(db, p)
    return payment_detail(order_id, db, me)
