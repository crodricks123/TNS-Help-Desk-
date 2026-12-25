import pytest

from app.config import Settings
from app.db import SessionLocal
from app.main import SEQUENTIAL_ROUTING_MIGRATION, _migrate_default_routing_mode
from app.models import RuntimeSetting

from .conftest import ADMIN, as_user


def test_public_product_help_and_legal_pages_render(client):
    home = client.get("/", follow_redirects=False)
    assert home.status_code == 303
    assert home.headers["location"] == "/login.html"

    product = client.get("/product.html")
    assert product.status_code == 200
    assert "Find help and follow your ticket" in product.text
    assert "Example ticket" in product.text
    assert "public-demo-form" in product.text
    assert "Waiting for Requester" in product.text
    for name in ("Finance", "Procurement", "Facilities"):
        assert name not in product.text
    login = client.get("/login.html")
    assert "Work email or Employee ID" in login.text
    request_access = client.get("/request-access.html")
    assert "Organization department</label><select" not in request_access.text
    assert "Finance" not in request_access.text
    assert client.get("/api/auth/departments").status_code == 404

    help_page = client.get("/help.html")
    assert help_page.status_code == 200
    assert "Start with a search" not in help_page.text  # The empty state is interactive content.
    assert "public-help-query" in help_page.text

    for path, phrase in (
        ("/terms.html", "Draft for review"),
        ("/privacy.html", "Draft for review"),
        ("/login.html", "Forgot password?"),
        ("/forgot-password.html", "Send reset link"),
    ):
        page = client.get(path)
        assert page.status_code == 200
        assert phrase in page.text


def test_local_static_assets_are_not_cached(client):
    page = client.get("/admin")
    script = client.get("/js/app.js")

    assert page.status_code == 200
    assert script.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert script.headers["cache-control"] == "no-store"


def test_capr_mode_is_admin_managed_and_persisted(client):
    current = client.get("/api/capr-mode", headers=ADMIN)
    assert current.status_code == 200
    assert current.json()["mode"] in {"sequential", "active", "observe"}

    assert client.get("/api/capr-mode", headers=as_user("employee@example.org")).status_code == 403
    assert client.put("/api/capr-mode", json={"mode": "not-a-mode"}, headers=ADMIN).status_code == 422

    saved = client.put("/api/capr-mode", json={"mode": "observe"}, headers=ADMIN)
    assert saved.status_code == 200
    assert saved.json() == {"mode": "observe", "source": "database"}
    assert client.get("/api/capr-mode", headers=ADMIN).json()["mode"] == "observe"


@pytest.mark.parametrize("deployment_marker", ["VERCEL", "WEBSITE_SITE_NAME"])
def test_dev_header_auth_is_rejected_on_hosted_platforms(monkeypatch, deployment_marker):
    monkeypatch.setenv("AUTH_MODE", "dev")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://example:example@localhost/db")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv(deployment_marker, "hosted")
    with pytest.raises(RuntimeError, match="only allowed in a local development"):
        Settings()


@pytest.mark.parametrize("deployment_env", ["staging", "production"])
def test_dev_header_auth_is_rejected_for_deployed_environment(monkeypatch, deployment_env):
    monkeypatch.setenv("AUTH_MODE", "dev")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///./test.db")
    monkeypatch.setenv("APP_ENV", deployment_env)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_URL", raising=False)
    monkeypatch.delenv("WEBSITE_SITE_NAME", raising=False)
    with pytest.raises(RuntimeError, match="only allowed in a local development"):
        Settings()


def test_password_auth_requires_https_app_url_in_production(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "password")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_URL", "http://127.0.0.1:8000")
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_URL", raising=False)
    monkeypatch.delenv("WEBSITE_SITE_NAME", raising=False)
    with pytest.raises(RuntimeError, match="APP_URL must use HTTPS"):
        Settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("AI_API_URL", "http://localhost.attacker.test/v1"),
        ("APP_URL", "http://127.0.0.1.attacker.test"),
        ("GOOGLE_CHAT_WEBHOOK_URL", "http://chat.googleapis.com/webhook"),
        ("GOOGLE_CHAT_WEBHOOK_URL", "https://"),
    ],
)
def test_endpoint_urls_reject_malformed_or_nonlocal_http(monkeypatch, name, value):
    monkeypatch.setenv("AUTH_MODE", "password")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_URL", "http://127.0.0.1:8000")
    monkeypatch.setenv(name, value)

    with pytest.raises(RuntimeError, match=name):
        Settings()


def test_endpoint_urls_allow_https_and_local_development_http(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "password")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("APP_URL", "http://localhost:8000")
    monkeypatch.setenv("AI_API_URL", "http://localhost:9000/v1")
    monkeypatch.setenv("GOOGLE_CHAT_WEBHOOK_URL", "https://chat.googleapis.com/webhook")

    settings = Settings()

    assert settings.app_url == "http://localhost:8000"
    assert settings.ai_api_url == "http://localhost:9000/v1"
    assert settings.google_chat_webhook == "https://chat.googleapis.com/webhook"


def test_sequential_ticket_assignment_is_the_default(monkeypatch):
    monkeypatch.delenv("CAPR_MODE", raising=False)
    assert Settings().capr_mode == "sequential"


def test_legacy_routing_override_migrates_to_sequential_once(client):
    with SessionLocal() as db:
        db.delete(db.get(RuntimeSetting, SEQUENTIAL_ROUTING_MIGRATION))
        db.get(RuntimeSetting, "capr_mode").value = "active"
        db.commit()
        _migrate_default_routing_mode(db)

    with SessionLocal() as db:
        assert db.get(RuntimeSetting, "capr_mode").value == "sequential"
