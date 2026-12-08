"""Google Workspace sign-in (through Azure App Service Authentication) and Google alerts."""
import base64
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import auth
from app.config import settings

from .test_api import create_ticket

SCHEMA = "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/"


def principal_header(claims: list[dict]) -> dict:
    blob = base64.b64encode(json.dumps({"auth_typ": "google", "claims": claims}).encode()).decode()
    return {"X-MS-CLIENT-PRINCIPAL": blob}


def google_user(email: str, name: str) -> dict:
    return principal_header([{"typ": SCHEMA + "emailaddress", "val": email}, {"typ": "name", "val": name}])


@pytest.fixture()
def easyauth(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "easyauth")


def test_reads_email_and_name_from_google_principal(easyauth):
    request = SimpleNamespace(headers=google_user("Asha.Rao@Example.org", "Asha Rao"))
    assert auth._identify(request) == ("asha.rao@example.org", "Asha Rao")


def test_falls_back_to_principal_name_header(easyauth):
    request = SimpleNamespace(headers={"X-MS-CLIENT-PRINCIPAL-NAME": "ravi@example.org"})
    assert auth._identify(request) == ("ravi@example.org", "Ravi")


def test_missing_or_garbled_identity_is_refused(easyauth):
    for headers in ({}, {"X-MS-CLIENT-PRINCIPAL": "not-base64-json"}):
        with pytest.raises(HTTPException) as err:
            auth._identify(SimpleNamespace(headers=headers))
        assert err.value.status_code == 401


def test_dev_header_is_ignored_when_google_sign_in_is_on(easyauth):
    with pytest.raises(HTTPException):
        auth._identify(SimpleNamespace(headers={"X-Dev-User": "admin@example.org"}))


def test_google_user_must_be_provisioned_by_it(client, easyauth):
    res = client.get("/api/me", headers=google_user("asha.rao@example.org", "Asha Rao"))
    assert res.status_code == 403
    assert "not provisioned" in res.json()["detail"]


def test_google_user_from_another_domain_is_refused(client, easyauth):
    res = client.get("/api/me", headers=google_user("someone@gmail.com", "Someone"))
    assert res.status_code == 403


def test_google_chat_message_is_posted_for_new_issue(client, sent, chat):
    create_ticket(client)
    assert len(chat) == 1
    assert "New ticket" in chat[0] and "Payroll portal access problem" in chat[0]
