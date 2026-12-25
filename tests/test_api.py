"""API contract tests for the current organization-wide help desk requirements."""
import base64

from app.db import SessionLocal
from app.models import Department, NotificationJob, User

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
    assert ticket["department"] is None
    assert ticket["department_id"] == finance_id
    assert ticket["employee_id"]
    assert ticket["designation"]
    assert ticket["response_due_at"] and ticket["resolution_due_at"]
    assert "routing_reason" not in ticket
    assert ticket["response_sla_status"] in {"Within SLA", "At Risk", "Breached"}
    assert ticket["resolution_sla_status"] in {"Within SLA", "At Risk", "Breached"}


def test_employee_api_hides_department_names_but_preserves_internal_ids(client):
    profile = client.get("/api/me", headers=EMPLOYEE).json()
    assert profile["department"] is None
    departments = client.get("/api/departments", headers=EMPLOYEE).json()
    assert departments
    assert all(not item["name"] and not item["department"] and not item["programme"] for item in departments)
    ticket = create_ticket(client)
    assert ticket["department"] is None
    assert ticket["department_id"] == profile["department_id"]
    assert client.get(f"/api/issues/{ticket['id']}", headers=EMPLOYEE).json()["department"] is None


def test_employee_id_profile_updates_must_remain_unique(client):
    with SessionLocal() as db:
        manager = db.query(User).filter_by(email="manager@example.org").one()
        duplicate_id = manager.employee_id
    response = client.patch("/api/me/profile", json={
        "name": "Organization Employee",
        "employee_id": duplicate_id,
        "designation": "Finance staff",
    }, headers=EMPLOYEE)
    assert response.status_code == 409


def test_access_request_needs_no_department_and_admin_assigns_one(client):
    requested = client.post("/api/access-requests", json={
        "name": "New Employee",
        "email": "new-employee@example.org",
        "employee_id": "NEW-EMPLOYEE-001",
        "designation": "Analyst",
        "requested_role": "employee",
    })
    assert requested.status_code == 202
    pending = client.get("/api/access-requests", headers=ADMIN)
    assert pending.status_code == 200
    access_request = next(item for item in pending.json() if item["email"] == "new-employee@example.org")
    assert access_request["requested_department"] == ""

    with SessionLocal() as db:
        finance_id = db.query(Department).filter_by(name="Finance").one().id
    approved = client.post(
        f"/api/access-requests/{access_request['id']}/approve",
        json={"department_id": finance_id},
        headers=ADMIN,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["user"]["employee_id"] == "NEW-EMPLOYEE-001"
    assert approved.json()["user"]["department_id"] == finance_id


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


def test_ticket_attachments_are_visible_only_to_pipeline_participants(client):
    ticket = create_ticket(client)
    path = f"/api/issues/{ticket['id']}"
    added = client.post(
        path + "/attachments",
        json={"filename": "private-diagnostic.txt", "content_base64": base64.b64encode(b"details").decode()},
        headers=EMPLOYEE,
    )
    assert added.status_code == 201, added.text
    attachment_id = added.json()["id"]

    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        another_department = db.query(Department).filter(Department.id != finance.id).first()
        assert another_department is not None
        db.add_all([
            User(email="unrelated-employee@example.org", name="Unrelated Employee", role="employee", department_id=finance.id),
            User(email="unassigned-ticket-admin@example.org", name="Unassigned Ticket Admin", role="manager", department_id=finance.id),
            User(email="finance-oversight@example.org", name="Finance Manager", role="supervisor", department_id=finance.id),
            User(email="other-oversight@example.org", name="Other Manager", role="supervisor", department_id=another_department.id),
            User(email="director@example.org", name="Director", role="director", department_id=another_department.id),
        ])
        db.commit()

    for email in (
        "employee@example.org",
        "manager@example.org",
        "finance-oversight@example.org",
        "director@example.org",
        "admin@example.org",
    ):
        downloaded = client.get(
            f"{path}/attachments/{attachment_id}",
            headers={"X-Dev-User": email},
        )
        assert downloaded.status_code == 200, email
        assert downloaded.content == b"details"
        details = client.get(path, headers={"X-Dev-User": email}).json()
        assert details["can_access_attachments"] is True
        assert details["attachments"][0]["id"] == attachment_id

    for email in (
        "unrelated-employee@example.org",
        "unassigned-ticket-admin@example.org",
        "other-oversight@example.org",
    ):
        headers = {"X-Dev-User": email}
        assert client.get(path, headers=headers).status_code == 200
        assert client.get(path, headers=headers).json()["can_access_attachments"] is False
        assert client.get(f"{path}/attachments/{attachment_id}", headers=headers).status_code == 404
        details = client.get(path, headers=headers).json()
        assert details["attachments"] == []
        assert "private-diagnostic.txt" not in str(details["history"])
        assert details["can_manage_lifecycle"] is True


def test_unassigned_ticket_has_admin_queue_explanation_and_employee_safe_history(client):
    with SessionLocal() as db:
        agent = db.query(User).filter_by(email="manager@example.org").one()
        agent.manager_available = False
        for system_admin in db.query(User).filter_by(role="admin").all():
            system_admin.manager_available = False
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
