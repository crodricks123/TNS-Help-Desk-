"""End-to-end email/password login contract used by run-local.bat."""
from sqlalchemy import select
from urllib.parse import parse_qs, urlparse

from app import seed as seed_module
from app.api import authentication
from app.config import settings
from app.db import SessionLocal
from app.models import Department, User
from app.passwords import hash_password, verify_password


def test_password_login_rate_limits_repeated_failures(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "password")
    monkeypatch.setattr(authentication, "_with_password_hash_slot", lambda *_args: False)
    for _ in range(10):
        response = client.post("/api/auth/login", json={
            "email": "unknown@example.org", "password": "incorrect",
        })
        assert response.status_code == 401
        assert response.json()["detail"] == "Email or password is incorrect."

    limited = client.post("/api/auth/login", json={
        "email": "unknown@example.org", "password": "incorrect",
    })
    assert limited.status_code == 429


def test_password_login_opens_each_seeded_role_workspace(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "password")
    with SessionLocal() as db:
        finance = db.scalar(select(Department).where(Department.name == "Finance"))
        password_hash = hash_password("LocalTest12345")
        accounts = (
            ("local-admin@example.org", "Local Admin", "admin"),
            ("local-employee@example.org", "Local Employee", "employee"),
            ("local-agent@example.org", "Local Ticket Admin", "manager"),
            ("local-manager@example.org", "Local Manager", "supervisor"),
            ("local-director@example.org", "Local Director", "director"),
        )
        for email, name, role in accounts:
            db.add(User(
                email=email,
                name=name,
                role=role,
                department_id=None if role == "admin" else finance.id,
                employee_id="TEST-001" if role == "employee" else "",
                designation="Test Employee" if role == "employee" else "",
                password_hash=password_hash,
            ))
        db.commit()

    assert client.get("/login.html").status_code == 200
    assert client.get("/js/login.js").status_code == 200
    for email, _name, role in accounts:
        wrong = client.post("/api/auth/login", json={"email": email, "password": "incorrect"})
        assert wrong.status_code == 401
        signed_in = client.post("/api/auth/login", json={"email": email, "password": "LocalTest12345"})
        assert signed_in.status_code == 200, signed_in.text
        assert "tns_session" in signed_in.cookies
        me = client.get("/api/me")
        assert me.status_code == 200, me.text
        assert me.json()["role"] == role
        signed_out = client.post("/api/auth/logout")
        assert signed_out.status_code == 200


def test_local_test_account_seed_preserves_password_reset(client, monkeypatch):
    monkeypatch.setattr(settings, "seed_local_test_accounts", True)
    monkeypatch.setenv("LOCAL_TEST_ADMIN_EMAIL", "admin@example.org")
    monkeypatch.setenv("LOCAL_TEST_ADMIN_PASSWORD", "Admin1234567")
    for key, value in {
        "LOCAL_TEST_EMPLOYEE_EMAIL": "employee.finance@example.org",
        "LOCAL_TEST_EMPLOYEE_2_EMAIL": "employee.admin@example.org",
        "LOCAL_TEST_EMPLOYEE_3_EMAIL": "employee.procurement@example.org",
        "LOCAL_TEST_EMPLOYEE_4_EMAIL": "employee.hr@example.org",
        "LOCAL_TEST_EMPLOYEE_5_EMAIL": "employee.facilities@example.org",
    }.items():
        monkeypatch.setenv(key, value)
    with SessionLocal() as db:
        seed_module._seed_local_test_accounts(db)
        admin = db.scalar(select(User).where(User.email == "admin@example.org"))
        admin.password_hash = hash_password("ChangedPassword123")
        db.commit()
        seed_module._seed_local_test_accounts(db)
        admin = db.scalar(select(User).where(User.email == "admin@example.org"))
        assert verify_password("ChangedPassword123", admin.password_hash)
        employee_emails = (
            "employee.finance@example.org", "employee.admin@example.org",
            "employee.procurement@example.org", "employee.hr@example.org",
            "employee.facilities@example.org",
        )
        employees = list(db.scalars(select(User).where(User.email.in_(employee_emails))))
        assert len(employees) == 5
        assert {employee.department.name for employee in employees} == {"Admin", "Finance", "Procurement", "HR", "Facilities"}


def test_local_test_employee_email_tag_overrides_seed_fallback_department():
    assert seed_module._local_test_department_from_email("employee.hr@example.org", "Finance") == "HR"
    assert seed_module._local_test_department_from_email("employee.procurement@example.org", "Finance") == "Procurement"


def test_local_password_reset_email_token_updates_persisted_password(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "password")
    monkeypatch.setattr(settings, "smtp_configured", True)
    monkeypatch.setattr(settings, "app_url", "http://127.0.0.1:8000")
    sent = []
    monkeypatch.setattr(authentication, "send_password_reset_email", lambda email, name, url: sent.append((email, url)))
    with SessionLocal() as db:
        finance = db.scalar(select(Department).where(Department.name == "Finance"))
        db.add(User(
            email="reset-user@example.org", name="Reset User", role="employee",
            department_id=finance.id, password_hash=hash_password("OriginalPassword123"),
        ))
        db.commit()

    requested = client.post("/api/auth/forgot-password", json={"email": "reset-user@example.org"})
    assert requested.status_code == 202
    assert len(sent) == 1
    token = parse_qs(urlparse(sent[0][1]).query)["token"][0]
    changed = client.post("/api/auth/reset-password", json={"token": token, "password": "NewPassword45678"})
    assert changed.status_code == 200
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "reset-user@example.org"))
        assert verify_password("NewPassword45678", user.password_hash)
    assert client.post("/api/auth/login", json={"email": "reset-user@example.org", "password": "NewPassword45678"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "reset-user@example.org", "password": "OriginalPassword123"}).status_code == 401
    assert client.post("/api/auth/reset-password", json={"token": token, "password": "AnotherPassword123"}).status_code == 400

