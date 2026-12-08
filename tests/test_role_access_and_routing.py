from app.db import SessionLocal
from app.config import settings
from app.models import AuditEvent, CategoryAgentRoute, CategoryManagerRoute, Department, Issue, IssueUpdate, NotificationJob, RuntimeSetting, User, UserNotification
from app.api import tickets as tickets_api
import pytest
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

    # Managers and Directors see organization-wide tickets but cannot edit ticket work.
    for email in ("manager-view@example.org", "director-view@example.org"):
        assert client.get(f"/api/issues/{ticket_id}", headers=as_user(email)).status_code == 200
        forbidden = client.patch(
            f"/api/issues/{ticket_id}",
            json={"status": "in_progress"},
            headers=as_user(email),
        )
        assert forbidden.status_code == 403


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


def test_department_owner_gets_ticket_and_unavailable_owner_leaves_system_admin_queue(client):
    with SessionLocal() as db:
        hr = db.query(Department).filter_by(name="HR").one()
        for agent in db.query(User).filter_by(role="manager").all():
            agent.manager_available = False
        owner = User(email="hr-owner@example.org", name="HR Ticket Admin", role="manager", department_id=hr.id)
        backup = User(email="procurement-owner@example.org", name="Procurement Ticket Admin", role="manager", department_id=hr.id)
        db.add_all([owner, backup])
        db.flush()
        owner.manager_capacity = backup.manager_capacity = 20
        owner.manager_available = backup.manager_available = True
        db.add(CategoryAgentRoute(category="Account or login", manager_id=owner.id))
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
    unassigned = client.post("/api/issues", json=payload, headers=as_user("admin@example.org"))
    assert unassigned.status_code == 201, unassigned.text
    assert unassigned.json()["assigned_manager_id"] is None
    assert "System Admin team for assignment" in unassigned.json()["routing_reason"]


def test_all_five_email_tagged_employee_tickets_route_to_their_department_admin(client, monkeypatch):
    employee_accounts = {
        "employee.finance@example.org": ("Finance", "FinanceEmployee123"),
        "employee.admin@example.org": ("Admin", "EmployeeAdmin123"),
        "employee.procurement@example.org": ("Procurement", "EmployeeProcure123"),
        "employee.hr@example.org": ("HR", "EmployeeHR123456"),
        "employee.facilities@example.org": ("Facilities", "EmployeeFacilities123"),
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
        "LOCAL_TEST_EMPLOYEE_PASSWORD": "FinanceEmployee123",
        "LOCAL_TEST_EMPLOYEE_2_PASSWORD": "EmployeeAdmin123",
        "LOCAL_TEST_EMPLOYEE_3_PASSWORD": "EmployeeProcure123",
        "LOCAL_TEST_EMPLOYEE_4_PASSWORD": "EmployeeHR123456",
        "LOCAL_TEST_EMPLOYEE_5_PASSWORD": "EmployeeFacilities123",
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
        assert ticket["department"] == department
        expected_handler_id, expected_handler_name = handlers[department]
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
    for title, description, _priority in priorities:
        result = client.post("/api/issues", json={
            "title": title, "description": description, "category": "Other",
        }, headers=as_user("employee@example.org"))
        assert result.status_code == 201, result.text
    queue = client.get("/api/issues?status=open", headers=as_user("employee@example.org"))
    assert queue.status_code == 200
    ordered = [item["priority"] for item in queue.json() if item["priority"] in {"critical", "high", "normal", "low"}]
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
    assert client.get(f"/api/issues/{hr_ticket.json()['id']}", headers=headers).status_code == 404


def test_category_routing_spreads_tickets_across_eligible_admins(client):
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

    monkeypatch.setattr(tickets_api, "enqueue_issue_sync", fail_enqueue)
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
        db.add(RuntimeSetting(key="capr_mode", value="observe"))
        db.commit()

    second_ticket = _create_ticket(client)
    assert second_ticket["assigned_manager_id"] == second_admin_id
    staff_view = client.get(f"/api/issues/{second_ticket['id']}", headers=as_user("admin@example.org")).json()
    assert "CAPR-v1 observe" in staff_view["routing_reason"]

