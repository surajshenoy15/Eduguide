import hashlib
import hmac
import secrets
from datetime import datetime, timezone, timedelta
from typing import Annotated
from fastapi import Cookie, Depends, HTTPException, Request, Response
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy.orm import Session
from .config import get_settings
from .database import get_db
from .models import User

settings = get_settings()
ph = PasswordHasher()
COOKIE_NAME = 'eduguide_session'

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

def make_token(user: User):
    return jwt.encode({'sub': user.id, 'role': user.role, 'exp': datetime.now(timezone.utc)+timedelta(days=7)}, settings.secret_key, algorithm='HS256')

def set_session(response: Response, user: User):
    response.set_cookie(COOKIE_NAME, make_token(user), httponly=True, secure=settings.cookie_secure, samesite='lax', max_age=604800, path='/')

def remove_session(response: Response):
    response.delete_cookie(COOKIE_NAME, path='/')

def current_user(token: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None, db: Session = Depends(get_db)) -> User:
    if not token:
        raise HTTPException(401, 'Login required')
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=['HS256'])
    except jwt.PyJWTError:
        raise HTTPException(401, 'Invalid or expired login')
    user = db.get(User, payload.get('sub'))
    if not user:
        raise HTTPException(401, 'User not found')
    return user

def admin_user(user: User = Depends(current_user)) -> User:
    if user.role not in ('super_admin','data_admin'):
        raise HTTPException(403, 'Admin access required')
    return user

def super_admin(user: User = Depends(admin_user)) -> User:
    if user.role != 'super_admin':
        raise HTTPException(403, 'Super admin access required')
    return user
