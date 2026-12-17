"""Sign-in for students (email code) and staff (password), each with its own account, cookie and sessions."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import sessions
from app.core.activity import log_event
from app.core.client_net import client_ip
from app.core.config import get_settings
from app.core.database import get_db
from app.core.models import AuditLog, User
from app.core.otp_store import request_code, throttle, validate_code
from app.core.security import (STAFF_ROLES, current_staff, current_user, hash_password, make_otp, permissions_of,
                               user_for_setup_token, verify_password)
from app.integrations.brevo import send_email

router = APIRouter(prefix='/auth', tags=['Authentication'])
settings = get_settings()
# Checked when no account matches, so a wrong email takes as long as a wrong password.
_DECOY = hash_password('no-such-account')


class EmailInput(BaseModel):
    email: EmailStr


class VerifyInput(EmailInput):
    code: str = Field(min_length=6, max_length=6, pattern=r'^\d{6}$')


class AdminLogin(EmailInput):
    password: str = Field(max_length=200)


class SetupToken(BaseModel):
    token: str = Field(min_length=20, max_length=2000)


class SetupPassword(SetupToken):
    password: str = Field(min_length=10, max_length=128)


def public_user(user: User) -> dict:
    out = {'id': user.id, 'email': user.email, 'role': user.role}
    if user.role in STAFF_ROLES:
        out.update(name=user.name, permissions=permissions_of(user))
    return out


# ---------- students ----------

@router.post('/otp/request')
def request_otp(body: EmailInput, request: Request):
    if settings.email_simulated and not settings.local_site:
        raise HTTPException(503, 'Sign-in is not set up on this site yet.')
    email = str(body.email).lower()
    ip = client_ip(request) or 'unknown'
    if not throttle('request-ip:' + ip, 20, 3600):
        raise HTTPException(429, 'Too many requests from this connection')
    code = settings.demo_otp_code if settings.email_simulated else make_otp()
    if not request_code(email, code):
        raise HTTPException(429, 'Wait one minute before requesting another code')
    try:
        from app.integrations.email_templates import otp_email
        subject, html, text = otp_email(code)
        send_email(email, subject, html, text, tags=['otp'])
    except Exception as exc:
        log_event('auth', 'otp_delivery_failed', f'Could not email a sign-in code to {email}', level='error',
                  actor_email=email, details={'error': type(exc).__name__})
        # OTP is not returned when delivery fails; request a new one after cooldown.
        raise HTTPException(503, 'Unable to send email. Please try again shortly.')
    log_event('auth', 'otp_requested', f'Sign-in code sent to {email}', actor_email=email,
              details={'simulated': settings.email_simulated})
    return {'message': 'Verification code sent', 'expires_in': 300, **({'demo_code': code} if settings.email_simulated else {})}


@router.post('/otp/verify')
def verify_otp(body: VerifyInput, request: Request, response: Response, db: Session = Depends(get_db)):
    email = str(body.email).lower()
    if not throttle('verify-ip:' + (client_ip(request) or 'unknown'), 30, 900):
        raise HTTPException(429, 'Too many attempts. Try again in 15 minutes.')
    if not validate_code(email, body.code):
        log_event('auth', 'otp_failed', f'Wrong or expired code for {email}', level='warning', actor_email=email)
        raise HTTPException(400, 'Invalid or expired code')
    # Only ever the student account: a code by email must not open the console.
    user = db.scalar(select(User).where(User.email == email, User.role == 'student'))
    if user and not user.is_active:
        log_event('auth', 'blocked_sign_in', f'Blocked student {email} tried to sign in', level='warning', user=user)
        raise HTTPException(403, 'This account is blocked. Contact Namma College support.')
    created = not user
    if not user:
        user = User(email=email, role='student')
        db.add(user)
        db.commit()
        db.refresh(user)
    sessions.start(db, user, request, response)
    log_event('auth', 'student_signed_up' if created else 'student_signed_in',
              f'{email} {"created an account" if created else "signed in"}', user=user)
    return {'user': public_user(user)}


@router.get('/me')
def me(user: User = Depends(current_user)):
    return {'user': public_user(user)}


@router.post('/logout')
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    user = sessions.end_current(db, request, sessions.STUDENT, 'signed out')
    sessions.clear_cookie(response, sessions.STUDENT)
    if user:
        log_event('auth', 'signed_out', f'{user.email} signed out', user=user)
    return {'message': 'Signed out'}


@router.get('/sessions')
def my_devices(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {'sessions': sessions.active(db, user.id, request.state.session_id)}


@router.post('/sessions/end-others')
def end_other_devices(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    count = sessions.end_all(db, user.id, 'signed out from another device', keep=request.state.session_id)
    db.commit()
    log_event('auth', 'signed_out_elsewhere', f'{user.email} signed out {count} other devices', user=user)
    return {'ended': count}


# ---------- staff ----------

def _open_console(user, request, response, db, event, message):
    session = sessions.start(db, user, request, response)
    user.last_login = {'at': datetime.now(timezone.utc).isoformat(), 'ip': session.ip, 'device': session.device,
                       'location': session.location}
    db.add(AuditLog(actor_id=user.id, action=event, resource='auth', details=user.last_login))
    db.commit()
    db.refresh(user)
    log_event('auth', event, message, user=user)
    return {'user': public_user(user)}


@router.post('/admin/login')
def admin_login(body: AdminLogin, request: Request, response: Response, db: Session = Depends(get_db)):
    email = str(body.email).lower()
    if not throttle('admin:' + (client_ip(request) or 'unknown'), 8, 900) or not throttle('admin-account:' + email, 20, 3600):
        raise HTTPException(429, 'Too many login attempts. Try again later.')
    user = db.scalar(select(User).where(User.email == email, User.role.in_(STAFF_ROLES)))
    correct = verify_password(body.password, (user and user.password_hash) or _DECOY)
    if not user or not user.password_hash or not correct:
        log_event('auth', 'admin_login_failed', f'Failed admin sign-in for {email}', level='warning', actor_email=email)
        raise HTTPException(401, 'Wrong email or password')
    if not user.is_active:
        log_event('auth', 'blocked_sign_in', f'Deactivated staff account {email} tried to sign in', level='warning', user=user)
        raise HTTPException(403, 'Your account is deactivated. Ask a super admin to turn it back on.')
    return _open_console(user, request, response, db, 'admin_signed_in', f'{user.email} signed in to the admin console')


@router.post('/admin/setup/check')
def setup_details(body: SetupToken, db: Session = Depends(get_db)):
    # In the body, not the URL: request URLs are written to the activity log.
    user = user_for_setup_token(body.token, db)
    return {'email': user.email, 'name': user.name, 'role': user.role}


@router.post('/admin/setup')
def setup_password(body: SetupPassword, request: Request, response: Response, db: Session = Depends(get_db)):
    if not throttle('setup:' + (client_ip(request) or 'unknown'), 10, 900):
        raise HTTPException(429, 'Too many attempts. Try again in 15 minutes.')
    user = user_for_setup_token(body.token, db)
    user.password_hash = hash_password(body.password)
    user.token_version = (user.token_version or 0) + 1      # the link works once
    sessions.end_all(db, user.id, 'password changed')
    return _open_console(user, request, response, db, 'staff_password_set', f'{user.email} chose a password and signed in')


@router.get('/admin/me')
def staff_me(user: User = Depends(current_staff)):
    return {'user': public_user(user)}


@router.post('/admin/logout')
def staff_logout(request: Request, response: Response, db: Session = Depends(get_db)):
    user = sessions.end_current(db, request, sessions.STAFF, 'signed out')
    sessions.clear_cookie(response, sessions.STAFF)
    if user:
        log_event('auth', 'signed_out', f'{user.email} signed out of the console', user=user)
    return {'message': 'Signed out'}
