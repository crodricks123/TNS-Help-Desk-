"""Resolve the authenticated principal and enforce active account access."""
import base64
import hashlib
import json
import os

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import AuthSession, User, utcnow
from .permissions import ROLE_CAPABILITIES, has_capability

if settings.auth_mode == "dev" and os.getenv("WEBSITE_SITE_NAME"):
    # WEBSITE_SITE_NAME exists only on Azure App Service.
    raise RuntimeError("AUTH_MODE=dev must never run on Azure. Set AUTH_MODE=password or easyauth.")

_SCHEMA = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/"
EMAIL_CLAIMS = {"emails", "email", "preferred_username", "upn", _SCHEMA + "emailaddress", _SCHEMA + "upn"}
NAME_CLAIMS = {"name", _SCHEMA + "name"}


def _read_principal(request: Request) -> tuple[str, str]:
    """Pull (email, name) out of the headers added by App Service Authentication."""
    email, name = "", ""
    blob = request.headers.get("X-MS-CLIENT-PRINCIPAL", "")
    if blob:
        try:
            principal = json.loads(base64.b64decode(blob + "=" * (-len(blob) % 4)))
            for claim in principal.get("claims", []):
                typ, val = claim.get("typ", ""), str(claim.get("val", ""))
                if not email and typ in EMAIL_CLAIMS and "@" in val:
                    email = val
                if not name and typ in NAME_CLAIMS:
                    name = val
        except (ValueError, TypeError, AttributeError):
            pass
    if not email:
        fallback = request.headers.get("X-MS-CLIENT-PRINCIPAL-NAME", "")
        if "@" in fallback:
            email = fallback
    return email.strip().lower(), name


def _identify(request: Request) -> tuple[str, str]:
    """Return (email, display name) from the request, or raise 401."""
    if settings.auth_mode == "easyauth":
        email, name = _read_principal(request)
    else:
        email, name = request.headers.get("X-Dev-User", "").strip().lower(), ""

    if not email or "@" not in email:
        raise HTTPException(status_code=401, detail="Sign in to use Issue Desk.")
    return email, name or email.split("@")[0].replace(".", " ").title()


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    if settings.auth_mode == "password":
        raw_token = request.cookies.get("tns_session", "")
        if not raw_token:
            raise HTTPException(status_code=401, detail="Sign in to use Issue Desk.")
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        session = db.scalar(select(AuthSession).where(
            AuthSession.token_hash == token_hash,
            AuthSession.expires_at > utcnow(),
        ))
        if session is None:
            raise HTTPException(status_code=401, detail="Sign in to use Issue Desk.")
        user = db.get(User, session.user_id)
        if user is None or not user.is_active:
            raise HTTPException(status_code=403, detail="Your help desk access is inactive. Contact an administrator.")
        if user.role not in ROLE_CAPABILITIES:
            raise HTTPException(status_code=403, detail="Your help desk role is invalid. Contact an administrator.")
        domain = settings.allowed_email_domain
        if domain and not user.email.endswith("@" + domain):
            raise HTTPException(status_code=403, detail=f"Only @{domain} accounts can use Issue Desk.")
        return user

    email, name = _identify(request)

    domain = settings.allowed_email_domain
    if domain and not email.endswith("@" + domain):
        raise HTTPException(status_code=403, detail=f"Only @{domain} accounts can use Issue Desk.")

    user = db.scalar(select(User).where(User.email == email))
    should_be_admin = email in settings.admin_emails
    if user is None:
        if not should_be_admin:
            raise HTTPException(
                status_code=403,
                detail="Your account is not provisioned for Issue Desk. Request access from the sign-in page.",
            )
        user = User(email=email, name=name, role="admin")
        db.add(user)
        db.commit()
    elif should_be_admin and user.role != "admin":
        user.role = "admin"
        db.commit()
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Your help desk access is inactive. Contact an administrator.")
    if user.role not in ROLE_CAPABILITIES:
        raise HTTPException(status_code=403, detail="Your help desk role is invalid. Contact an administrator.")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not has_capability(user.role, "system.manage"):
        raise HTTPException(status_code=403, detail="Only the admin can do this.")
    return user
