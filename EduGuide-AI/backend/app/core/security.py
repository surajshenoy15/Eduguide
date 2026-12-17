import hashlib
import hmac
import secrets
from datetime import datetime, timezone, timedelta
from fastapi import Depends, HTTPException, Request
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy.orm import Session
from .config import get_settings
from .database import get_db
from .models import User

settings = get_settings()
ph = PasswordHasher()

def hash_password(password: str) -> str:
    return ph.hash(password)

def verify_password(password: str, stored: str) -> bool:
    try:
        return ph.verify(stored, password)
    except (VerifyMismatchError, ValueError):
        return False

def make_otp() -> str:
    return f'{secrets.randbelow(1000000):06d}'

def otp_digest(email: str, otp: str):
    return hmac.new(settings.otp_pepper.encode(), f'{email.lower()}:{otp}'.encode(), hashlib.sha256).hexdigest()

def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """The signed-in student."""
    from . import sessions
    user, session = sessions.load(db, request, sessions.STUDENT)
    request.state.session_id = session.id
    return user


def current_staff(request: Request, db: Session = Depends(get_db)) -> User:
    """The signed-in staff member. To everyone else the console's addresses don't exist."""
    from . import sessions
    if sessions.cookie_name(sessions.STAFF) not in request.cookies:
        raise HTTPException(404, 'Not Found')
    user, session = sessions.load(db, request, sessions.STAFF)
    request.state.session_id = session.id
    return user


# ---------- staff roles and controls ----------

STAFF_ROLES = ('super_admin', 'admin', 'data_admin')

# Controls a super admin can switch on or off for each staff member.
PERMISSIONS = {
    'payments': ('Payments', 'See transactions and their full history'),
    'refunds': ('Refunds', 'Send money back to a student'),
    'students': ('Students', 'See student accounts, reports and activity'),
    'pricing': ('Price', 'Change the College Intelligence price'),
    'logs': ('Audit logs', 'See every request with location and device'),
    'data': ('Admission data', 'Upload and review cutoff datasets'),
    'research': ('Career research', 'Add and publish career research'),
    'system': ('System health', 'See the status of connected services'),
}
ROLE_DEFAULTS = {
    'admin': ['payments', 'students', 'system'],
    'data_admin': ['payments', 'students', 'data', 'research', 'system'],
}

# First match wins. Any staff route not listed needs the 'data' control, never less.
_ROUTE_PERMISSIONS = (
    ('/admin/overview', None), ('/admin/me', None),
    ('/admin/payments', 'payments'), ('/admin/students', 'students'), ('/admin/pricing', 'pricing'),
    ('/admin/logs', 'logs'), ('/admin/career-clicks', 'students'), ('/admin/audit-logs', 'logs'), ('/admin/system', 'system'), ('/admin/trends', 'research'),
)


def permissions_of(user: User) -> list[str]:
    if user.role == 'super_admin':
        return list(PERMISSIONS)
    if user.role not in STAFF_ROLES:
        return []
    granted = user.permissions if isinstance(user.permissions, list) else ROLE_DEFAULTS.get(user.role, [])
    return [p for p in PERMISSIONS if p in granted]


def has_permission(user: User, permission: str) -> bool:
    return permission in permissions_of(user)


def route_permission(path: str) -> str | None:
    path = path.removeprefix('/api/v1')
    for prefix, permission in _ROUTE_PERMISSIONS:
        if path == prefix or path.startswith(prefix + '/'):
            return permission
    return 'data'


def admin_user(request: Request, user: User = Depends(current_staff)) -> User:
    if user.role not in STAFF_ROLES:
        raise HTTPException(403, 'Admin access required')
    needed = route_permission(request.url.path)
    if needed and not has_permission(user, needed):
        raise HTTPException(403, f'Your account does not have the "{PERMISSIONS[needed][0]}" control. Ask a super admin.')
    return user


def requires(permission: str):
    """Dependency for an action that needs a control beyond the one its route needs."""
    def check(user: User = Depends(admin_user)) -> User:
        if not has_permission(user, permission):
            raise HTTPException(403, f'Your account does not have the "{PERMISSIONS[permission][0]}" control. Ask a super admin.')
        return user
    return check


SETUP_HOURS = 48

def make_setup_token(user: User) -> str:
    """Single-use link to choose a password: using it raises token_version, which voids it."""
    return jwt.encode({'sub': user.id, 'use': 'staff-setup', 'ver': user.token_version or 0,
                       'exp': datetime.now(timezone.utc) + timedelta(hours=SETUP_HOURS)},
                      settings.secret_key, algorithm='HS256')

def user_for_setup_token(token: str, db: Session) -> User:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=['HS256'])
    except jwt.PyJWTError:
        raise HTTPException(400, 'This link has expired. Ask a super admin for a new one.')
    user = db.get(User, payload.get('sub') or '')
    if payload.get('use') != 'staff-setup' or not user or user.role not in STAFF_ROLES \
            or int(payload.get('ver') or 0) != (user.token_version or 0) or not user.is_active:
        raise HTTPException(400, 'This link has already been used or replaced. Ask a super admin for a new one.')
    return user

def super_admin(user: User = Depends(admin_user)) -> User:
    if user.role != 'super_admin':
        raise HTTPException(403, 'Super admin access required')
    return user
