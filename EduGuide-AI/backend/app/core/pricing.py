"""The College Intelligence price. One source for the site, the checkout and the payment gateway."""
from sqlalchemy.orm import Session

from .config import get_settings
from .models import AppSetting

KEY = "report_price"
MIN_INR, MAX_INR = 1, 9999


def price_paise(db: Session) -> int:
    row = db.get(AppSetting, KEY)
    value = (row.value or {}).get("paise") if row else None
    return int(value) if value else get_settings().prediction_price_paise


def price_inr(db: Session) -> int | float:
    rupees = price_paise(db) / 100
    return int(rupees) if rupees == int(rupees) else rupees


def set_price(db: Session, rupees: int, staff_id: str) -> None:
    row = db.get(AppSetting, KEY)
    if row:
        row.value, row.updated_by = {"paise": rupees * 100}, staff_id
    else:
        db.add(AppSetting(key=KEY, value={"paise": rupees * 100}, updated_by=staff_id))


def current_price_label() -> str:
    """'₹49' for text written outside a request, such as chatbot answers."""
    from .database import SessionLocal
    try:
        with SessionLocal() as db:
            return f"₹{price_inr(db):g}"
    except Exception:
        return f"₹{get_settings().prediction_price_paise / 100:g}"
