"""Platform activity log.

Two kinds of entries land in the `activity_logs` table:

* every API request (method, path, status, duration, IP, device, signed-in user),
  recorded by `ActivityMiddleware`;
* named events from the code (`log_event("payment", "payment_confirmed", ...)`),
  which automatically inherit the current request's id, IP and user.

Writes go through an in-memory queue drained by one background thread in small
batches, so logging never slows a request down or breaks it. Secrets (passwords,
OTP codes, tokens, API keys) are redacted before anything is stored. Old
entries are pruned after ACTIVITY_LOG_RETENTION_DAYS.
"""
import logging
import queue
import threading
import time
import traceback
import uuid
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from app.core.client_info import describe_device, header_location, locate, wants_location

log = logging.getLogger("eduguide.activity")

CATEGORIES = ("http", "auth", "prediction", "payment", "report", "email", "assistant", "career", "outbound", "admin", "system")
LEVELS = ("info", "warning", "error")

SECRET_KEYS = ("password", "passwd", "secret", "token", "api_key", "apikey", "otp", "code", "cookie",
               "authorization", "pepper", "card", "upi", "cvv")
# Exact paths: health checks and the log viewer's own polling. Exports and log details ARE recorded.
SKIP_PATHS = frozenset(("/health", "/api/v1/admin/logs", "/api/v1/admin/logs/summary", "/api/v1/admin/system"))

_request: ContextVar[dict | None] = ContextVar("eduguide_request", default=None)
_queue: "queue.Queue[dict]" = queue.Queue(maxsize=20000)
_started = threading.Event()
_idle = threading.Event()
_idle.set()
_email_cache: dict[str, tuple[str, str]] = {}


def now():
    return datetime.now(timezone.utc)


def redact(value, depth=0):
    """Copy of `value` with secret-looking keys masked and long strings trimmed."""
    if depth > 6:
        return "…"
    if isinstance(value, dict):
        return {str(k)[:80]: ("[redacted]" if any(s in str(k).lower() for s in SECRET_KEYS) else redact(v, depth + 1))
                for k, v in list(value.items())[:60]}
    if isinstance(value, (list, tuple)):
        return [redact(v, depth + 1) for v in list(value)[:60]]
    if isinstance(value, str):
        return value[:2000]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:500]


def current_request() -> dict:
    return dict(_request.get() or {})


def set_actor(user) -> None:
    """Attach the signed-in user to the current request (call after login / OTP verify)."""
    ctx = _request.get()
    if ctx is not None and user is not None:
        ctx.update(actor_id=getattr(user, "id", None), actor_email=getattr(user, "email", None),
                   actor_role=getattr(user, "role", None))


def log_event(category: str, event: str, message: str = "", *, level: str = "info", user=None,
              actor_id: str | None = None, actor_email: str | None = None, resource: str | None = None,
              details: dict | None = None, **extra) -> None:
    """Record a named event. Never raises."""
    try:
        ctx = current_request()
        entry = {
            "id": uuid.uuid4().hex,
            "created_at": now(),
            "level": level if level in LEVELS else "info",
            "category": category if category in CATEGORIES else "system",
            "event": event[:80],
            "message": (message or "")[:300],
            "actor_id": getattr(user, "id", None) or actor_id or ctx.get("actor_id"),
            "actor_email": getattr(user, "email", None) or actor_email or ctx.get("actor_email"),
            "actor_role": getattr(user, "role", None) or ctx.get("actor_role"),
            "ip": ctx.get("ip"),
            "user_agent": ctx.get("user_agent"),
            "device": ctx.get("device"),
            "location": ctx.get("location"),
            "method": extra.get("method", ctx.get("method")),
            "path": extra.get("path", ctx.get("path")),
            "status_code": extra.get("status_code"),
            "duration_ms": extra.get("duration_ms"),
            "request_id": ctx.get("request_id"),
            "resource": (str(resource)[:150] if resource else None),
            "details": redact(details or {}),
        }
        _enqueue(entry)
    except Exception:  # logging must never break the app
        log.debug("activity log skipped", exc_info=True)


def log_exception(exc: BaseException, where: str = "") -> None:
    log_event("system", "unhandled_error", f"{type(exc).__name__}: {str(exc)[:200]}", level="error",
              details={"where": where, "traceback": "".join(traceback.format_exception(exc))[-6000:]})


def _enqueue(entry):
    _ensure_writer()
    _idle.clear()
    try:
        _queue.put_nowait(entry)
    except queue.Full:
        log.warning("activity log queue full; entry dropped")


# ---------- background writer ----------

def _ensure_writer():
    if _started.is_set():
        return
    with threading.Lock():
        if not _started.is_set():
            _started.set()
            threading.Thread(target=_writer, name="activity-log-writer", daemon=True).start()


def _resolve_emails(db, entries):
    from app.core.models import User
    missing = {e["actor_id"] for e in entries if e.get("actor_id") and not e.get("actor_email")}
    missing -= set(_email_cache)
    if missing:
        for user in db.query(User).filter(User.id.in_(missing)).all():
            _email_cache[user.id] = (user.email, user.role)
        if len(_email_cache) > 5000:
            _email_cache.clear()
    for e in entries:
        if e.get("actor_id") and not e.get("actor_email") and e["actor_id"] in _email_cache:
            e["actor_email"], role = _email_cache[e["actor_id"]]
            e["actor_role"] = e.get("actor_role") or role


def _writer():
    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.core.models import ActivityLog

    last_prune = 0.0
    while True:
        batch = []
        try:
            batch.append(_queue.get(timeout=1.0))
            while len(batch) < 200:
                batch.append(_queue.get_nowait())
        except queue.Empty:
            pass
        if batch:
            try:
                for entry in batch:
                    if entry.get("ip") and not entry.get("location") \
                            and wants_location(entry["category"], entry.get("actor_role")):
                        entry["location"] = locate(entry["ip"])
                with SessionLocal() as db:
                    _resolve_emails(db, batch)
                    db.bulk_insert_mappings(ActivityLog, batch)
                    db.commit()
            except Exception as exc:
                log.warning("activity log write failed: %s", type(exc).__name__)
        if _queue.empty():
            _idle.set()
        if time.monotonic() - last_prune > 3600:
            last_prune = time.monotonic()
            try:
                days = max(1, int(get_settings().activity_log_retention_days))
                with SessionLocal() as db:
                    db.query(ActivityLog).filter(ActivityLog.created_at < now() - timedelta(days=days)).delete()
                    db.commit()
            except Exception:
                pass


def flush(timeout: float = 3.0) -> None:
    """Wait until queued entries are written (used by the admin log viewer and tests)."""
    if not _started.is_set():
        return
    _idle.wait(timeout)


# ---------- request middleware ----------

def client_ip(request):
    """Believes a forwarded address only from our own proxy, so it can't be faked in the audit trail."""
    from app.core.client_net import client_ip as resolve
    return resolve(request)


class ActivityMiddleware:
    """Pure ASGI middleware (keeps streaming responses streaming)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        from starlette.requests import Request

        request = Request(scope)
        path = request.url.path
        tracked = path.startswith("/api/") and request.method != "OPTIONS" and path not in SKIP_PATHS
        request_id = request.headers.get("x-request-id", uuid.uuid4().hex)[:40]
        ctx = {"request_id": request_id, "ip": client_ip(request),
               "user_agent": request.headers.get("user-agent", "")[:300],
               "device": describe_device(request.headers.get("user-agent")),
               "location": header_location(request.headers),
               "method": request.method, "path": path}   # who it is gets added when the session is checked
        token = _request.set(ctx)
        started = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", request_id.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:
            log_exception(exc, f"{request.method} {path}")
            raise
        finally:
            if tracked:
                code = status["code"]
                query = request.url.query
                log_event("http", "request", f"{request.method} {path} → {code}",
                          level="error" if code >= 500 else "warning" if code >= 400 else "info",
                          status_code=code, duration_ms=int((time.perf_counter() - started) * 1000),
                          details={"query": query[:500]} if query else None)
            _request.reset(token)
