import os
import tempfile

# Settings are read when the app is imported, so set them first.
_db_file = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_db_file}"
os.environ["AUTH_MODE"] = "dev"
os.environ["SEED_DEMO"] = "1"
os.environ["ADMIN_EMAILS"] = "admin@example.org"
os.environ.pop("ISSUE_NOTIFICATION_EMAILS", None)
os.environ.pop("GOOGLE_SHEETS_SPREADSHEET_ID", None)
os.environ.pop("GOOGLE_SHEETS_APPS_SCRIPT_URL", None)
os.environ.pop("GOOGLE_SHEETS_APPS_SCRIPT_TOKEN", None)
os.environ.pop("GOOGLE_SHEETS_SERVICE_ACCOUNT_FILE", None)
os.environ.pop("GOOGLE_SHEETS_SERVICE_ACCOUNT_JSON", None)
os.environ["ALLOWED_EMAIL_DOMAIN"] = "example.org"
os.environ.pop("WEBSITE_SITE_NAME", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import notifier  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
    with TestClient(app) as c:
        # Mutation requests are protected by the app's double-submit CSRF check.
        c.cookies.set("tns_csrf", "test-csrf-token")
        c.headers.update({"X-CSRF-Token": "test-csrf-token"})
        yield c


@pytest.fixture()
def sent(monkeypatch):
    """Collects every email the app tries to send."""
    box = []
    monkeypatch.setattr(notifier, "send_email", lambda to, subject, body, **kwargs: box.append((sorted(to), subject, body)))
    return box


@pytest.fixture()
def chat(monkeypatch):
    """Collects every Google Chat message the app tries to post."""
    box = []
    monkeypatch.setattr(notifier, "post_chat_message", lambda text: box.append(text))
    return box


def as_user(email: str) -> dict:
    return {"X-Dev-User": email}


ADMIN = as_user("admin@example.org")
TRAINING = as_user("manager-c2tc@example.org")
TRAINING_EMPLOYEE = as_user("employee-c2tc@example.org")
PLACEMENT = as_user("manager-c2fc@example.org")
PLACEMENT_EMPLOYEE = as_user("employee-c2fc@example.org")
