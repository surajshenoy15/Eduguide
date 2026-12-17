"""Signed-in devices, kept on the server.

The browser holds only a random token in an HttpOnly cookie; the database holds its SHA-256, so neither a
script on the page nor a copy of the database can sign in as anyone. Students and staff have separate
cookies and separate accounts, so signing in to the console never signs anyone in to the website.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .activity import set_actor
from .client_info import describe_device, header_location, locate, wants_location
from .client_net import client_ip
from .config import get_settings
from .models import User, UserSession

settings = get_settings()

STUDENT, STAFF = "student", "staff"
_COOKIES = {STUDENT: "eduguide_session", STAFF: "eduguide_console"}
# How long a device may stay idle, and the longest it may stay signed in at all.
_LIMITS = {
    STUDENT: (timedelta(days=14), timedelta(days=30)),
    STAFF: (timedelta(minutes=settings.staff_idle_minutes), timedelta(hours=settings.staff_session_hours)),
}
_TOUCH_EVERY = timedelta(minutes=2)


def now():
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def cookie_name(kind: str) -> str:
    # "__Host-" makes the browser refuse the cookie unless it is Secure and set by this exact host.
    return ("__Host-" if settings.secure_cookies else "") + _COOKIES[kind]


def kind_of(user: User) -> str:
    return STUDENT if user.role == "student" else STAFF


def start(db: Session, user: User, request: Request, response: Response) -> UserSession:
    """Sign this device in. A new token is always issued, so an old one can't be planted or reused."""
    kind = kind_of(user)
    end_current(db, request, kind, "replaced")
    token = secrets.token_urlsafe(32)
    ip, agent = client_ip(request), request.headers.get("user-agent")
    location = header_location(request.headers) or (locate(ip) if wants_location("auth", user.role) else None)
    session = UserSession(user_id=user.id, kind=kind, token_hash=_digest(token), ip=ip, device=describe_device(agent),
                          location=location, user_agent=(agent or "")[:300], last_seen_at=now(),
                          expires_at=now() + _LIMITS[kind][1])
    db.add(session)
    db.commit()
    db.refresh(user)
    response.set_cookie(cookie_name(kind), token, httponly=True, secure=settings.secure_cookies, path="/",
                        # Cashfree sends students back from another site, so theirs must be Lax. The console never needs that.
                        samesite="lax" if kind == STUDENT else "strict",
                        max_age=int(_LIMITS[kind][1].total_seconds()) if kind == STUDENT else None)
    set_actor(user)
    return session


def _find(db: Session, token: str | None, kind: str):
    if not token:
        return None
    return db.execute(select(UserSession, User).join(User, User.id == UserSession.user_id)
                      .where(UserSession.token_hash == _digest(token), UserSession.kind == kind)).first()


def load(db: Session, request: Request, kind: str) -> tuple[User, UserSession]:
    """The signed-in user, or 401."""
    token = request.cookies.get(cookie_name(kind))
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    found = _find(db, token, kind)
    if not found:
        raise HTTPException(401, "You are signed out. Sign in again.")
    session, user = found
    idle = now() - _aware(session.last_seen_at)
    if session.ended_at or now() >= _aware(session.expires_at) or idle > _LIMITS[kind][0]:
        if not session.ended_at:
            session.ended_at, session.ended_reason = now(), "expired"
            db.commit()
        raise HTTPException(401, "You were signed out. Sign in again to continue.")
    if not user.is_active or kind_of(user) != kind:
        raise HTTPException(401, "This account is blocked. Contact Namma College support." if kind == STUDENT
                            else "This account is deactivated. Ask a super admin.")
    if idle > _TOUCH_EVERY:
        session.last_seen_at = now()
        db.commit()
        db.refresh(user)
    set_actor(user)
    return user, session


def end_current(db: Session, request: Request, kind: str, reason: str) -> User | None:
    found = _find(db, request.cookies.get(cookie_name(kind)), kind)
    if not found:
        return None
    session, user = found
    if not session.ended_at:
        session.ended_at, session.ended_reason = now(), reason
        db.commit()
    return user


def end_all(db: Session, user_id: str, reason: str, *, keep: str | None = None) -> int:
    """Sign a person out of every device (except `keep`). The caller commits."""
    query = update(UserSession).where(UserSession.user_id == user_id, UserSession.ended_at.is_(None))
    if keep:
        query = query.where(UserSession.id != keep)
    return db.execute(query.values(ended_at=now(), ended_reason=reason)).rowcount


def clear_cookie(response: Response, kind: str) -> None:
    response.delete_cookie(cookie_name(kind), path="/", secure=settings.secure_cookies, httponly=True,
                           samesite="lax" if kind == STUDENT else "strict")


def active(db: Session, user_id: str, current: str | None = None) -> list[dict]:
    """Devices signed in now, most recent first."""
    rows = db.scalars(select(UserSession).where(UserSession.user_id == user_id, UserSession.ended_at.is_(None),
                                                UserSession.expires_at > now())
                      .order_by(UserSession.last_seen_at.desc()).limit(30)).all()
    return [{"id": s.id, "device": s.device, "location": s.location, "ip": s.ip, "started_at": _aware(s.created_at).isoformat(),
             "last_seen_at": _aware(s.last_seen_at).isoformat(), "current": s.id == current}
            for s in rows if now() - _aware(s.last_seen_at) <= _LIMITS[s.kind][0]]


def end_one(db: Session, user_id: str, session_id: str, reason: str) -> None:
    session = db.get(UserSession, session_id)
    if not session or session.user_id != user_id:
        raise HTTPException(404, "That device is not signed in.")
    if not session.ended_at:
        session.ended_at, session.ended_reason = now(), reason
