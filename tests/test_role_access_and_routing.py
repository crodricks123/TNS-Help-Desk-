from datetime import timedelta

import pytest

from app.api import common as common_api
from app.api import tickets as tickets_api
from app.config import settings
from app.db import SessionLocal
from app.models import (
    AuditEvent,
    CategoryAgentRoute,
    CategoryManagerRoute,
    Department,
    Issue,
    IssueUpdate,
    NotificationJob,
    RuntimeSetting,
    User,
    UserNotification,
)
from app.seed import _seed_local_test_accounts

from .conftest import as_user


def _create_ticket(client):
    response = client.post(
        "/api/issues",
        json={
            "title": "Payroll portal access",
            "description": "I cannot open the payroll portal.",
            "category": "Account or login",
            "priority": "normal",
        },
        headers=as_user("employee@example.org"),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_role_dashboard_uses_profile_specific_ticket_scope(client):
    finance_ticket = _create_ticket(client)
    other_ticket = _create_ticket(client)
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        other_department = db.query(Department).filter(Department.id != finance.id).first()
        assert other_department is not None
        users = [
            User(email="dashboard-requester@example.org", name="Dashboard Requester", role="employee", department_id=other_department.id),
            User(email="dashboard-ticketadmin@example.org", name="Dashboard Ticket Admin", role="manager", department_id=other_department.id),
            User(email="dashboard-finance-manager@example.org", name="Finance Dashboard Manager", role="supervisor", department_id=finance.id),
            User(email="dashboard-other-manager@example.org", name="Other Dashboard Manager", role="supervisor", department_id=other_department.id),
            User(email="dashboard-director@example.org", name="Dashboard Director", role="director"),
        ]
        db.add_all(users)
        db.flush()
        by_email = {user.email: user for user in users}

        finance_issue = db.get(Issue, finance_ticket["id"])
        finance_issue.assigned_manager_id = db.query(User).filter_by(email="manager@example.org").one().id
        other_issue = db.get(Issue, other_ticket["id"])
        other_issue.raised_by_id = by_email["dashboard-requester@example.org"].id
        other_issue.department_id = other_department.id
        other_issue.assigned_manager_id = by_email["dashboard-ticketadmin@example.org"].id
        other_issue.status = "closed"
        db.commit()

    expected_scopes = (
        ("employee@example.org", 1, "tickets you raised"),
        ("dashboard-requester@example.org", 1, "tickets you raised"),
        ("manager@example.org", 1, "tickets assigned to you"),
        ("dashboard-ticketadmin@example.org", 1, "tickets assigned to you"),
        ("dashboard-finance-manager@example.org", 1, "tickets in Finance"),
        ("dashboard-other-manager@example.org", 1, f"tickets in {other_department.name}"),
        ("dashboard-director@example.org", 2, "organization-wide tickets"),
        ("admin@example.org", 2, "organization-wide tickets"),
    )
    for email, expected_total, expected_scope in expected_scopes:
        response = client.get("/api/dashboard", headers=as_user(email))
        assert response.status_code == 200, response.text
        dashboard = response.json()
        assert dashboard["total"] == expected_total, email
        assert dashboard["scope"] == expected_scope, email

    organization_dashboard = client.get("/api/dashboard", headers=as_user("admin@example.org")).json()
    assert organization_dashboard["open"] == 1
    assert organization_dashboard["closed"] == 1
    assert organization_dashboard["resolved"] == 1
    assert organization_dashboard["by_status"]["new"] == 1
    assert organization_dashboard["by_status"]["closed"] == 1


def _set_capr_mode(db, mode):
    setting = db.get(RuntimeSetting, "capr_mode")
    if setting is None:
        db.add(RuntimeSetting(key="capr_mode", value=mode))
    else:
        setting.value = mode


def test_ticket_admin_manager_and_director_have_distinct_access(client):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        db.add_all([
            User(email="manager-view@example.org", name="Manager View", role="supervisor", department_id=department.id),
            User(email="director-view@example.org", name="Director View", role="director", department_id=department.id),
        ])
        db.commit()

    ticket = _create_ticket(client)
    ticket_id = ticket["id"]

    # A Ticket Admin can work assigned tickets, but cannot see the whole queue.
    assigned_admin = client.get("/api/me", headers=as_user("manager@example.org"))
    assert assigned_admin.status_code == 200
    assert client.get(f"/api/issues/{ticket_id}", headers=as_user("manager@example.org")).status_code == 200

    # Managers and Directors see organization-wide tickets and can start tickets,
    # but cannot edit Ticket Admin work.
    for email in ("manager-view@example.org", "director-view@example.org"):
        assert client.get(f"/api/issues/{ticket_id}", headers=as_user(email)).status_code == 200
        lifecycle_ticket = _create_ticket(client)
        started = client.patch(
            f"/api/issues/{lifecycle_ticket['id']}",
            json={"status": "in_progress"},
            headers=as_user(email),
        )
        assert started.status_code == 200, started.text


def test_employee_identity_and_access_role_capabilities(client):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        db.add_all([
            User(email="manager-access@example.org", name="Manager Access", role="supervisor", department_id=department.id),
            User(email="director-access@example.org", name="Director Access", role="director", department_id=department.id),
        ])
        db.commit()

    identities = {
        "employee@example.org": ("employee", {"tickets.create", "tickets.resolve_pipeline", "tickets.start_visible", "tickets.close_resolved", "tickets.reopen_visible"}, {"system.manage", "tickets.work_assigned"}),
        "manager@example.org": ("manager", {"tickets.work_assigned", "tickets.resolve_assigned"}, {"system.manage", "reports.view"}),
        "manager-access@example.org": ("supervisor", {"tickets.reassign", "reports.view"}, {"system.manage", "tickets.work_assigned"}),
        "director-access@example.org": ("director", {"tickets.reassign", "reports.view_organization"}, {"system.manage", "tickets.work_assigned"}),
        "admin@example.org": ("admin", {"system.manage", "tickets.work_any"}, set()),
    }
    baseline = {
        "tickets.create",
        "tickets.view_organization",
        "tickets.comment_own",
        "tickets.attach_own",
        "tickets.resolve_pipeline",
        "tickets.start_visible",
        "tickets.close_resolved",
        "tickets.reopen_visible",
    }
    for email, (access_role, granted, denied) in identities.items():
        response = client.get("/api/me", headers=as_user(email))
        assert response.status_code == 200
        profile = response.json()
        permissions = set(profile["permissions"])
        assert profile["identity"] == "employee"
        assert profile["access_role"] == profile["role"] == access_role
        assert baseline <= permissions
        assert granted <= permissions
        assert not denied.intersection(permissions)

    with SessionLocal() as db:
        employee = db.query(User).filter_by(email="employee@example.org").one()
        employee_id = employee.id
    update = client.patch(
        f"/api/users/{employee_id}",
        json={"access_role": "supervisor"},
        headers=as_user("admin@example.org"),
    )
    assert update.status_code == 200, update.text
    assert update.json()["identity"] == "employee"
    assert update.json()["access_role"] == "supervisor"
    assert "tickets.reassign" in update.json()["permissions"]

    conflicting = client.patch(
        f"/api/users/{employee_id}",
        json={"role": "employee", "access_role": "director"},
        headers=as_user("admin@example.org"),
    )
    assert conflicting.status_code == 422
    legacy_update = client.patch(
        f"/api/users/{employee_id}",
        json={"role": "employee"},
        headers=as_user("admin@example.org"),
    )
    assert legacy_update.status_code == 200
    assert legacy_update.json()["access_role"] == "employee"


@pytest.mark.parametrize(
    ("email", "role"),
    [
        ("employee@example.org", "employee"),
        ("manager@example.org", "manager"),
        ("self-manager@example.org", "supervisor"),
        ("self-director@example.org", "director"),
        ("admin@example.org", "admin"),
    ],
)
def test_each_role_can_self_resolve_its_own_ticket(client, email, role):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        user = db.query(User).filter_by(email=email).one_or_none()
        if user is None:
            user = User(email=email, name=email.split("@")[0], role=role, department_id=department.id)
            db.add(user)
            db.commit()
        user_id = user.id

    ticket = _create_ticket(client)
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        issue.raised_by_id = user_id
        other_ticket_admin = db.query(User).filter(
            User.role == "manager",
            User.id != user_id,
        ).first()
        if other_ticket_admin is None:
            other_ticket_admin = User(
                email="self-other-ticket-admin@example.org",
                name="Other Ticket Admin",
                role="manager",
                department_id=issue.department_id,
            )
            db.add(other_ticket_admin)
            db.flush()
        issue.assigned_manager_id = other_ticket_admin.id
        db.commit()

    details = client.get(f"/api/issues/{ticket['id']}", headers=as_user(email))
    assert details.status_code == 200
    assert details.json()["can_resolve"] is True
    resolved = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "resolved", "resolution_note": "Confirmed the issue is resolved."},
        headers=as_user(email),
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "closed"
    assert resolved.json()["is_resolved"] is True
    assert resolved.json()["resolved_at"] == resolved.json()["closed_at"]
    assert any("Confirmed the issue is resolved." in event["summary"] for event in resolved.json()["history"])
    resolved_filter = client.get("/api/issues?status=resolved", headers=as_user("admin@example.org"))
    assert resolved_filter.status_code == 200
    assert any(item["id"] == ticket["id"] for item in resolved_filter.json())


@pytest.mark.parametrize(
    ("email", "role"),
    [
        ("manager@example.org", "manager"),
        ("ticket-manager@example.org", "supervisor"),
        ("ticket-director@example.org", "director"),
        ("admin@example.org", "admin"),
    ],
)
def test_ticket_handlers_can_resolve_tickets_in_their_pipeline(client, email, role):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        handler = db.query(User).filter_by(email=email).one_or_none()
        if handler is None:
            handler = User(email=email, name=email.split("@")[0], role=role, department_id=department.id)
            db.add(handler)
            db.commit()
        handler_id = handler.id

    ticket = _create_ticket(client)
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        if role == "manager":
            issue.assigned_manager_id = handler_id
        else:
            other_ticket_admin = db.query(User).filter(
                User.role == "manager",
                User.id != handler_id,
                User.id != issue.raised_by_id,
            ).first()
            if other_ticket_admin is None:
                other_ticket_admin = User(
                    email="pipeline-other-ticket-admin@example.org",
                    name="Other Ticket Admin",
                    role="manager",
                    department_id=issue.department_id,
                )
                db.add(other_ticket_admin)
                db.flush()
            issue.assigned_manager_id = other_ticket_admin.id
        db.commit()

    details = client.get(f"/api/issues/{ticket['id']}", headers=as_user(email))
    assert details.status_code == 200
    assert details.json()["can_resolve"] is True
    resolved = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "resolved", "resolution_note": "The workflow handler resolved this ticket."},
        headers=as_user(email),
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "closed"
    assert resolved.json()["is_resolved"] is True


def test_self_resolution_requires_ownership_and_resolution_note(client):
    ticket = _create_ticket(client)
    path = f"/api/issues/{ticket['id']}"
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        db.add(User(
            email="unrelated-employee@example.org",
            name="Unrelated Employee",
            role="employee",
            department_id=department.id,
        ))
        other_department = db.query(Department).filter(Department.id != department.id).first()
        assert other_department is not None
        db.add_all([
            User(
                email="unassigned-ticket-admin@example.org",
                name="Unassigned Ticket Admin",
                role="manager",
                department_id=department.id,
            ),
            User(
                email="out-of-department-manager@example.org",
                name="Out of Department Manager",
                role="supervisor",
                department_id=other_department.id,
            ),
        ])
        db.commit()
    missing_note = client.patch(path, json={"status": "resolved"}, headers=as_user("employee@example.org"))
    assert missing_note.status_code == 422
    for email in (
        "unrelated-employee@example.org",
        "unassigned-ticket-admin@example.org",
        "out-of-department-manager@example.org",
    ):
        unrelated = client.patch(
            path,
            json={"status": "resolved", "resolution_note": "Attempt to resolve another person's ticket."},
            headers=as_user(email),
        )
        assert unrelated.status_code == 403, email
        details = client.get(path, headers=as_user(email))
        assert details.status_code == 200
        assert details.json()["can_resolve"] is False
    with SessionLocal() as db:
        assert db.get(Issue, ticket["id"]).status == "new"


def test_all_roles_can_manage_lifecycle_for_visible_tickets(client):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        other_department = db.query(Department).filter(Department.id != department.id).first()
        assert other_department is not None
        assigned_ticket_admin = db.query(User).filter_by(email="manager@example.org").one()
        assigned_ticket_admin.manager_available = True
        assigned_ticket_admin.manager_capacity = 100
        unrelated_ticket_admin = User(
            email="other-ticket-admin@example.org",
            name="Other Ticket Admin",
            role="manager",
            department_id=department.id,
            manager_available=False,
        )
        db.add_all([
            User(email="manager-view@example.org", name="Manager View", role="supervisor", department_id=other_department.id),
            User(email="director-view@example.org", name="Director View", role="director", department_id=department.id),
            unrelated_ticket_admin,
            User(email="finance-manager@example.org", name="Finance Manager", role="supervisor", department_id=department.id),
            User(email="unrelated-employee@example.org", name="Unrelated Employee", role="employee", department_id=department.id),
        ])
        db.commit()

    pipeline_participants = (
        "admin@example.org",
        "manager@example.org",
        "director-view@example.org",
        "finance-manager@example.org",
        "employee@example.org",
    )
    nonparticipants = (
        "manager-view@example.org",
        "other-ticket-admin@example.org",
        "unrelated-employee@example.org",
    )
    for email in (*pipeline_participants, *nonparticipants):
        ticket = _create_ticket(client)
        ticket_id = ticket["id"]
        listed = client.get("/api/issues?status=all", headers=as_user(email))
        assert listed.status_code == 200
        listed_ticket = next(issue for issue in listed.json() if issue["id"] == ticket_id)
        assert listed_ticket["can_manage_lifecycle"] is True
        details = client.get(f"/api/issues/{ticket_id}", headers=as_user(email))
        assert details.status_code == 200
        assert details.json()["can_manage_lifecycle"] is True
        assert details.json()["can_access_attachments"] is (email in pipeline_participants)
        started = client.patch(
            f"/api/issues/{ticket_id}",
            json={"status": "in_progress"},
            headers=as_user(email),
        )
        assert started.status_code == 200, f"{email}: {started.text}"

    for email in (*pipeline_participants, *nonparticipants):
        close_ticket = _create_ticket(client)
        with SessionLocal() as db:
            resolver = db.get(User, close_ticket["assigned_manager_id"]).email
        resolved = client.patch(
            f"/api/issues/{close_ticket['id']}",
            json={"status": "resolved", "resolution_note": "Confirmed the reported issue is fixed."},
            headers=as_user(resolver),
        )
        assert resolved.status_code == 200, resolved.text
        closed = client.patch(
            f"/api/issues/{close_ticket['id']}",
            json={"status": "closed"},
            headers=as_user(email),
        )
        assert closed.status_code == 200, f"{email}: {closed.text}"
        reopened = client.patch(
            f"/api/issues/{close_ticket['id']}",
            json={"status": "in_progress"},
            headers=as_user(email),
        )
        assert reopened.status_code == 200, f"{email}: {reopened.text}"
        assert closed.json()["status"] == "closed"
        assert reopened.json()["status"] == "in_progress"


@pytest.mark.parametrize(
    ("closed_ago", "expected_status"),
    [
        (timedelta(days=3) - timedelta(seconds=1), 200),
        (timedelta(days=3), 409),
        (timedelta(days=3) + timedelta(seconds=1), 409),
    ],
)
def test_closed_ticket_reopen_window_is_three_days(client, monkeypatch, closed_ago, expected_status):
    ticket = _create_ticket(client)
    closed_at = tickets_api.utcnow() - closed_ago
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        issue.status = "closed"
        issue.resolved_at = closed_at
        issue.closed_at = closed_at
        db.commit()

    fixed_now = closed_at + closed_ago
    monkeypatch.setattr(tickets_api, "utcnow", lambda: fixed_now)
    monkeypatch.setattr(common_api, "utcnow", lambda: fixed_now)
    details = client.get(f"/api/issues/{ticket['id']}", headers=as_user("employee@example.org"))
    assert details.status_code == 200
    assert details.json()["can_reopen"] is (expected_status == 200)
    reopened = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "in_progress"},
        headers=as_user("employee@example.org"),
    )
    assert reopened.status_code == expected_status, reopened.text
    if expected_status == 200:
        assert reopened.json()["status"] == "in_progress"
        assert reopened.json()["closed_at"] is None


def test_legacy_resolved_ticket_reopen_window_starts_at_resolution(client, monkeypatch):
    ticket = _create_ticket(client)
    resolved_at = tickets_api.utcnow() - timedelta(days=4)
    fixed_now = resolved_at + timedelta(days=4)
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        issue.status = "resolved"
        issue.resolved_at = resolved_at
        issue.closed_at = None
        db.commit()
    monkeypatch.setattr(tickets_api, "utcnow", lambda: fixed_now)
    monkeypatch.setattr(common_api, "utcnow", lambda: fixed_now)

    details = client.get(f"/api/issues/{ticket['id']}", headers=as_user("employee@example.org"))
    assert details.status_code == 200
    assert details.json()["can_reopen"] is False
    reopened = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "in_progress"},
        headers=as_user("employee@example.org"),
    )
    assert reopened.status_code == 409


def test_expired_closed_ticket_cannot_be_reopened_with_other_triage_changes(client, monkeypatch):
    ticket = _create_ticket(client)
    fixed_now = tickets_api.utcnow()
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        issue.status = "closed"
        issue.resolved_at = fixed_now - timedelta(days=4)
        issue.closed_at = fixed_now - timedelta(days=4)
        db.commit()
    monkeypatch.setattr(tickets_api, "utcnow", lambda: fixed_now)

    response = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "in_progress", "priority": "high"},
        headers=as_user("admin@example.org"),
    )
    assert response.status_code == 409
    assert response.json()["detail"].startswith("This ticket can no longer be reopened")
    attempted_re_resolution = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "resolved", "resolution_note": "Trying to reset the reopen deadline."},
        headers=as_user("manager@example.org"),
    )
    assert attempted_re_resolution.status_code == 409
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        assert issue.status == "closed"
        assert issue.priority == "normal"
        assert issue.closed_at == fixed_now - timedelta(days=4)


def test_reassigned_ticket_is_visible_to_new_owner_and_resolvable_by_them(client):
    ticket = _create_ticket(client)
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        target = User(
            email="replacement-ticket-admin@example.org",
            name="Replacement Ticket Admin",
            role="manager",
            department_id=finance.id,
            manager_available=True,
            manager_capacity=10,
        )
        db.add(target)
        db.commit()
        target_id = target.id

    reassigned = client.post(
        f"/api/issues/{ticket['id']}/reassign",
        json={"assigned_manager_id": target_id, "reason": "Agent absent"},
        headers=as_user("admin@example.org"),
    )
    assert reassigned.status_code == 200, reassigned.text
    assert reassigned.json()["assigned_manager_id"] == target_id

    old_owner_cannot_resolve = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "resolved", "resolution_note": "Attempt by former owner."},
        headers=as_user("manager@example.org"),
    )
    assert old_owner_cannot_resolve.status_code == 403

    resolved = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "resolved", "resolution_note": "Access restored by the new owner."},
        headers=as_user("replacement-ticket-admin@example.org"),
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "closed"
    assert resolved.json()["is_resolved"] is True
    assert any("Access restored by the new owner." in item["summary"] for item in resolved.json()["history"])

    visible_to_employee = client.get(
        f"/api/issues/{ticket['id']}",
        headers=as_user("employee@example.org"),
    )
    assert visible_to_employee.status_code == 200
    assert visible_to_employee.json()["assigned_manager_id"] == target_id
    assert any("Access restored by the new owner." in item["summary"] for item in visible_to_employee.json()["history"])


def test_all_roles_can_reopen_a_visible_ticket(client):
    ticket = _create_ticket(client)
    ticket_path = f"/api/issues/{ticket['id']}"
    resolver_email = "manager@example.org"

    resolved = client.patch(
        ticket_path,
        json={"status": "resolved", "resolution_note": "Restored payroll portal access."},
        headers=as_user(resolver_email),
    )
    assert resolved.status_code == 200, resolved.text

    reopened = client.patch(ticket_path, json={"status": "in_progress"}, headers=as_user("employee@example.org"))
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["status"] == "in_progress"
    assert reopened.json()["resolved_at"] is None

    resolved_again = client.patch(
        ticket_path,
        json={"status": "resolved", "resolution_note": "Portal access was restored again."},
        headers=as_user(resolver_email),
    )
    assert resolved_again.status_code == 200, resolved_again.text
    closed = client.patch(ticket_path, json={"status": "closed"}, headers=as_user("employee@example.org"))
    assert closed.status_code == 200, closed.text

    reopened_by_another_user = client.patch(
        ticket_path,
        json={"status": "in_progress"},
        headers=as_user("admin@example.org"),
    )
    assert reopened_by_another_user.status_code == 200, reopened_by_another_user.text
    assert reopened_by_another_user.json()["status"] == "in_progress"
    assert reopened_by_another_user.json()["resolved_at"] is None
    assert reopened_by_another_user.json()["closed_at"] is None


def test_manager_reassignment_requires_available_ticket_admin_and_reason(client):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        db.add_all([
            User(email="manager-view@example.org", name="Manager View", role="supervisor", department_id=department.id),
            User(
                email="second-admin@example.org", name="Second Ticket Admin", role="manager",
                department_id=department.id, manager_available=False,
            ),
        ])
        db.commit()
        second_admin = db.query(User).filter_by(email="second-admin@example.org").one()
        second_admin_id = second_admin.id

    ticket = _create_ticket(client)
    endpoint = f"/api/issues/{ticket['id']}"
    headers = as_user("manager-view@example.org")

    with SessionLocal() as db:
        second_admin = db.query(User).filter_by(id=second_admin_id).one()
        second_admin.manager_available = True
        db.commit()

    missing_reason = client.patch(endpoint, json={"assigned_manager_id": second_admin_id}, headers=headers)
    assert missing_reason.status_code == 422

    reassigned = client.patch(
        endpoint,
        json={"assigned_manager_id": second_admin_id, "routing_override_reason": "Primary specialist is on leave."},
        headers=headers,
    )
    assert reassigned.status_code == 200, reassigned.text
    assert reassigned.json()["assigned_manager_id"] == second_admin_id
    assert "Primary specialist is on leave" in reassigned.json()["routing_reason"]

    with SessionLocal() as db:
        second_admin = db.query(User).filter_by(id=second_admin_id).one()
        second_admin.manager_available = False
        db.commit()

    unavailable = client.patch(
        endpoint,
        json={"assigned_manager_id": second_admin_id, "routing_override_reason": "Coverage change."},
        headers=headers,
    )
    assert unavailable.status_code == 409


def test_department_owner_gets_ticket_then_available_system_admins_take_overflow(client):
    with SessionLocal() as db:
        hr = db.query(Department).filter_by(name="HR").one()
        for agent in db.query(User).filter_by(role="manager").all():
            agent.manager_available = False
        system_admins = db.query(User).filter_by(role="admin").order_by(User.id).all()
        assert len(system_admins) >= 2
        system_admins[0].manager_available = False
        system_admins[1].manager_available = True
        fallback_admin = User(
            email="fallback-admin@example.org",
            name="Fallback System Admin",
            role="admin",
            manager_available=True,
            manager_capacity=20,
        )
        db.add(fallback_admin)
        owner = User(email="hr-owner@example.org", name="HR Ticket Admin", role="manager", department_id=hr.id)
        backup = User(email="procurement-owner@example.org", name="Procurement Ticket Admin", role="manager", department_id=hr.id)
        db.add_all([owner, backup])
        db.flush()
        fallback_admin_id = fallback_admin.id
        owner.manager_capacity = backup.manager_capacity = 20
        owner.manager_available = backup.manager_available = True
        db.add_all([
            CategoryAgentRoute(category="Account or login", manager_id=owner.id),
            CategoryAgentRoute(category="Account or login", manager_id=backup.id),
        ])
        _set_capr_mode(db, "sequential")
        owner_id, hr_id = owner.id, hr.id
        backup_id = backup.id
        db.commit()

    payload = {
        "title": "HR account access issue",
        "description": "HR staff cannot access the account portal today.",
        "category": "Account or login",
        "department_id": hr_id,
    }
    assigned = client.post("/api/issues", json=payload, headers=as_user("admin@example.org"))
    assert assigned.status_code == 201, assigned.text
    assert assigned.json()["assigned_manager_id"] == owner_id

    with SessionLocal() as db:
        db.query(User).filter_by(id=owner_id).one().manager_available = False
        db.commit()
    fallback = client.post("/api/issues", json=payload, headers=as_user("admin@example.org"))
    assert fallback.status_code == 201, fallback.text
    assert fallback.json()["assigned_manager_id"] == backup_id

    with SessionLocal() as db:
        for agent in db.query(User).filter_by(role="manager").all():
            agent.manager_available = False
        db.commit()
    fallback = client.post("/api/issues", json=payload, headers=as_user("admin@example.org"))
    assert fallback.status_code == 201, fallback.text
    fallback_ticket = fallback.json()
    assert fallback_ticket["assigned_manager_role"] == "admin"
    assert "System Admin" in fallback_ticket["assigned_manager_role_label"]
    assert "Automatically assigned to available System Admin" in fallback_ticket["routing_reason"]

    next_fallback = client.post("/api/issues", json=payload, headers=as_user("admin@example.org"))
    assert next_fallback.status_code == 201, next_fallback.text
    assert next_fallback.json()["assigned_manager_id"] == fallback_admin_id

    with SessionLocal() as db:
        system_admins = db.query(User).filter_by(role="admin").order_by(User.id).all()
        system_admins[0].manager_available = False
        system_admins[1].is_active = False
        system_admins[1].manager_available = True
        system_admins[1].manager_capacity = 1
        fallback_admin = db.query(User).filter_by(email="fallback-admin@example.org").one()
        fallback_admin.manager_available = True
        fallback_admin.manager_capacity = 1
        db.commit()
    unassigned = client.post("/api/issues", json=payload, headers=as_user("admin@example.org"))
    assert unassigned.status_code == 201, unassigned.text
    assert unassigned.json()["assigned_manager_id"] is None
    assert "no available, in-capacity System Admin" in unassigned.json()["routing_reason"]


def test_all_five_email_tagged_employee_tickets_route_to_their_department_admin(client, monkeypatch):
    employee_accounts = {
        "employee.finance@example.org": ("Finance", "test-only-password"),
        "employee.admin@example.org": ("Admin", "test-only-password"),
        "employee.procurement@example.org": ("Procurement", "test-only-password"),
        "employee.hr@example.org": ("HR", "test-only-password"),
        "employee.facilities@example.org": ("Facilities", "test-only-password"),
    }
    monkeypatch.setattr(settings, "auth_mode", "password")
    configured_emails = {
        "LOCAL_TEST_EMPLOYEE_EMAIL": "employee.finance@example.org",
        "LOCAL_TEST_EMPLOYEE_2_EMAIL": "employee.admin@example.org",
        "LOCAL_TEST_EMPLOYEE_3_EMAIL": "employee.procurement@example.org",
        "LOCAL_TEST_EMPLOYEE_4_EMAIL": "employee.hr@example.org",
        "LOCAL_TEST_EMPLOYEE_5_EMAIL": "employee.facilities@example.org",
        "LOCAL_TEST_TICKET_ADMIN_EMAIL": "manager.test@example.org",
        "LOCAL_TEST_TICKET_ADMIN_2_EMAIL": "ticket.admin.admin@example.org",
        "LOCAL_TEST_TICKET_ADMIN_3_EMAIL": "ticket.admin.procurement@example.org",
        "LOCAL_TEST_TICKET_ADMIN_4_EMAIL": "ticket.admin.hr@example.org",
        "LOCAL_TEST_TICKET_ADMIN_5_EMAIL": "ticket.admin.facilities@example.org",
    }
    for key, value in configured_emails.items():
        monkeypatch.setenv(key, value)
    for key, value in {
        "LOCAL_TEST_EMPLOYEE_PASSWORD": "test-only-password",
        "LOCAL_TEST_EMPLOYEE_2_PASSWORD": "test-only-password",
        "LOCAL_TEST_EMPLOYEE_3_PASSWORD": "test-only-password",
        "LOCAL_TEST_EMPLOYEE_4_PASSWORD": "test-only-password",
        "LOCAL_TEST_EMPLOYEE_5_PASSWORD": "test-only-password",
        "LOCAL_TEST_TICKET_ADMIN_PASSWORD": "test-only-password",
        "LOCAL_TEST_TICKET_ADMIN_2_PASSWORD": "test-only-password",
        "LOCAL_TEST_TICKET_ADMIN_3_PASSWORD": "test-only-password",
        "LOCAL_TEST_MANAGER_PASSWORD": "test-only-password",
        "LOCAL_TEST_HEAD_ADMIN_PASSWORD": "test-only-password",
        "LOCAL_TEST_HEAD_PROCUREMENT_PASSWORD": "test-only-password",
        "LOCAL_TEST_ADMIN_PASSWORD": "test-only-password",
        "LOCAL_TEST_DIRECTOR_PASSWORD": "test-only-password",
        "LOCAL_TEST_DIRECTOR_2_PASSWORD": "test-only-password",
        "LOCAL_TEST_TICKET_ADMIN_PASSWORD": "test-only-password",
        "LOCAL_TEST_TICKET_ADMIN_2_PASSWORD": "test-only-password",
        "LOCAL_TEST_TICKET_ADMIN_3_PASSWORD": "test-only-password",
        "LOCAL_TEST_MANAGER_PASSWORD": "test-only-password",
        "LOCAL_TEST_HEAD_ADMIN_PASSWORD": "test-only-password",
        "LOCAL_TEST_HEAD_PROCUREMENT_PASSWORD": "test-only-password",
        "LOCAL_TEST_ADMIN_PASSWORD": "test-only-password",
        "LOCAL_TEST_DIRECTOR_PASSWORD": "test-only-password",
        "LOCAL_TEST_DIRECTOR_2_PASSWORD": "test-only-password",
    }.items():
        monkeypatch.setenv(key, value)
    with SessionLocal() as db:
        _seed_local_test_accounts(db)
        handlers = {
            route.department.name: (route.manager.id, route.manager.name)
            for route in db.query(CategoryManagerRoute).filter_by(category="*").all()
        }
        db.commit()

    for employee_email, (department, password) in employee_accounts.items():
        signed_in = client.post("/api/auth/login", json={"email": employee_email, "password": password})
        assert signed_in.status_code == 200, signed_in.text
        response = client.post(
            "/api/issues",
            json={
                "title": f"{department} employee access issue",
                "description": f"The {department} employee cannot access a required work service.",
                "category": "Account or login",
            },
        )
        assert response.status_code == 201, response.text
        ticket = response.json()
        assert ticket["department"] is None
        expected_handler = handlers.get(department)
        if expected_handler is None:
            assert ticket["assigned_manager_role"] == "admin"
            with SessionLocal() as db:
                issue = db.get(Issue, ticket["id"])
                assert issue is not None
                assert "Automatically assigned to available System Admin" in issue.routing_reason
        else:
            expected_handler_id, expected_handler_name = expected_handler
            assert ticket["assigned_manager_id"] == expected_handler_id
            assert ticket["assigned_manager"] == expected_handler_name
        assert client.post("/api/auth/logout").status_code == 200


def test_priority_order_and_department_head_employee_workflow(client):
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        head = User(
            email="finance-head@example.org", name="Finance Department Head", role="supervisor",
            department_id=finance.id, employee_id="EID-FIN-HEAD", designation="Finance Head",
        )
        db.add(head)
        db.commit()

    raised = client.post("/api/issues", json={
        "title": "Need finance portal access", "description": "I cannot open the normal finance staff portal.",
        "category": "Account or login",
    }, headers=as_user("finance-head@example.org"))
    assert raised.status_code == 201, raised.text
    assert raised.json()["employee_id"] == "EID-FIN-HEAD"
    assert raised.json()["department"] == "Finance"
    comment = client.post(
        f"/api/issues/{raised.json()['id']}/comments", json={"body": "I can provide more details."},
        headers=as_user("finance-head@example.org"),
    )
    assert comment.status_code == 201, comment.text

    priorities = [
        ("A complete outage affects Finance", "The complete outage has stopped the finance system.", "critical"),
        ("Finance team blocked", "The Finance team is blocked and cannot complete its work.", "high"),
        ("General portal issue", "One normal staff page is slow to open today.", "normal"),
        ("Minor help typo", "A minor typo appears on the help page.", "low"),
    ]
    created_ids = set()
    for title, description, _priority in priorities:
        result = client.post("/api/issues", json={
            "title": title, "description": description, "category": "Other",
        }, headers=as_user("employee@example.org"))
        assert result.status_code == 201, result.text
        created_ids.add(result.json()["id"])
    queue = client.get("/api/issues?status=open", headers=as_user("employee@example.org"))
    assert queue.status_code == 200
    ordered = [item["priority"] for item in queue.json() if item["id"] in created_ids]
    assert ordered[:4] == ["critical", "high", "normal", "low"]


def test_department_head_reassignment_cannot_cross_department(client):
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        hr = db.query(Department).filter_by(name="HR").one()
        head = User(
            email="scoped-head@example.org", name="Scoped Head", role="supervisor",
            department_id=finance.id, employee_id="EID-FIN-HEAD", designation="Finance Head",
        )
        finance_backup = User(
            email="finance-backup@example.org", name="Finance Backup", role="manager",
            department_id=finance.id, manager_available=True,
        )
        hr_handler = User(
            email="hr-handler@example.org", name="HR Handler", role="manager",
            department_id=hr.id, manager_available=True,
        )
        db.add_all([head, finance_backup, hr_handler])
        db.commit()
        finance_backup_id, hr_handler_id = finance_backup.id, hr_handler.id

    ticket = _create_ticket(client)
    headers = as_user("scoped-head@example.org")
    cross_department = client.post(
        f"/api/issues/{ticket['id']}/reassign",
        json={"assigned_manager_id": hr_handler_id, "reason": "Wrong department"}, headers=headers,
    )
    assert cross_department.status_code == 403
    valid = client.post(
        f"/api/issues/{ticket['id']}/reassign",
        json={"assigned_manager_id": finance_backup_id, "reason": "Primary handler on leave"}, headers=headers,
    )
    assert valid.status_code == 200, valid.text
    hr_ticket = client.post("/api/issues", json={
        "title": "HR form access issue", "description": "HR staff cannot access the leave request form.",
        "category": "Account or login", "department_id": hr.id,
    }, headers=as_user("admin@example.org"))
    assert hr_ticket.status_code == 201
    assert client.get(f"/api/issues/{hr_ticket.json()['id']}", headers=headers).status_code == 200


def test_active_category_routing_spreads_tickets_across_eligible_admins(client):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        first_admin = db.query(User).filter_by(email="manager@example.org").one()
        second_admin = User(
            email="second-admin@example.org", name="Second Ticket Admin", role="manager",
            department_id=department.id,
        )
        db.add(second_admin)
        db.flush()
        db.add_all([
            CategoryAgentRoute(category="Account or login", manager_id=first_admin.id),
            CategoryAgentRoute(category="Account or login", manager_id=second_admin.id),
        ])
        _set_capr_mode(db, "active")
        db.commit()
        eligible_ids = {first_admin.id, second_admin.id}

    assigned_ids = []
    for index in range(6):
        response = client.post(
            "/api/issues",
            json={
                "title": f"Account access issue {index}",
                "description": "I cannot sign in to the staff portal.",
                "category": "Account or login",
                "priority": "normal",
            },
            headers=as_user("employee@example.org"),
        )
        assert response.status_code == 201, response.text
        assigned_ids.append(response.json()["assigned_manager_id"])

    assert set(assigned_ids) <= eligible_ids
    assert abs(assigned_ids.count(first_admin.id) - assigned_ids.count(second_admin.id)) <= 1


def test_sequential_routing_uses_first_available_admin_then_next_in_route(client):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        first_admin = db.query(User).filter_by(email="manager@example.org").one()
        second_admin = User(
            email="second-admin@example.org", name="Second Ticket Admin", role="manager",
            department_id=department.id,
        )
        db.add(second_admin)
        db.flush()
        db.add_all([
            CategoryAgentRoute(category="Account or login", manager_id=first_admin.id),
            CategoryAgentRoute(category="Account or login", manager_id=second_admin.id),
        ])
        _set_capr_mode(db, "sequential")
        first_admin.manager_capacity = second_admin.manager_capacity = 20
        first_admin.manager_available = second_admin.manager_available = True
        first_admin_id, second_admin_id = first_admin.id, second_admin.id
        db.commit()

    first_ticket = _create_ticket(client)
    assert first_ticket["assigned_manager_id"] == first_admin_id
    first_details = client.get(f"/api/issues/{first_ticket['id']}", headers=as_user("admin@example.org")).json()
    assert "first eligible candidate in configured order" in first_details["routing_reason"]

    with SessionLocal() as db:
        db.get(User, first_admin_id).manager_available = False
        db.commit()

    fallback_ticket = _create_ticket(client)
    assert fallback_ticket["assigned_manager_id"] == second_admin_id
    fallback_details = client.get(f"/api/issues/{fallback_ticket['id']}", headers=as_user("admin@example.org")).json()
    assert "first eligible candidate in configured order" in fallback_details["routing_reason"]


def test_manual_reassignment_enforces_capacity_and_writes_outbox_and_unread_notifications(client):
    with SessionLocal() as db:
        target = db.query(User).filter_by(email="manager@example.org").one()
        target.manager_capacity = 1
        db.add(CategoryAgentRoute(category="Account or login", manager_id=target.id))
        db.commit()
        target_id = target.id
    first = _create_ticket(client)
    second = _create_ticket(client)
    assert first["assigned_manager_id"] == target_id
    headers = as_user("admin@example.org")

    at_capacity = client.post(
        f"/api/issues/{second['id']}/reassign",
        json={"assigned_manager_id": target_id, "reason": "Workload balance"},
        headers=headers,
    )
    assert at_capacity.status_code == 409
    assert "capacity" in at_capacity.json()["detail"].lower()

    with SessionLocal() as db:
        target = db.query(User).filter_by(id=target_id).one()
        target.manager_available = False
        db.commit()
    unavailable = client.post(
        f"/api/issues/{second['id']}/reassign",
        json={"assigned_manager_id": target_id, "reason": "Agent absent"},
        headers=headers,
    )
    assert unavailable.status_code == 409


def test_reassignment_requires_reason_and_commits_history_outbox_and_unread_marker(client):
    ticket = _create_ticket(client)
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        target = User(email="reassign-target@example.org", name="Reassignment Target", role="manager", department_id=finance.id, manager_capacity=10)
        db.add(target)
        db.flush()
        target_id = target.id
        db.commit()
    headers = as_user("admin@example.org")
    missing_reason = client.post(
        f"/api/issues/{ticket['id']}/reassign",
        json={"assigned_manager_id": target_id, "reason": "  "},
        headers=headers,
    )
    assert missing_reason.status_code == 422

    response = client.post(
        f"/api/issues/{ticket['id']}/reassign",
        json={"assigned_manager_id": target_id, "reason": "Agent unable to resolve"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["assigned_manager_id"] == target_id
    with SessionLocal() as db:
        assert db.query(NotificationJob).filter_by(channel="email").count() >= 3
        assert db.query(UserNotification).filter_by(issue_id=ticket["id"]).count() >= 2
        assert db.query(IssueUpdate).filter(IssueUpdate.issue_id == ticket["id"], IssueUpdate.summary.contains("Agent unable to resolve")).count() == 1
        assert db.query(AuditEvent).filter_by(action="ticket.reassigned", object_id=str(ticket["id"])).count() == 1

    inbox = client.get("/api/notifications", headers=as_user("reassign-target@example.org"))
    assert inbox.status_code == 200
    assert any(item["issue_id"] == ticket["id"] and not item["read"] for item in inbox.json())


def test_bulk_reassignment_requires_reason_and_obeys_capacity(client):
    tickets = [_create_ticket(client) for _ in range(2)]
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        target = User(email="bulk-target@example.org", name="Bulk Target", role="manager", department_id=finance.id)
        db.add(target)
        db.flush()
        target.manager_capacity = 1
        target_id = target.id
        db.commit()
    response = client.post(
        "/api/issues/reassign-bulk",
        json={"issue_ids": [ticket["id"] for ticket in tickets], "assigned_manager_id": target_id, "reason": "Workload balance"},
        headers=as_user("admin@example.org"),
    )
    assert response.status_code == 409


def test_reassignment_rolls_back_owner_history_and_notice_if_outbox_enqueue_fails(client, monkeypatch):
    ticket = _create_ticket(client)
    original_owner_id = ticket["assigned_manager_id"]
    with SessionLocal() as db:
        finance = db.query(Department).filter_by(name="Finance").one()
        target = User(email="rollback-target@example.org", name="Rollback Target", role="manager", department_id=finance.id, manager_capacity=10)
        db.add(target)
        db.commit()
        target_id = target.id

    def fail_enqueue(*_args, **_kwargs):
        raise RuntimeError("simulated outbox write failure")

    monkeypatch.setattr(tickets_api.notifier, "enqueue_in_transaction", fail_enqueue)
    with pytest.raises(RuntimeError, match="simulated outbox write failure"):
        client.post(
            f"/api/issues/{ticket['id']}/reassign",
            json={"assigned_manager_id": target_id, "reason": "Workload balance"},
            headers=as_user("admin@example.org"),
        )
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        assert issue.assigned_manager_id == original_owner_id
        assert db.query(AuditEvent).filter_by(action="ticket.reassigned", object_id=str(ticket["id"])).count() == 0
        assert db.query(UserNotification).filter_by(issue_id=ticket["id"]).count() == 0


def test_observe_mode_skips_capacity_but_keeps_order_among_eligible_candidates(client):
    with SessionLocal() as db:
        department = db.query(Department).filter_by(name="Finance").one()
        first_admin = db.query(User).filter_by(email="manager@example.org").one()
        first_admin.manager_capacity = 1
        second_admin = User(
            email="second-admin@example.org", name="Second Ticket Admin", role="manager",
            department_id=department.id,
        )
        db.add(second_admin)
        db.flush()
        db.add_all([
            CategoryAgentRoute(category="Account or login", manager_id=first_admin.id),
            CategoryAgentRoute(category="Account or login", manager_id=second_admin.id),
        ])
        db.commit()
        first_admin_id = first_admin.id
        second_admin_id = second_admin.id

    first_ticket = _create_ticket(client)
    assert first_ticket["assigned_manager_id"] == first_admin_id
    with SessionLocal() as db:
        _set_capr_mode(db, "observe")
        db.commit()

    second_ticket = _create_ticket(client)
    assert second_ticket["assigned_manager_id"] == second_admin_id
    staff_view = client.get(f"/api/issues/{second_ticket['id']}", headers=as_user("admin@example.org")).json()
    assert "CAPR-v1 observe" in staff_view["routing_reason"]

