"""Application-managed sign-in and password recovery endpoints."""
import hashlib
import logging
from datetime import timedelta
from threading import BoundedSemaphore

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
)
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import AuthSession, LoginFailure, PasswordResetToken, User, utcnow
from ..notifier import send_password_reset_email
from ..passwords import hash_password, new_token, token_digest, verify_password

log = logging.getLogger("issuedesk.auth")
router = APIRouter(tags=["Authentication"])
# Make failed logins for unknown identifiers take the same expensive hash path as
# failed logins for provisioned accounts, reducing account-enumeration timing.
DUMMY_PASSWORD_HASH = hash_password(new_token())
_password_hash_slots = BoundedSemaphore(settings.password_hash_concurrency)


def _with_password_hash_slot(operation, *args):
    """Bound concurrent memory-hard hashes to protect multi-worker instances."""
    if not _password_hash_slots.acquire(timeout=5):
        raise HTTPException(status_code=429, detail="Sign-in service is busy. Try again shortly.")
    try:
        return operation(*args)
    finally:
        _password_hash_slots.release()
GENERIC_RESET_RESPONSE = {
    "message": "If the address belongs to an active account, a password reset link will be sent shortly."
}


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class ForgotPasswordInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ResetPasswordInput(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=12, max_length=256)


def _normalise_email(value: str) -> str:
    email = value.strip().lower()
    if "@" not in email or any(character.isspace() for character in email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    return email


def _normalise_login_identifier(value: str) -> tuple[str, str]:
    identifier = value.strip()
    if "@" in identifier:
        return "email", _normalise_email(identifier)
    if not identifier or any(character.isspace() for character in identifier):
        raise HTTPException(status_code=422, detail="Enter a valid Employee ID or email address.")
    return "employee_id", identifier.lower()


def _cookie_secure(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"


@router.post("/auth/login")
def login(body: LoginInput, request: Request, response: Response, db: Session = Depends(get_db)):
    if settings.auth_mode != "password":
        raise HTTPException(status_code=404, detail="Not found.")
    identifier_type, identifier = _normalise_login_identifier(body.email)
    client_host = request.client.host if request.client else "unknown"
    attempt_hash = hashlib.sha256(f"{identifier}\0{client_host}".encode()).hexdigest()
    now = utcnow()
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    failures = db.scalar(select(func.count(LoginFailure.id)).where(
        LoginFailure.attempt_hash == attempt_hash,
        LoginFailure.created_at >= now - timedelta(minutes=15),
    )) or 0
    if failures >= 10:
        raise HTTPException(status_code=429, detail="Too many sign-in attempts. Try again in 15 minutes.")
    domain = settings.allowed_email_domain
    if identifier_type == "email":
        user = db.scalar(select(User).where(User.email == identifier))
    else:
        employee_matches = list(db.scalars(
            select(User).where(
                func.lower(User.employee_id) == identifier,
                User.employee_id != "",
            ).limit(2)
        ))
        user = employee_matches[0] if len(employee_matches) == 1 else None
    domain_allowed = not domain or bool(
        user and user.email.casefold().endswith("@" + domain.casefold())
    )
    valid_user = user is not None and user.is_active and bool(user.password_hash) and domain_allowed
    password_hash = user.password_hash if valid_user else DUMMY_PASSWORD_HASH
    password_matches = _with_password_hash_slot(verify_password, body.password, password_hash)
    if not valid_user or not password_matches:
        db.add(LoginFailure(attempt_hash=attempt_hash, created_at=now))
        db.commit()
        raise HTTPException(status_code=401, detail="Employee ID, email or password is incorrect.")

    db.execute(delete(LoginFailure).where(LoginFailure.attempt_hash == attempt_hash))
    raw_token = new_token()
    expires = utcnow() + timedelta(hours=settings.auth_session_hours)
    db.add(AuthSession(user_id=user.id, token_hash=token_digest(raw_token), expires_at=expires))
    db.commit()
    response.set_cookie(
        "tns_session", raw_token, max_age=settings.auth_session_hours * 3600,
        httponly=True, secure=_cookie_secure(request), samesite="lax", path="/",
    )
    return {"message": "Signed in.", "expires_at": expires.isoformat() + "Z"}


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw_token = request.cookies.get("tns_session", "")
    if raw_token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == token_digest(raw_token)))
        db.commit()
    response.delete_cookie("tns_session", path="/", httponly=True, secure=_cookie_secure(request), samesite="lax")
    return {"message": "Signed out."}


@router.post("/auth/forgot-password", status_code=202)
def forgot_password(
    body: ForgotPasswordInput,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    if settings.auth_mode != "password":
        raise HTTPException(status_code=404, detail="Not found.")
    email = _normalise_email(body.email)
    domain = settings.allowed_email_domain
    if domain and not email.endswith("@" + domain):
        return GENERIC_RESET_RESPONSE

    user = db.scalar(select(User).where(User.email == email))
    if user is None and email in settings.admin_emails:
        # The environment allowlist is the trusted bootstrap path for the first admin.
        user = User(email=email, name=email.split("@", 1)[0].replace(".", " ").title(), role="admin")
        db.add(user)
        db.flush()
    if user is None or not user.is_active:
        return GENERIC_RESET_RESPONSE
    if not settings.smtp_configured:
        log.warning("Password reset requested but SMTP delivery is not configured.")
        return GENERIC_RESET_RESPONSE

    now = utcnow()
    recent = db.scalar(select(PasswordResetToken.id).where(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.created_at >= now - timedelta(minutes=1),
    ).limit(1))
    if recent:
        return GENERIC_RESET_RESPONSE

    db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
    raw_token = new_token()
    db.add(PasswordResetToken(
        user_id=user.id,
        token_hash=token_digest(raw_token),
        expires_at=now + timedelta(minutes=30),
        created_at=now,
    ))
    db.commit()
    reset_url = f"{settings.app_url}/reset-password.html?token={raw_token}"
    background_tasks.add_task(send_password_reset_email, email, user.name, reset_url)
    return GENERIC_RESET_RESPONSE


@router.post("/auth/reset-password")
def reset_password(body: ResetPasswordInput, response: Response, db: Session = Depends(get_db)):
    if settings.auth_mode != "password":
        raise HTTPException(status_code=404, detail="Not found.")
    token_hash = token_digest(body.token)
    now = utcnow()
    # Claim the token with one atomic delete. Concurrent submissions cannot both
    # observe and consume the same valid reset link.
    user_id = db.scalar(delete(PasswordResetToken).where(
        PasswordResetToken.token_hash == token_hash,
        PasswordResetToken.expires_at > now,
    ).returning(PasswordResetToken.user_id))
    if user_id is None:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired. Request a new one.")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="This reset link is invalid or has expired. Request a new one.")
    user.password_hash = _with_password_hash_slot(hash_password, body.password)
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    db.commit()
    response.delete_cookie("tns_session", path="/", httponly=True, samesite="lax")
    return {"message": "Password updated. Sign in with your new password."}
