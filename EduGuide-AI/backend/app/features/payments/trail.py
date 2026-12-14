"""The permanent history of each transaction, and what Cashfree knows about it."""
import logging
from datetime import datetime

from app.core.activity import current_request, redact
from app.core.client_info import locate, wants_location
from app.core.config import get_settings
from app.core.models import Payment, PaymentEvent
from app.integrations import cashfree

log = logging.getLogger("eduguide.payments")


def record(db, payment: Payment, event: str, *, source: str, message: str = "", status: str | None = None,
           amount_paise: int | None = None, user=None, data: dict | None = None) -> None:
    """Add one entry in the caller's transaction, so history and money can't disagree.

    A Cashfree webhook arrives from Cashfree's own servers, so its address and device are not the
    student's and are left out.
    """
    ctx = {} if source == "cashfree" and user is None else current_request()
    ip = ctx.get("ip")
    location = ctx.get("location") or (locate(ip) if ip and wants_location("payment", None) else None)
    db.add(PaymentEvent(
        payment_id=payment.id, event=event, source=source, status=(str(status)[:40] if status else None),
        amount_paise=payment.amount_paise if amount_paise is None else amount_paise, message=message[:300],
        actor_id=getattr(user, "id", None) or ctx.get("actor_id"), actor_email=getattr(user, "email", None),
        ip=ip, device=ctx.get("device"), location=location, user_agent=ctx.get("user_agent"),
        request_id=ctx.get("request_id"), data=redact(data) if data else None))


def _method(attempt: dict) -> tuple[str | None, dict]:
    """('UPI', masked details) from Cashfree's payment_method object."""
    raw = attempt.get("payment_method") or {}
    kind, info = next(iter(raw.items()), (None, {})) if isinstance(raw, dict) else (None, {})
    info = info if isinstance(info, dict) else {}
    label = {"upi": "UPI", "card": "Card", "netbanking": "Netbanking", "app": "Wallet", "paylater": "Pay later"}.get(kind, kind)
    details = {}
    if kind == "upi" and info.get("upi_id"):
        name, _, bank = str(info["upi_id"]).partition("@")
        details["upi"] = f"{name[:2]}{'•' * max(2, len(name) - 2)}@{bank}"
    elif kind == "card":
        details = {"number": str(info.get("card_number") or "")[-4:].rjust(8, "•"), "network": info.get("card_network"),
                   "type": info.get("card_type"), "bank": info.get("card_bank_name")}
    elif kind == "netbanking":
        details["bank"] = info.get("netbanking_bank_name")
    elif kind == "app":
        details["provider"] = info.get("provider")
    return label, {k: v for k, v in details.items() if v}


def capture_gateway_details(db, payment: Payment, attempt: dict | None = None) -> bool:
    """Store method, bank reference and times from Cashfree. Never fails the payment itself."""
    if get_settings().payment_simulated:
        return False
    try:
        attempts = cashfree.order_payments(payment.order_id)
    except Exception as exc:
        log.warning("could not read payment details: %s", type(exc).__name__)
        attempts = [attempt] if attempt else []
    paid = next((a for a in attempts if a.get("payment_status") == "SUCCESS"), None)
    if not paid:
        return False
    label, details = _method(paid)
    payment.method = (label or paid.get("payment_group") or "")[:60] or None
    payment.bank_reference = (str(paid.get("bank_reference") or "")[:120]) or None
    payment.cf_payment_id = payment.cf_payment_id or str(paid.get("cf_payment_id") or "")[:100] or None
    payment.gateway = {**(payment.gateway or {}), "payment_method": label, "method_details": details,
                       "payment_group": paid.get("payment_group"), "payment_time": paid.get("payment_time"),
                       "completion_time": paid.get("payment_completion_time"), "message": paid.get("payment_message"),
                       "auth_id": paid.get("auth_id"), "attempts": len(attempts),
                       "failed_attempts": [{"status": a.get("payment_status"), "message": a.get("payment_message"),
                                            "time": a.get("payment_time")}
                                           for a in attempts if a.get("payment_status") not in ("SUCCESS", None)][:10]}
    record(db, payment, "details_captured", source="cashfree", status="SUCCESS",
           message=f"Paid by {label or 'unknown method'}" + (f", bank reference {payment.bank_reference}" if payment.bank_reference else ""),
           data={"method": label, **details})
    db.commit()
    return True


def iso(value: datetime | None) -> str | None:
    from app.features.admin.logs import _iso
    return _iso(value)
