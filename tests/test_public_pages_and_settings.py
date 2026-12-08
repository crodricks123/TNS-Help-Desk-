from .conftest import ADMIN, as_user
from app.config import Settings
import pytest


def test_public_product_help_and_legal_pages_render(client):
    home = client.get("/")
    assert home.status_code == 200
    assert "Help is closer than you think." in home.text
    assert "DEMO DATA" in home.text
    assert "public-demo-form" in home.text
    assert "Waiting for Requester" in home.text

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


def test_capr_mode_is_admin_managed_and_persisted(client):
    current = client.get("/api/capr-mode", headers=ADMIN)
    assert current.status_code == 200
    assert current.json()["mode"] in {"active", "observe"}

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
