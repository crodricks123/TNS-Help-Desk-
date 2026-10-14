from app.db import SessionLocal
from app.models import CategoryAgentRoute, Department, RuntimeSetting, User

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
    assert unavailable.status_code == 400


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


def test_observe_mode_keeps_configured_candidate_order_at_capacity(client):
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

    first_ticket = _create_ticket(client)
    assert first_ticket["assigned_manager_id"] == first_admin_id
    with SessionLocal() as db:
        db.add(RuntimeSetting(key="capr_mode", value="observe"))
        db.commit()

    second_ticket = _create_ticket(client)
    assert second_ticket["assigned_manager_id"] == first_admin_id
    assert "CAPR-v1 observe" in second_ticket["routing_reason"]

