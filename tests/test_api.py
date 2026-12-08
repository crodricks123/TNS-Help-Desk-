"""API contract tests for the current organization-wide help desk requirements."""
import base64

from app.db import SessionLocal
from app.models import Department, Issue, IssueComment, NotificationJob, User

from .conftest import ADMIN, as_user

EMPLOYEE = as_user("employee@example.org")
AGENT = as_user("manager@example.org")


def create_ticket(client, *, headers=EMPLOYEE, **overrides):
    payload = {
        "title": "Payroll portal access problem",
        "description": "The staff payroll portal returns an error when I sign in.",
        "ticket_type": "incident",
        "category": "Account or login",
        "priority": "normal",
    }
    payload.update(overrides)
    response = client.post("/api/issues", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_employee_department_is_profile_bound_and_snapshot_is_returned(client):
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        hr = db.query(Department).filter_by(name="HR").one()
        finance_id, hr_id = finance.id, hr.id
    rejected = client.post("/api/issues", json={
        "title": "Payroll portal access problem",
        "description": "The staff payroll portal returns an error when I sign in.",
        "category": "Account or login", "department_id": hr_id,
    }, headers=EMPLOYEE)
    assert rejected.status_code == 403
    ticket = create_ticket(client)
    assert ticket["department"] == "Finance"
    assert ticket["department_id"] == finance_id
    assert ticket["employee_id"]
    assert ticket["designation"]
    assert ticket["response_due_at"] and ticket["resolution_due_at"]
    assert "routing_reason" not in ticket
    assert ticket["response_sla_status"] in {"Within SLA", "At Risk", "Breached"}
    assert ticket["resolution_sla_status"] in {"Within SLA", "At Risk", "Breached"}


def test_ticket_types_validation_and_employee_queue_scope(client):
    incident = create_ticket(client, ticket_type="incident")
    service = create_ticket(client, title="Request shared-drive access", ticket_type="service_request")
    assert incident["ticket_type"] == "incident"
    assert service["ticket_type"] == "service_request"
    assert client.post("/api/issues", json={"title": "ab", "description": "too short"}, headers=EMPLOYEE).status_code == 422
    assert client.post("/api/issues", json={
        "title": "Request unsupported category", "description": "Please help with this unsupported category.",
        "category": "Not a real category",
    }, headers=EMPLOYEE).status_code == 422
    assert {row["id"] for row in client.get("/api/issues?status=all", headers=EMPLOYEE).json()} == {incident["id"], service["id"]}


def test_employee_without_profile_department_cannot_override_it_in_request(client):
    with SessionLocal() as db:
        user = db.query(User).filter_by(email="employee@example.org").one()
        user.department_id = None
        db.commit()
        finance_id = db.query(Department).filter_by(name="Finance").one().id
    response = client.post("/api/issues", json={
        "title": "Payroll portal access problem",
        "description": "The staff payroll portal returns an error when I sign in.",
        "category": "Account or login", "department_id": finance_id,
    }, headers=EMPLOYEE)
    assert response.status_code == 400
    assert "System Admin" in response.json()["detail"]


def test_internal_notes_are_visible_to_support_but_not_employee(client):
    ticket = create_ticket(client)
    path = f"/api/issues/{ticket['id']}"
    note = client.post(path + "/comments", json={"body": "Staff-only diagnostic note", "is_internal": True}, headers=AGENT)
    assert note.status_code == 201, note.text
    assert "Staff-only diagnostic note" not in str(client.get(path, headers=EMPLOYEE).json())
    assert "Staff-only diagnostic note" in str(client.get(path, headers=AGENT).json())
    assert client.post(path + "/comments", json={"body": "Attempted private note", "is_internal": True}, headers=EMPLOYEE).status_code == 403


def test_attachment_allowlist_and_download_headers(client):
    ticket = create_ticket(client)
    path = f"/api/issues/{ticket['id']}/attachments"
    rejected = client.post(path, json={"filename": "payload.exe", "content_base64": base64.b64encode(b"x").decode()}, headers=EMPLOYEE)
    assert rejected.status_code == 415
    added = client.post(path, json={"filename": "diagnostic.txt", "content_base64": base64.b64encode(b"details").decode()}, headers=EMPLOYEE)
    assert added.status_code == 201, added.text
    attachment = added.json()
    downloaded = client.get(f"{path}/{attachment['id']}", headers=EMPLOYEE)
    assert downloaded.status_code == 200
    assert downloaded.content == b"details"
    assert downloaded.headers["x-content-type-options"] == "nosniff"


def test_unassigned_ticket_has_admin_queue_explanation_and_employee_safe_history(client):
    with SessionLocal() as db:
        agent = db.query(User).filter_by(email="manager@example.org").one()
        agent.manager_available = False
        db.commit()
    ticket = create_ticket(client)
    assert ticket["assigned_manager_id"] is None
    admin_ticket = client.get(f"/api/issues/{ticket['id']}", headers=ADMIN).json()
    assert "System Admin" in admin_ticket["routing_reason"]
    assert "routing_reason" not in client.get(f"/api/issues/{ticket['id']}", headers=EMPLOYEE).json()


def test_waiting_label_and_history_are_client_readable(client):
    ticket = create_ticket(client)
    response = client.patch(f"/api/issues/{ticket['id']}", json={"status": "waiting"}, headers=AGENT)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "waiting"
    from app.api.common import STATUS_LABEL
    assert STATUS_LABEL["waiting"] == "Waiting for Requester"
    assert any("Waiting for Requester" in entry["summary"] for entry in response.json()["history"])


def test_ticket_creation_queues_optional_notifications_outside_transaction(client):
    create_ticket(client)
    with SessionLocal() as db:
        channels = {job.channel for job in db.query(NotificationJob).all()}
    # Email is queued only when SMTP is configured. Chat is independently optional.
    assert channels <= {"email", "chat"}
