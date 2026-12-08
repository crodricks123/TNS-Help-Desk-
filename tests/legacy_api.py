import base64
import json

from sqlalchemy import select

from app import notifier
from app.config import settings
from app.db import SessionLocal, migrate_schema
from app.models import Issue, SheetSyncAttempt, SheetSyncJob, User, utcnow
from app import sheets_sync

from .conftest import ADMIN, PLACEMENT, PLACEMENT_EMPLOYEE, TRAINING, TRAINING_EMPLOYEE, as_user

NEW_ISSUE = {
    "title": "Lab 2 projector not working",
    "description": "The projector does not detect any laptop since Monday morning.",
    "category": "Printer or projector",
    "priority": "high",
}


def raise_issue(client, headers=TRAINING_EMPLOYEE, **overrides):
    return client.post("/api/issues", json={**NEW_ISSUE, **overrides}, headers=headers)


# ---------- access ----------

def test_requires_sign_in(client):
    assert client.get("/api/issues").status_code == 401


def test_rejects_other_email_domains(client):
    res = client.get("/api/me", headers=as_user("someone@gmail.com"))
    assert res.status_code == 403


def test_health_and_static_page(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    page = client.get("/")
    assert page.status_code == 200 and "TNS Help Desk" in page.text
    for path, title in (
        ("/admin-sign-in.html", "Administrator sign in"),
        ("/admin-sign-up.html", "Administrator access"),
        ("/employee-sign-in.html", "Employee sign in"),
        ("/employee-sign-up.html", "Request employee access"),
        ("/manager-sign-in.html", "Manager sign in"),
        ("/manager-sign-up.html", "Request manager access"),
        ("/director-sign-in.html", "Director sign in"),
        ("/director-sign-up.html", "Request director access"),
    ):
        response = client.get(path)
        assert response.status_code == 200 and title in response.text
    assert "/manager-sign-up.html" in page.text and "/director-sign-in.html" in page.text


def test_company_programmes_are_seeded_exactly(client):
    programmes = client.get("/api/programs", headers=ADMIN)
    assert programmes.status_code == 200
    assert [program["name"] for program in programmes.json()] == ["C2TC", "C2FC", "C2C", "C2IC"]


def test_each_program_routes_employee_ticket_to_its_manager(client):
    programs = {
        item["name"]: item["id"]
        for item in client.get("/api/programs", headers=ADMIN).json()
    }
    for code in ("C2TC", "C2FC", "C2C", "C2IC"):
        employee_email = f"employee-{code.lower()}@example.org"
        result = raise_issue(
            client,
            headers=as_user(employee_email),
            title=f"{code} support request",
            department_id=programs[code],
        )
        assert result.status_code == 201
        ticket = result.json()
        assert ticket["program"] == code
        assert ticket["assigned_manager"] == f"{code} Manager"


def test_access_request_requires_it_approval_before_sign_in(client):
    request_data = {
        "name": "Avery Employee",
        "email": "avery@example.org",
        "requested_role": "employee",
        "requested_department": "C2TC",
        "message": "New starter",
    }
    first = client.post("/api/access-requests", json=request_data)
    duplicate = client.post("/api/access-requests", json=request_data)
    assert first.status_code == duplicate.status_code == 202
    assert first.json() == duplicate.json()
    assert client.get("/api/me", headers=as_user("avery@example.org")).status_code == 403

    pending = client.get("/api/access-requests", headers=ADMIN)
    assert pending.status_code == 200
    assert len(pending.json()) == 1
    departments = client.get("/api/departments", headers=ADMIN).json()
    training_id = next(department["id"] for department in departments if department["name"] == "C2TC")
    approved = client.post(
        f"/api/access-requests/{pending.json()[0]['id']}/approve",
        json={"department_id": training_id},
        headers=ADMIN,
    )
    assert approved.status_code == 200
    assert approved.json()["user"]["role"] == "employee"
    assert approved.json()["user"]["department"] == "C2TC"
    assert client.get("/api/me", headers=as_user("avery@example.org")).json()["role"] == "employee"


def test_access_request_roles_cannot_be_self_assigned_as_admin(client):
    for role in ("manager", "director", "admin", "owner"):
        response = client.post(
            "/api/access-requests",
            json={
                "name": "Applicant",
                "email": f"applicant-{role}@example.org",
                "requested_role": role,
                "requested_department": "C2TC" if role == "manager" else "",
            },
        )
        if role in {"manager", "director", "admin"}:
            assert response.status_code == 202
        else:
            assert response.status_code == 422
    requested_roles = {
        request["requested_role"] for request in client.get("/api/access-requests", headers=ADMIN).json()
    }
    assert requested_roles == {"manager", "director", "admin"}


def test_it_approval_provisions_manager_and_director_roles(client):
    department_id = next(
        department["id"]
        for department in client.get("/api/departments", headers=ADMIN).json()
        if department["name"] == "C2TC"
    )
    for role in ("manager", "director"):
        email = f"approved-{role}@example.org"
        submitted = client.post(
            "/api/access-requests",
            json={
                "name": f"Approved {role.title()}",
                "email": email,
                "requested_role": role,
                "requested_department": "C2TC" if role == "manager" else "",
            },
        )
        assert submitted.status_code == 202
        request = next(
            item for item in client.get("/api/access-requests", headers=ADMIN).json()
            if item["email"] == email
        )
        approved = client.post(
            f"/api/access-requests/{request['id']}/approve",
            json={"department_id": department_id if role == "manager" else None},
            headers=ADMIN,
        )
        assert approved.status_code == 200
        assert approved.json()["user"]["role"] == role
        assert client.get("/api/me", headers=as_user(email)).json()["role"] == role


def test_access_request_admin_review_is_protected(client):
    assert client.get("/api/access-requests").status_code == 401
    assert client.get("/api/access-requests", headers=TRAINING).status_code == 403


def test_auth_config_only_exposes_current_auth_mode(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "easyauth")
    response = client.get("/api/auth/config")
    assert response.status_code == 200
    assert response.json() == {"auth_mode": "easyauth"}


def test_dev_signup_creates_employee_account(client):
    response = client.post(
        "/api/dev/signup",
        json={"name": "New User", "email": "new-user@example.org", "account_type": "employee"},
    )
    assert response.status_code == 201
    assert response.json()["name"] == "New User"
    assert response.json()["role"] == "employee"


def test_dev_signup_normalizes_email_and_rejects_blank_name(client):
    response = client.post(
        "/api/dev/signup",
        json={"name": "  New User ", "email": " New-User@Example.org ", "account_type": "employee"},
    )
    assert response.status_code == 201
    assert response.json()["email"] == "new-user@example.org"
    assert response.json()["name"] == "New User"
    blank_name = client.post(
        "/api/dev/signup",
        json={"name": "   ", "email": "blank@example.org", "account_type": "employee"},
    )
    assert blank_name.status_code == 422


def test_dev_signup_admin_requires_allowlisted_email(client):
    response = client.post(
        "/api/dev/signup",
        json={"name": "New Admin", "email": "new-admin@example.org", "account_type": "admin"},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "This email is not approved for administrator access."


def test_allowlisted_admin_signup_cannot_be_downgraded_to_employee(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_emails", ["approved@example.org"])
    response = client.post(
        "/api/dev/signup",
        json={"name": "Approved Admin", "email": "approved@example.org", "account_type": "employee"},
    )
    assert response.status_code == 403
    users = client.get("/api/users", headers=ADMIN).json()
    assert not any(user["email"] == "approved@example.org" for user in users)


def test_allowlisted_admin_can_sign_up_in_local_mode(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_emails", ["approved@example.org"])
    response = client.post(
        "/api/dev/signup",
        json={"name": "Approved Admin", "email": "approved@example.org", "account_type": "admin"},
    )
    assert response.status_code == 201
    assert response.json()["role"] == "admin"


def test_signup_is_disabled_outside_local_dev_mode(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "easyauth")
    response = client.post(
        "/api/dev/signup",
        json={"name": "New User", "email": "new-user@example.org", "account_type": "employee"},
    )
    assert response.status_code == 404


def test_admin_email_gets_admin_role(client):
    assert client.get("/api/me", headers=ADMIN).json()["role"] == "admin"
    assert client.get("/api/me", headers=TRAINING).json()["role"] == "manager"


# ---------- raising and seeing issues ----------

def test_member_raises_issue_for_own_department(client):
    res = raise_issue(client)
    assert res.status_code == 201
    body = res.json()
    assert body["department"] == "C2TC"
    assert body["status"] == "new"
    assert body["ref"].startswith("ISD-") and len(body["ref"]) == 16
    assert body["assigned_manager"] == "C2TC Manager"


def test_member_cannot_raise_for_another_department(client):
    depts = {d["name"]: d["id"] for d in client.get("/api/departments", headers=ADMIN).json()}
    res = raise_issue(client, department_id=depts["C2C"])
    assert res.json()["department"] == "C2TC"


def test_employee_cannot_create_new_tickets_in_retired_programmes(client):
    obsolete = client.post("/api/departments", json={"name": "Legacy Training"}, headers=ADMIN)
    assert obsolete.status_code == 201
    admin_users = {user["email"]: user for user in client.get("/api/users", headers=ADMIN).json()}
    moved = client.patch(
        f"/api/users/{admin_users['employee-c2tc@example.org']['id']}",
        json={"department_id": obsolete.json()["id"]},
        headers=ADMIN,
    )
    assert moved.status_code == 200
    response = raise_issue(client)
    assert response.status_code == 400
    assert "retired programme" in response.json()["detail"]


def test_departments_only_see_their_own_issues(client):
    created = raise_issue(client).json()
    assert len(client.get("/api/issues?status=all", headers=TRAINING).json()) == 1
    assert client.get("/api/issues?status=all", headers=PLACEMENT).json() == []
    assert client.get(f"/api/issues/{created['id']}", headers=PLACEMENT).status_code == 404
    assert len(client.get("/api/issues?status=all", headers=ADMIN).json()) == 1
    assert len(client.get("/api/issues?status=all", headers=TRAINING_EMPLOYEE).json()) == 1
    assert client.post(
        "/api/dev/signup",
        json={"name": "New Employee", "email": "new-employee@example.org", "account_type": "employee"},
    ).status_code == 201
    assert client.get("/api/issues?status=all", headers=as_user("new-employee@example.org")).json() == []


def test_director_tracks_tickets_across_programmes_but_cannot_triage(client):
    first_ticket = raise_issue(client).json()
    second_ticket = raise_issue(
        client,
        headers=PLACEMENT_EMPLOYEE,
        title="C2FC network access issue",
    ).json()
    director = as_user("director@example.org")
    all_tickets = client.get("/api/issues?status=all", headers=director).json()
    assert {item["id"] for item in all_tickets} == {first_ticket["id"], second_ticket["id"]}
    filtered = client.get(
        f"/api/issues?status=all&department_id={second_ticket['department_id']}",
        headers=director,
    ).json()
    assert [item["department"] for item in filtered] == ["C2FC"]
    assert client.patch(
        f"/api/issues/{first_ticket['id']}", json={"status": "resolved"}, headers=director
    ).status_code == 403
    assert raise_issue(client, headers=director).status_code == 403


def test_manager_and_director_can_review_resolved_ticket_history(client):
    assigned_ticket = raise_issue(client).json()
    other_programme_ticket = raise_issue(
        client,
        headers=PLACEMENT_EMPLOYEE,
        title="Resolved cross-programme ticket",
    ).json()
    assert client.patch(
        f"/api/issues/{assigned_ticket['id']}",
        json={"status": "resolved"},
        headers=TRAINING,
    ).status_code == 200

    manager_history = client.get("/api/issues?status=all", headers=TRAINING).json()
    director_history = client.get(
        "/api/issues?status=all", headers=as_user("director@example.org")
    ).json()
    assert [ticket["id"] for ticket in manager_history] == [assigned_ticket["id"]]
    assert manager_history[0]["status"] == "resolved"
    assert {ticket["id"] for ticket in director_history} == {
        assigned_ticket["id"],
        other_programme_ticket["id"],
    }
    director_resolved = next(
        ticket for ticket in director_history if ticket["id"] == assigned_ticket["id"]
    )
    assert director_resolved["status"] == "resolved"


def test_ticket_queue_paginates_all_programme_tickets(client):
    for number in range(3):
        raise_issue(client, title=f"Pagination check ticket {number}")
    first = client.get("/api/issues?status=all&page=1&page_size=2", headers=ADMIN)
    second = client.get("/api/issues?status=all&page=2&page_size=2", headers=ADMIN)
    assert first.status_code == second.status_code == 200
    assert first.json()["total"] == 3
    assert first.json()["page"] == 1 and second.json()["page"] == 2
    assert len(first.json()["items"]) == 2 and len(second.json()["items"]) == 1
    assert first.json()["items"][0]["id"] != second.json()["items"][0]["id"]


def test_sheets_failure_does_not_block_ticket_and_retry_upserts_without_duplicates(
    client, sent, monkeypatch
):
    class FakeSheets:
        fail = True
        rows = {}
        logs = {}

        def __init__(self):
            pass

        def ensure_reporting_structure(self):
            if self.fail:
                raise ConnectionError("Google Sheets is unavailable")

        def upsert_ticket(self, sheet, ticket):
            target = self.rows.setdefault(sheet, {})
            action = "UPDATE" if ticket["ref"] in target else "INSERT"
            target[ticket["ref"]] = list(ticket["sheet_values"])
            return action

        def upsert_comment(self, comment):
            target = self.rows.setdefault("Ticket Comments", {})
            action = "UPDATE" if comment["id"] in target else "INSERT"
            target[comment["id"]] = list(comment["sheet_values"])
            return action

        def upsert_history(self, event):
            target = self.rows.setdefault("Ticket History", {})
            action = "UPDATE" if event["id"] in target else "INSERT"
            target[event["id"]] = list(event["sheet_values"])
            return action

        def upsert_sync_log(self, attempt, resolved_at):
            action = "UPDATE" if attempt.sync_id in self.logs else "INSERT"
            self.logs[attempt.sync_id] = (attempt.status, attempt.operation, resolved_at)
            return action

    fake = FakeSheets()
    fake.rows = {}
    fake.logs = {}
    monkeypatch.setattr(settings, "google_sheets_spreadsheet_id", "test-spreadsheet")
    monkeypatch.setattr(settings, "google_sheets_service_account_json", '{"type":"service_account"}')
    monkeypatch.setattr(sheets_sync, "GoogleSheetsClient", lambda: fake)

    response = raise_issue(client)
    assert response.status_code == 201
    ticket = response.json()
    assert "ISD-" in ticket["ticket_code"]
    assert len(sent) == 2
    assert "manager-c2tc@example.org" in sent[0][0]
    comment = client.post(
        f"/api/issues/{ticket['id']}/comments",
        json={"body": "This is the first ticket update."},
        headers=TRAINING_EMPLOYEE,
    ).json()
    assert comment["body"] == "This is the first ticket update."

    with SessionLocal() as db:
        jobs = list(db.scalars(select(SheetSyncJob).where(SheetSyncJob.issue_id == ticket["id"])))
        assert {job.target_sheet for job in jobs} == {"Master Tickets", "C2TC", "Ticket Comments", "Ticket History"}
        assert all(job.status == "pending" for job in jobs)

    assert sheets_sync.process_pending_once() == 4
    with SessionLocal() as db:
        attempts = list(db.scalars(select(SheetSyncAttempt).order_by(SheetSyncAttempt.id)))
        assert len(attempts) == 4
        assert all(attempt.status == "FAILED" for attempt in attempts)
        assert all("unavailable" in attempt.error_message for attempt in attempts)
        for job in db.scalars(select(SheetSyncJob).where(SheetSyncJob.issue_id == ticket["id"])):
            job.next_attempt_at = utcnow()
        db.commit()

    fake.fail = False
    assert sheets_sync.process_pending_once() == 4
    assert set(fake.rows) == {"Master Tickets", "C2TC", "Ticket Comments", "Ticket History"}
    assert all(len(rows) == 1 for rows in fake.rows.values())
    assert all(
        next(iter(fake.rows[sheet])) == ticket["ticket_code"]
        for sheet in ("Master Tickets", "C2TC")
    )
    assert next(iter(fake.rows["Ticket Comments"])).startswith(ticket["ticket_code"] + "-")
    comment_row = next(iter(fake.rows["Ticket Comments"].values()))
    assert comment_row[1] == ticket["ticket_code"] and comment_row[5] == comment["body"]

    with SessionLocal() as db:
        jobs = list(db.scalars(select(SheetSyncJob).where(SheetSyncJob.issue_id == ticket["id"])))
        attempts = list(db.scalars(select(SheetSyncAttempt).order_by(SheetSyncAttempt.id)))
        assert all(job.status == "synced" for job in jobs)
        assert len(attempts) == 8
        assert [attempt.status for attempt in attempts] == ["FAILED"] * 4 + ["SUCCESS"] * 4
        assert all(attempt.sheet_logged_at for attempt in attempts)

    updated = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "resolved"},
        headers=TRAINING,
    )
    assert updated.status_code == 200
    assert updated.json()["resolved_at"]
    assert updated.json()["first_response_at"]
    with SessionLocal() as db:
        for job in db.scalars(select(SheetSyncJob).where(SheetSyncJob.issue_id == ticket["id"])):
            job.next_attempt_at = utcnow()
        db.commit()
    assert sheets_sync.process_pending_once() == 4
    assert all(
        len(rows) == (2 if sheet == "Ticket History" else 1)
        for sheet, rows in fake.rows.items()
    )
    assert all(
        row[6] == "Resolved"
        for sheet in ("Master Tickets", "C2TC")
        for row in fake.rows[sheet].values()
    )


def test_sheets_sync_status_is_admin_only(client):
    assert client.get("/api/integrations/sheets/status", headers=TRAINING).status_code == 403
    response = client.get("/api/integrations/sheets/status", headers=ADMIN)
    assert response.status_code == 200
    assert response.json()["enabled"] is False


def test_existing_tickets_are_backfilled_once(client):
    ticket = raise_issue(client).json()
    with SessionLocal() as db:
        db.query(SheetSyncJob).filter(SheetSyncJob.issue_id == ticket["id"]).delete()
        db.commit()

    with SessionLocal() as db:
        assert sheets_sync.enqueue_existing_tickets(db) == 4
    with SessionLocal() as db:
        jobs = list(db.scalars(select(SheetSyncJob).where(SheetSyncJob.issue_id == ticket["id"])))
        assert {job.target_sheet for job in jobs} == {"Master Tickets", "C2TC", "Ticket Comments", "Ticket History"}
    with SessionLocal() as db:
        assert sheets_sync.enqueue_existing_tickets(db) == 0


def test_retry_exhaustion_requires_admin_requeue(client, monkeypatch):
    class UnavailableSheets:
        def ensure_reporting_structure(self):
            raise ConnectionError("Google Sheets is unavailable")

    monkeypatch.setattr(settings, "google_sheets_spreadsheet_id", "test-spreadsheet")
    monkeypatch.setattr(settings, "google_sheets_service_account_json", '{"type":"service_account"}')
    monkeypatch.setattr(settings, "google_sheets_max_attempts", 1)
    monkeypatch.setattr(sheets_sync, "GoogleSheetsClient", UnavailableSheets)
    ticket = raise_issue(client).json()

    sheets_sync.process_pending_once()
    with SessionLocal() as db:
        jobs = list(db.scalars(select(SheetSyncJob).where(SheetSyncJob.issue_id == ticket["id"])))
        assert all(job.status == "needs_attention" for job in jobs)
    assert client.post("/api/integrations/sheets/retry", headers=TRAINING).status_code == 403
    response = client.post("/api/integrations/sheets/retry", headers=ADMIN)
    assert response.status_code == 200 and response.json()["requeued"] == 4
    with SessionLocal() as db:
        jobs = list(db.scalars(select(SheetSyncJob).where(SheetSyncJob.issue_id == ticket["id"])))
        assert all(job.status == "pending" and job.attempt_count == 0 for job in jobs)


def test_sla_targets_and_compliance_metrics(client):
    created = raise_issue(
        client,
        title="Ransomware security breach",
        description="A data breach suggests an account has been compromised.",
        priority="critical",
    ).json()
    assert created["response_target_hours"] == 1
    assert created["resolution_target_hours"] == 4
    assert created["sla_status"] == "Within SLA"
    ticket = client.patch(
        f"/api/issues/{created['id']}",
        json={"status": "resolved"},
        headers=TRAINING,
    ).json()
    assert ticket["sla_compliant"] is True
    summary = client.get("/api/summary", headers=ADMIN).json()
    assert summary["sla_compliance"] == 1
    assert summary["average_response_hours"] is not None
    assert summary["average_resolution_hours"] is not None


def test_category_route_overrides_department_default(client):
    users = {u["email"]: u for u in client.get("/api/users", headers=ADMIN).json()}
    assert client.post(
        "/api/dev/signup",
        json={"name": "Hardware Manager", "email": "hardware@example.org", "account_type": "employee"},
    ).status_code == 201
    hardware = as_user("hardware@example.org")
    assert client.get("/api/me", headers=hardware).status_code == 200
    added = client.patch(
        f"/api/users/{client.get('/api/me', headers=hardware).json()['id']}",
        json={"name": "Hardware Manager", "role": "manager",
              "department_id": users["manager-c2tc@example.org"]["department_id"]},
        headers=ADMIN,
    )
    assert added.status_code == 200
    department_id = users["manager-c2tc@example.org"]["department_id"]
    assert client.put(
        "/api/routing",
        json={"department_id": department_id, "category": "Hardware", "manager_id": added.json()["id"]},
        headers=ADMIN,
    ).status_code == 200
    ticket = raise_issue(client, category="Hardware").json()
    assert ticket["assigned_manager"] == "Hardware Manager"


def test_ticket_codes_are_unique(client):
    first = raise_issue(client).json()["ticket_code"]
    second = raise_issue(client, title="Another request for the projector").json()["ticket_code"]
    assert first != second


def test_migration_assigns_unrouted_legacy_ticket_to_default_manager(client):
    created = raise_issue(client).json()
    with SessionLocal() as db:
        issue = db.get(Issue, created["id"])
        issue.assigned_manager_id = None
        db.commit()
    migrate_schema()
    migrated = client.get(f"/api/issues/{created['id']}", headers=ADMIN).json()
    assert migrated["assigned_manager"] == "C2TC Manager"


def test_validation_errors(client):
    assert raise_issue(client, title="x").status_code == 422
    assert raise_issue(client, description="short").status_code == 422
    assert raise_issue(client, priority="urgent").status_code == 422


def test_user_without_department_must_choose_one(client):
    assert client.post(
        "/api/dev/signup",
        json={"name": "Newcomer", "email": "newcomer@example.org", "account_type": "employee"},
    ).status_code == 201
    newcomer = as_user("newcomer@example.org")
    assert raise_issue(client, headers=newcomer).status_code == 400
    depts = client.get("/api/departments", headers=newcomer).json()
    assert client.patch("/api/me", json={"department_id": depts[0]["id"]}, headers=newcomer).status_code == 403

    users = {u["email"]: u for u in client.get("/api/users", headers=ADMIN).json()}
    assigned = client.patch(
        f"/api/users/{users['newcomer@example.org']['id']}",
        json={"department_id": depts[0]["id"]},
        headers=ADMIN,
    )
    assert assigned.status_code == 200
    assert raise_issue(client, headers=newcomer).status_code == 201
    assert client.patch("/api/me", json={"department_id": depts[1]["id"]}, headers=newcomer).status_code == 403


def test_chris_is_seeded_as_admin(client):
    users = {u["email"]: u for u in client.get("/api/users", headers=ADMIN).json()}
    assert users["chris.tnsif@gmail.com"]["name"] == "Chris"
    assert users["chris.tnsif@gmail.com"]["role"] == "admin"


# ---------- admin triage ----------

def test_only_assigned_manager_or_admin_can_triage(client):
    created = raise_issue(client).json()
    res = client.patch(f"/api/issues/{created['id']}", json={"status": "resolved"}, headers=TRAINING)
    assert res.status_code == 200
    other_manager = client.patch(
        f"/api/issues/{created['id']}", json={"status": "waiting"}, headers=PLACEMENT
    )
    assert other_manager.status_code == 403
    assert raise_issue(client, headers=TRAINING).status_code == 403


def test_triage_updates_issue_and_keeps_history(client):
    created = raise_issue(client).json()
    res = client.patch(
        f"/api/issues/{created['id']}",
        json={"status": "in_progress", "assignee": "Ravi", "admin_note": "Engineer visiting at 3 pm.", "priority": "critical", "priority_override_reason": "Manager confirmed the wider impact."},
        headers=ADMIN,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "in_progress" and body["priority"] == "critical"
    assert body["assignee"] == "Ravi"
    assert len(body["history"]) == 2 and "Ravi" in body["history"][1]["summary"]

    seen_by_employee = client.get(f"/api/issues/{created['id']}", headers=TRAINING_EMPLOYEE).json()
    assert seen_by_employee["status"] == "in_progress"
    assert seen_by_employee["admin_note"] == "Engineer visiting at 3 pm."


def test_ticket_comments_are_shared_with_scoped_roles_and_sync_to_sheets(client):
    created = raise_issue(client).json()
    path = f"/api/issues/{created['id']}/comments"

    employee_comment = client.post(path, json={"body": "  Please check the lab connection.  "}, headers=TRAINING_EMPLOYEE)
    manager_comment = client.post(path, json={"body": "We are investigating."}, headers=TRAINING)
    director_comment = client.post(path, json={"body": "Please keep this on the weekly review."}, headers=as_user("director@example.org"))

    assert [response.status_code for response in (employee_comment, manager_comment, director_comment)] == [201, 201, 201]
    assert employee_comment.json()["body"] == "Please check the lab connection."
    assert employee_comment.json()["role"] == "employee"

    for headers in (TRAINING_EMPLOYEE, TRAINING, as_user("director@example.org")):
        detail = client.get(f"/api/issues/{created['id']}", headers=headers).json()
        assert [comment["body"] for comment in detail["comments"]] == [
            "Please check the lab connection.",
            "We are investigating.",
            "Please keep this on the weekly review.",
        ]

    other_ticket = raise_issue(client, headers=PLACEMENT_EMPLOYEE).json()
    assert client.post(
        f"/api/issues/{other_ticket['id']}/comments",
        json={"body": "Not allowed"},
        headers=TRAINING_EMPLOYEE,
    ).status_code == 404
    assert client.post(
        f"/api/issues/{created['id']}/comments",
        json={"body": "Not allowed"},
        headers=PLACEMENT,
    ).status_code == 404
    assert client.patch(
        f"/api/issues/{created['id']}",
        json={"status": "resolved"},
        headers=as_user("director@example.org"),
    ).status_code == 403

    with SessionLocal() as db:
        issue = db.scalar(select(Issue).where(Issue.id == created["id"]))
        sheet_values = sheets_sync._ticket_sheet_values(issue)
        assert sheet_values[-6] == 3
        comment_rows = [sheets_sync._comment_sheet_values(comment, issue) for comment in issue.comments]
        assert any(
            row["sheet_values"][5] == "Please keep this on the weekly review."
            for row in comment_rows
        )


def test_ticket_comment_rejects_empty_or_overlong_content(client):
    created = raise_issue(client).json()
    path = f"/api/issues/{created['id']}/comments"
    assert client.post(path, json={"body": "  "}, headers=TRAINING_EMPLOYEE).status_code == 422
    assert client.post(path, json={"body": "x" * 2001}, headers=TRAINING_EMPLOYEE).status_code == 422


def test_unchanged_triage_adds_no_history(client):
    created = raise_issue(client).json()
    client.patch(f"/api/issues/{created['id']}", json={"status": "waiting"}, headers=ADMIN)
    again = client.patch(f"/api/issues/{created['id']}", json={"status": "waiting"}, headers=ADMIN).json()
    assert len(again["history"]) == 2


def test_filters_and_search(client):
    first = raise_issue(client).json()
    raise_issue(client, headers=PLACEMENT_EMPLOYEE, title="Email login keeps failing", category="Account or login")
    client.patch(f"/api/issues/{first['id']}", json={"status": "resolved"}, headers=ADMIN)

    assert len(client.get("/api/issues", headers=ADMIN).json()) == 1  # default: open only
    assert len(client.get("/api/issues?status=resolved", headers=ADMIN).json()) == 1
    assert len(client.get("/api/issues?status=all&q=email", headers=ADMIN).json()) == 1
    depts = {d["name"]: d["id"] for d in client.get("/api/departments", headers=ADMIN).json()}
    only_training = client.get(f"/api/issues?status=all&department_id={depts['C2TC']}", headers=ADMIN).json()
    assert [i["department"] for i in only_training] == ["C2TC"]


def test_new_ticket_badge_count_covers_all_pages(client):
    raise_issue(client, title="Issue one")
    raise_issue(client, title="Issue two")
    result = client.get(
        "/api/issues?status=open&page=1&page_size=1",
        headers=ADMIN,
    ).json()
    assert len(result["items"]) == 1
    assert result["new_count"] == 2


def test_summary_counts_for_admin_only(client):
    raise_issue(client)
    raise_issue(
        client,
        headers=PLACEMENT_EMPLOYEE,
        title="Ransomware security breach",
        description="A data breach has compromised multiple company accounts.",
        priority="critical",
    )
    assert client.get("/api/summary", headers=TRAINING).status_code == 403
    s = client.get("/api/summary", headers=ADMIN).json()
    assert s["total"] == 2 and s["by_status"]["new"] == 2 and s["critical_open"] == 1
    assert {row["department"] for row in s["open_by_department"]} == {"C2TC", "C2FC"}


# ---------- people and departments ----------

def test_admin_manages_people_and_departments(client):
    assert client.get("/api/users", headers=TRAINING).status_code == 403
    added = client.post("/api/departments", json={"name": "Library"}, headers=ADMIN)
    assert added.status_code == 201
    assert client.post("/api/departments", json={"name": "library"}, headers=ADMIN).status_code == 409

    users = {u["email"]: u for u in client.get("/api/users", headers=ADMIN).json()}
    res = client.patch(
        f"/api/users/{users['employee-c2tc@example.org']['id']}",
        json={"department_id": added.json()["id"]},
        headers=ADMIN,
    )
    assert res.json()["department"] == "Library"
    # An admin cannot lock themselves out.
    me = users["admin@example.org"]["id"]
    assert client.patch(f"/api/users/{me}", json={"role": "employee"}, headers=ADMIN).status_code == 400


# ---------- email alerts ----------

def test_admin_is_emailed_when_issue_is_raised(client, sent):
    raise_issue(client)
    assert len(sent) == 2
    recipients, subject, body = sent[0]
    assert recipients == [
        "admin@example.org", "chris.tnsif@gmail.com", "director@example.org",
        "manager-c2tc@example.org",
    ]
    assert "C2TC" in subject and "projector" in body


def test_chris_receives_new_issue_alert_without_admin_role(client, sent):
    with SessionLocal() as db:
        chris = db.scalar(select(User).where(User.email == "chris.tnsif@gmail.com"))
        chris.role = "employee"
        db.commit()

    raise_issue(client)
    assert len(sent) == 2
    assert "chris.tnsif@gmail.com" in sent[0][0]


def test_raiser_is_emailed_when_status_changes(client, sent):
    created = raise_issue(client).json()
    sent.clear()
    client.patch(f"/api/issues/{created['id']}", json={"status": "resolved"}, headers=ADMIN)
    assert len(sent) == 1 and "employee-c2tc@example.org" in sent[0][0]
    sent.clear()
    changed = client.patch(
        f"/api/issues/{created['id']}",
        json={"priority": "low", "priority_override_reason": "Work is no longer blocked."},
        headers=ADMIN,
    )
    assert changed.status_code == 200
    assert len(sent) == 1 and "employee-c2tc@example.org" in sent[0][0]


def test_send_email_skips_delivery_without_smtp_credentials(monkeypatch):
    monkeypatch.setattr(settings, "smtp_user", "")
    monkeypatch.setattr(settings, "smtp_password", "")
    attempted = []
    messages = []
    monkeypatch.setattr(notifier.smtplib, "SMTP", lambda *args, **kwargs: attempted.append((args, kwargs)))
    monkeypatch.setattr(notifier.log, "info", lambda message, *args: messages.append(message % args))

    notifier.send_email(["chris.tnsif@gmail.com"], "Test alert", "Test body")

    assert attempted == []
    assert messages == ["Email not configured. Would send to chris.tnsif@gmail.com: Test alert"]


def test_send_email_uses_authenticated_tls_smtp_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.test")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_user", "sender@example.test")
    monkeypatch.setattr(settings, "smtp_password", "test-password")
    monkeypatch.setattr(settings, "mail_sender", "sender@example.test")
    clients = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            self.connection = (host, port, timeout)
            self.started_tls = False
            self.login_credentials = None
            self.message = None
            clients.append(self)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self):
            self.started_tls = True

        def login(self, username, password):
            self.login_credentials = (username, password)

        def send_message(self, message):
            self.message = message

    monkeypatch.setattr(notifier.smtplib, "SMTP", FakeSMTP)
    notifier.send_email(["chris.tnsif@gmail.com"], "Test alert", "Test body")

    client = clients[0]
    assert client.connection == ("smtp.example.test", 587, 15)
    assert client.started_tls
    assert client.login_credentials == ("sender@example.test", "test-password")
    assert client.message["To"] == "chris.tnsif@gmail.com"
    assert client.message["Subject"] == "Test alert"
    assert client.message.get_content().strip() == "Test body"


# ---------- Google sign-in through App Service Authentication ----------

def google_principal(email, name="C2TC Manager"):
    claims = [
        {"typ": "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress", "val": email},
        {"typ": "name", "val": name},
    ]
    blob = base64.b64encode(json.dumps({"auth_typ": "google", "claims": claims}).encode()).decode()
    return {"X-MS-CLIENT-PRINCIPAL": blob}


def test_google_sign_in_reads_email_from_principal(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "easyauth")
    me = client.get("/api/me", headers=google_principal("Manager-C2TC@Example.org")).json()
    assert me["email"] == "manager-c2tc@example.org" and me["department"] == "C2TC"


def test_google_sign_in_falls_back_to_principal_name_header(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "easyauth")
    res = client.get("/api/me", headers={"X-MS-CLIENT-PRINCIPAL-NAME": "manager-c2fc@example.org"})
    assert res.json()["department"] == "C2FC"


def test_google_mode_ignores_dev_header_and_other_domains(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "easyauth")
    assert client.get("/api/me", headers=TRAINING).status_code == 401  # X-Dev-User is not accepted
    assert client.get("/api/me", headers=google_principal("person@gmail.com")).status_code == 403
    assert client.get("/api/dev/users").status_code == 404


# ---------- email through a Google Workspace mailbox ----------

class FakeSMTP:
    instances: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.actions = host, port, []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        self.actions.append("starttls")

    def login(self, user, password):
        self.actions.append(("login", user, password))

    def send_message(self, message):
        self.actions.append(("send", message["To"], message["Subject"], message["From"]))


def configure_mailbox(monkeypatch, smtp_class=FakeSMTP):
    FakeSMTP.instances = []
    monkeypatch.setattr(notifier.smtplib, "SMTP", smtp_class)
    monkeypatch.setattr(settings, "smtp_user", "issues@example.org")
    monkeypatch.setattr(settings, "smtp_password", "app-password")
    monkeypatch.setattr(settings, "mail_sender", "issues@example.org")


def test_email_goes_through_google_smtp_when_configured(monkeypatch):
    configure_mailbox(monkeypatch)
    notifier.send_email(["b@example.org", "a@example.org"], "Subject", "Body")
    smtp = FakeSMTP.instances[0]
    assert (smtp.host, smtp.port) == ("smtp.gmail.com", 587)
    assert smtp.actions[0] == "starttls"
    assert smtp.actions[1] == ("login", "issues@example.org", "app-password")
    assert smtp.actions[2][1] == "a@example.org, b@example.org"
    assert "issues@example.org" in smtp.actions[2][3]


def test_email_is_only_logged_without_credentials(monkeypatch):
    configure_mailbox(monkeypatch)
    monkeypatch.setattr(settings, "smtp_password", "")
    notifier.send_email(["a@example.org"], "Subject", "Body")
    assert FakeSMTP.instances == []


def test_email_failure_does_not_raise(monkeypatch):
    class Broken(FakeSMTP):
        def login(self, user, password):
            raise OSError("connection refused")

    configure_mailbox(monkeypatch, Broken)
    notifier.send_email(["a@example.org"], "Subject", "Body")  # must not raise
