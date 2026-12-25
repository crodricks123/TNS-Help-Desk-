import asyncio
import hmac
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

# pyright: reportMissingImports=false
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
import sqlalchemy.dialects.sqlite

from . import models
from .api import router
from .config import settings
from .db import Base, SessionLocal, engine, migrate_schema
from .seed import seed
from .workflow import run_notification_worker, run_workflow_worker

logging.basicConfig(level=logging.INFO)

STATIC_DIR = Path(__file__).parent / "static"
SEQUENTIAL_ROUTING_MIGRATION = "routing_mode_sequential_default_v1"


def _migrate_default_routing_mode(db):
    insert = sqlalchemy.dialects.sqlite.insert if db.bind.dialect.name == "sqlite" else postgresql_insert
    migration = db.execute(
        insert(models.RuntimeSetting)
        .values(key=SEQUENTIAL_ROUTING_MIGRATION, value="applied")
        .on_conflict_do_nothing(index_elements=["key"])
    )
    if migration.rowcount:
        mode = db.get(models.RuntimeSetting, "capr_mode")
        if mode is None:
            db.add(models.RuntimeSetting(key="capr_mode", value="sequential"))
        else:
            mode.value = "sequential"
    db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    migrate_schema()
    with SessionLocal() as db:
        seed(db)
        _migrate_default_routing_mode(db)
    workers = []
    if settings.run_background_workers:
        workers.append(asyncio.create_task(run_workflow_worker(), name="ticket-workflow"))
        workers.append(asyncio.create_task(run_notification_worker(), name="notification-outbox"))
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


app = FastAPI(title="TNS Help Desk", version="1.0.0", lifespan=lifespan)
app.include_router(router)


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, exc: RequestValidationError):
    """Return concise, consistent validation details without echoing request values."""
    errors = [
        {"field": ".".join(str(part) for part in error.get("loc", ())[1:]), "message": error.get("msg", "Invalid value.")}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"detail": "The request contains invalid fields.", "errors": errors},
    )


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """Log unexpected failures and keep implementation details out of responses."""
    logging.exception("Unhandled request failure for %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "The service could not complete your request. Try again later."},
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    safe_methods = {"GET", "HEAD", "OPTIONS", "TRACE"}
    csrf_cookie = request.cookies.get("tns_csrf", "")
    csrf_header = request.headers.get("X-CSRF-Token", "")
    if request.url.path.startswith("/api/") and request.method.upper() not in safe_methods:
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            response = JSONResponse(status_code=403, content={"detail": "Refresh the page and try the request again."})
        else:
            response = await call_next(request)
    else:
        response = await call_next(request)
    if not csrf_cookie:
        secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"
        response.set_cookie(
            "tns_csrf", secrets.token_urlsafe(32), secure=secure,
            httponly=False, samesite="lax", path="/",
        )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer" if request.url.path == "/reset-password.html" else "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    )
    if request.url.path.startswith("/api/") or request.url.path in {
        "/forgot-password.html", "/reset-password.html", "/login.html",
    }:
        response.headers["Cache-Control"] = "no-store"
    elif settings.app_env not in {"production", "prod", "staging"}:
        response.headers["Cache-Control"] = "no-store"
    if request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# Authenticated users enter through separate role URLs. The frontend verifies
# the signed-in role and routes the user to the matching workspace.
@app.get("/employee", include_in_schema=False)
@app.get("/admin", include_in_schema=False)
@app.get("/manager", include_in_schema=False)
@app.get("/supervisor", include_in_schema=False)
@app.get("/director", include_in_schema=False)
def role_workspace():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/", include_in_schema=False)
def product_home():
    """Send the help-desk entry point to sign-in."""
    return RedirectResponse("/login.html", status_code=303)


# The browser app is plain HTML, CSS and JavaScript served by the same service,
# so there is only one thing to deploy.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
