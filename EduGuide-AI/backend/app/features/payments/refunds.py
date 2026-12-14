"""Refunds to the original payment source, through Cashfree.

Order of events matters here: the refund is written down and committed *before* Cashfree is called, so a
crash or a lost reply leaves a PENDING record to check, never a refund nobody knows about. The same
refund id is used for every retry, so Cashfree can't pay it twice.
"""
import logging
import uuid

from fastapi import HTTPException
from sqlalchemy import func, select

from app.core.activity import log_event
from app.core.config import get_settings
from app.core.models import AuditLog, Payment, Prediction, Refund, User
from app.integrations import cashfree
from .trail import record

log = logging.getLogger("eduguide.refunds")

_STATUS = {"SUCCESS": "SUCCESS", "PENDING": "PENDING", "ONHOLD": "PENDING", "CANCELLED": "FAILED", "FAILED": "FAILED"}


def _locked(db, payment_id):
    return db.scalar(select(Payment).where(Payment.id == payment_id)
                     .execution_options(populate_existing=True).with_for_update())


def refundable_paise(db, payment: Payment) -> int:
    """What can still be sent back: paid, minus refunds done or in progress."""
    if payment.status != "PAID":
        return 0
    held = db.scalar(select(func.coalesce(func.sum(Refund.amount_paise), 0))
                     .where(Refund.payment_id == payment.id, Refund.status.in_(("PENDING", "SUCCESS")))) or 0
    return max(0, payment.amount_paise - int(held))


def start_refund(db, payment: Payment, staff: User, amount_paise: int | None, reason: str, close_report: bool) -> Refund:
    payment = _locked(db, payment.id)
    if payment.status != "PAID":
        raise HTTPException(409, "Only a paid, not yet refunded order can be refunded.")
    available = refundable_paise(db, payment)
    amount = available if amount_paise is None else amount_paise
    if not available:
        raise HTTPException(409, "A refund for the full amount is already in progress.")
    if not 100 <= amount <= available:
        raise HTTPException(422, f"Enter an amount between Rs 1 and Rs {available / 100:g}.")

    refund = Refund(payment_id=payment.id, refund_id="rf_" + uuid.uuid4().hex[:28], amount_paise=amount, reason=reason,
                    close_report=close_report, initiated_by=staff.id, status="PENDING")
    db.add(refund)
    record(db, payment, "refund_requested", source="staff", user=staff, status="PENDING", amount_paise=amount,
           message=reason, data={"refund_id": refund.refund_id, "close_report": close_report})
    db.add(AuditLog(actor_id=staff.id, action="refund_requested", resource=payment.order_id,
                    details={"amount_inr": amount / 100, "reason": reason, "refund_id": refund.refund_id}))
    db.commit()
    log_event("payment", "refund_requested", f"Refund of Rs {amount / 100:g} requested for {payment.order_id}", user=staff,
              resource=payment.order_id, details={"reason": reason, "refund_id": refund.refund_id})

    if get_settings().payment_simulated:
        return _settle(db, refund, "SUCCESS", {"simulated": True}, "Test refund. No real money moved.", source="system")
    try:
        answer = cashfree.create_refund(payment.order_id, refund.refund_id, amount, reason)
    except cashfree.CashfreeError as exc:
        return _settle(db, refund, "FAILED", {"http_status": exc.status}, exc.message, source="cashfree")
    except Exception as exc:
        log.warning("refund reply lost: %s", type(exc).__name__)
        refund.message = "Cashfree didn't reply in time. Use Check status before trying again."
        record(db, payment, "refund_unconfirmed", source="system", user=staff, status="PENDING", amount_paise=amount,
               message=refund.message, data={"refund_id": refund.refund_id})
        db.commit()
        return refund
    return _settle(db, refund, _STATUS.get(answer.get("refund_status"), "PENDING"), answer, answer.get("status_description"),
                   source="cashfree")


def check_refund(db, refund: Refund) -> Refund:
    """Ask Cashfree where a pending refund stands."""
    payment = db.get(Payment, refund.payment_id)
    if refund.status != "PENDING" or get_settings().payment_simulated:
        return refund
    try:
        answer = cashfree.get_refund(payment.order_id, refund.refund_id)
    except cashfree.CashfreeError as exc:
        if exc.status == 404:       # the original request never arrived, so nothing was refunded
            return _settle(db, refund, "FAILED", {"http_status": 404}, "Cashfree has no record of this refund. It's safe to try again.",
                           source="cashfree")
        raise HTTPException(502, exc.message)
    except Exception:
        raise HTTPException(502, "Cashfree is not answering right now. Try again in a minute.")
    return _settle(db, refund, _STATUS.get(answer.get("refund_status"), "PENDING"), answer, answer.get("status_description"),
                   source="cashfree")


def apply_provider_refund(db, data: dict, source: str) -> None:
    """A REFUND_STATUS_WEBHOOK (signature already verified)."""
    refund = db.scalar(select(Refund).where(Refund.refund_id == str(data.get("refund_id") or "")))
    if refund:
        _settle(db, refund, _STATUS.get(data.get("refund_status"), "PENDING"), data, data.get("status_description"), source=source)


def _settle(db, refund: Refund, status: str, answer: dict, message: str | None, *, source: str) -> Refund:
    """Apply an outcome exactly once, however many times it is reported."""
    payment = _locked(db, refund.payment_id)
    db.refresh(refund, with_for_update=True)
    if refund.status in ("SUCCESS", "FAILED"):
        db.rollback()
        return refund
    changed = status != "PENDING"
    refund.status = status
    refund.cf_refund_id = str(answer.get("cf_refund_id") or "")[:100] or refund.cf_refund_id
    refund.message = (message or refund.message or None) and str(message or refund.message)[:300]
    refund.gateway = {k: answer.get(k) for k in ("cf_refund_id", "refund_status", "refund_arn", "refund_mode", "refund_type",
                                                 "created_at", "processed_at", "refund_charge", "simulated", "http_status")
                      if answer.get(k) is not None}
    if status == "SUCCESS":
        payment.refunded_paise = (payment.refunded_paise or 0) + refund.amount_paise
        if payment.refunded_paise >= payment.amount_paise:
            payment.status = "REFUNDED"
            prediction = db.get(Prediction, payment.prediction_id)
            if prediction and refund.close_report:
                prediction.status = "refunded"
    event = {"SUCCESS": "refund_completed", "FAILED": "refund_failed"}.get(status, "refund_accepted")
    record(db, payment, event, source=source, status=status, amount_paise=refund.amount_paise,
           message=refund.message or {"SUCCESS": "Money returned to the original payment source",
                                      "FAILED": "The refund did not go through"}.get(status, "Cashfree is processing the refund"),
           data={"refund_id": refund.refund_id, **refund.gateway})
    db.commit()
    log_event("payment", event, f"Refund {status.lower()} for {payment.order_id} (Rs {refund.amount_paise / 100:g})",
              level="error" if status == "FAILED" else "info", actor_id=refund.initiated_by, resource=payment.order_id,
              details={"refund_id": refund.refund_id, "message": refund.message})
    if changed and status == "SUCCESS":
        _tell_student(db, payment, refund)
    return refund


def _tell_student(db, payment: Payment, refund: Refund) -> None:
    try:
        from app.integrations.brevo import send_email_background
        from app.integrations.email_templates import refund_email
        student = db.get(User, payment.user_id)
        subject, html, text = refund_email(refund.amount_paise / 100, payment.order_id, payment.method)
        send_email_background(student.email, subject, html, text, tags=["refund"])
    except Exception as exc:
        log.warning("refund email skipped: %s", type(exc).__name__)
