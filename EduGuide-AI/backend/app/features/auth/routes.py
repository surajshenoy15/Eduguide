from fastapi import APIRouter, Depends, HTTPException, Request, Response
from app.core.activity import log_event, set_actor
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.core.database import get_db
from app.core.models import User, AuditLog
from app.core.config import get_settings
from app.core.otp_store import request_code, validate_code, throttle
from app.core.security import current_user, hash_password, verify_password, make_otp, set_session, remove_session
from app.integrations.brevo import send_email

router = APIRouter(prefix='/auth',tags=['Authentication'])
settings = get_settings()

class EmailInput(BaseModel):
    email: EmailStr

class VerifyInput(EmailInput):
    code: str = Field(min_length=6,max_length=6,pattern=r'^\d{6}$')

class AdminLogin(EmailInput):
    password: str


def public_user(user):
    return {'id':user.id,'email':user.email,'role':user.role}

@router.post('/otp/request')
def request_otp(body: EmailInput, request: Request):
    email = str(body.email).lower()
    if email == settings.admin_email.lower():
        raise HTTPException(403,'This address uses the admin sign-in page')
    ip=request.client.host if request.client else 'unknown'
    if not throttle('request-ip:'+ip,20,3600):
        raise HTTPException(429,'Too many requests from this connection')
    code = settings.demo_otp_code if settings.email_simulated else make_otp()
    if not request_code(email,code):
        raise HTTPException(429,'Wait one minute before requesting another code')
    try:
        from app.integrations.email_templates import otp_email
        subject, html, text = otp_email(code)
        send_email(email, subject, html, text, tags=['otp'])
    except Exception as exc:
        log_event('auth', 'otp_delivery_failed', f'Could not email a sign-in code to {email}', level='error',
                  actor_email=email, details={'error': type(exc).__name__})
        # OTP is not returned when delivery fails; request a new one after cooldown.
        raise HTTPException(503,'Unable to send email. Please try again shortly.')
    log_event('auth', 'otp_requested', f'Sign-in code sent to {email}', actor_email=email,
              details={'simulated': settings.email_simulated})
    return {'message':'Verification code sent','expires_in':300, **({'demo_code':code} if settings.email_simulated else {})}

@router.post('/otp/verify')
def verify_otp(body: VerifyInput, response: Response, db:Session=Depends(get_db)):
    email=str(body.email).lower()
    if not validate_code(email,body.code):
        log_event('auth', 'otp_failed', f'Wrong or expired code for {email}', level='warning', actor_email=email)
        raise HTTPException(400,'Invalid or expired code')
    user=db.scalar(select(User).where(User.email==email))
    if user and user.role != 'student':
        raise HTTPException(403,'Student login cannot access staff accounts')
    created = not user
    if not user:
        user=User(email=email,role='student')
        db.add(user)
        db.commit()
        db.refresh(user)
    set_session(response,user)
    set_actor(user)
    log_event('auth', 'student_signed_up' if created else 'student_signed_in',
              f'{email} {"created an account" if created else "signed in"}', user=user)
    return {'user':public_user(user)}

@router.post('/admin/login')
def admin_login(body: AdminLogin, request: Request, response: Response,db:Session=Depends(get_db)):
    ip=request.client.host if request.client else 'unknown'
    if not throttle('admin:'+ip,8,900):
        raise HTTPException(429,'Too many login attempts')
    user=db.scalar(select(User).where(User.email==str(body.email).lower()))
    if not user or user.role not in ('super_admin','data_admin') or not user.password_hash or not verify_password(body.password,user.password_hash):
        log_event('auth', 'admin_login_failed', f'Failed admin sign-in for {str(body.email).lower()}',
                  level='warning', actor_email=str(body.email).lower())
        raise HTTPException(401,'Invalid credentials')
    set_session(response,user)
    set_actor(user)
    log_event('auth', 'admin_signed_in', f'{user.email} signed in to the admin console', user=user)
    db.add(AuditLog(actor_id=user.id,action='admin_login',resource='auth'))
    db.commit()
    return {'user':public_user(user)}

@router.post('/logout')
def logout(response:Response):
    log_event('auth', 'signed_out', 'Signed out')
    remove_session(response)
    return {'message':'Signed out'}

@router.get('/me')
def me(user:User=Depends(current_user)):
    return {'user':public_user(user)}
