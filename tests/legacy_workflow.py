from datetime import timedelta

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Issue, IssueAutomationEvent, IssueReminder, utcnow
from app.priority import classify_priority
from app import workflow

from .conftest import ADMIN, TRAINING, TRAINING_EMPLOYEE


def test_priority_rules_are_local_and_return_reasons():
    assert classify_priority("Security breach", "A data breach may have exposed accounts.")["priority"] == "critical"
    assert classify_priority("Batch outage", "The whole team is blocked and unable to work.")["priority"] == "high"
    assert classify_priority("Small typo", "This is a minor typo in a label.")["priority"] == "low"
    assert classify_priority("Question", "I cannot find the report page.")["priority"] == "normal"


def test_ticket_priority_assessment_and_override_audit(client):
    response = client.post(
        "/api/issues",
        json={
            "title": "Possible ransomware incident",
            "description": "A data breach may have compromised shared accounts.",
            "category": "Software",
            "priority": "normal",
        },
        headers=TRAINING_EMPLOYEE,
    )
    assert response.status_code == 201
    ticket = response.json()
    assert ticket["priority"] == "critical"
    assert ticket["priority_reported"] == "normal"
    assert "security or data incident" in ticket["priority_reason"]

    missing_reason = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"priority": "high"},
        headers=TRAINING,
    )
    assert missing_reason.status_code == 422
    overridden = client.patch(
        f"/api/issues/{ticket['id']}",
        json={"priority": "high", "priority_override_reason": "Confirmed only one user is affected."},
        headers=TRAINING,
    )
    assert overridden.status_code == 200
    assert overridden.json()["priority_override_reason"] == "Confirmed only one user is affected."
    assert "Confirmed only one user" in overridden.json()["history"][-1]["summary"]


def test_employee_can_resolve_and_reopen_only_their_ticket(client):
    ticket = client.post(
        "/api/issues",
        json={
            "title": "Printer setup question",
            "description": "Please help me connect to the office printer.",
            "category": "Printer or projector",
            "priority": "normal",
        },
        headers=TRAINING_EMPLOYEE,
    ).json()
    assert client.post(f"/api/issues/{ticket['id']}/resolve", headers=TRAINING).status_code == 404
    resolved = client.post(f"/api/issues/{ticket['id']}/resolve", headers=TRAINING_EMPLOYEE)
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["auto_close_at"]
    assert client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "closed"},
        headers=TRAINING,
    ).status_code == 403
    reopened = client.post(f"/api/issues/{ticket['id']}/reopen", headers=TRAINING_EMPLOYEE)
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "in_progress"
    assert reopened.json()["resolved_at"] is None
    assert reopened.json()["closed_at"] is None


def test_admin_registration_requires_existing_admin_approval(client):
    submitted = client.post(
        "/api/access-requests",
        json={
            "name": "New Administrator",
            "email": "new-admin@example.org",
            "requested_role": "admin",
        },
    )
    assert submitted.status_code == 202
    requests = client.get("/api/access-requests", headers=ADMIN).json()
    request = next(item for item in requests if item["email"] == "new-admin@example.org")
    assert client.post(
        f"/api/access-requests/{request['id']}/approve",
        json={"department_id": None},
        headers=TRAINING,
    ).status_code == 403
    approved = client.post(
        f"/api/access-requests/{request['id']}/approve",
        json={"department_id": None},
        headers=ADMIN,
    )
    assert approved.status_code == 200
    assert approved.json()["user"]["role"] == "admin"


def test_workflow_auto_closes_after_priority_grace_and_allows_reopen(
    client, monkeypatch
):
    ticket = client.post(
        "/api/issues",
        json={
            "title": "Data breach response",
            "description": "A security breach affects the company sign-in system.",
            "category": "Account or login",
            "priority": "normal",
        },
        headers=TRAINING_EMPLOYEE,
    ).json()
    assert ticket["priority"] == "critical"
    assert client.patch(
        f"/api/issues/{ticket['id']}",
        json={"status": "resolved"},
        headers=TRAINING,
    ).status_code == 200

    now = utcnow()
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        issue.resolved_at = now - timedelta(hours=25)
        db.commit()

    mailed = []
    monkeypatch.setattr(
        workflow.notifier,
        "notify_workflow_event",
        lambda issue, recipients, subject, details: mailed.append((issue, recipients, subject, details)),
    )
    assert workflow.process_workflows_once() == 1
    closed = client.get(f"/api/issues/{ticket['id']}", headers=TRAINING_EMPLOYEE).json()
    assert closed["status"] == "closed"
    assert closed["closed_at"]
    assert len(mailed) == 1 and "automatically closed" in mailed[0][2].lower()
    with SessionLocal() as db:
        event = db.scalar(
            select(IssueAutomationEvent).where(
                IssueAutomationEvent.issue_id == ticket["id"],
                IssueAutomationEvent.event_type == "auto_closed",
            )
        )
        assert event is not None

    reopened = client.post(f"/api/issues/{ticket['id']}/reopen", headers=TRAINING_EMPLOYEE)
    assert reopened.status_code == 200 and reopened.json()["status"] == "in_progress"


def test_sla_reminders_are_deduplicated_and_repeat_daily(client, monkeypatch):
    ticket = client.post(
        "/api/issues",
        json={
            "title": "Security breach review",
            "description": "A data breach may have exposed the account system.",
            "category": "Account or login",
            "priority": "normal",
        },
        headers=TRAINING_EMPLOYEE,
    ).json()
    now = utcnow()
    with SessionLocal() as db:
        issue = db.get(Issue, ticket["id"])
        issue.created_at = now - timedelta(minutes=50)
        db.commit()

    clock = [now]
    monkeypatch.setattr(workflow, "utcnow", lambda: clock[0])
    mailed = []
    monkeypatch.setattr(
        workflow.notifier,
        "notify_workflow_event",
        lambda issue, recipients, subject, details: mailed.append(subject),
    )

    assert workflow.process_workflows_once() == 1
    assert "at risk" in mailed[0].lower()
    assert workflow.process_workflows_once() == 0

    clock[0] = now + timedelta(minutes=15)
    assert workflow.process_workflows_once() == 1
    assert "overdue" in mailed[-1].lower()
    clock[0] = now + timedelta(hours=24, minutes=14)
    assert workflow.process_workflows_once() == 1
    clock[0] = now + timedelta(hours=24, minutes=16)
    assert workflow.process_workflows_once() == 1
    with SessionLocal() as db:
        reminders = list(
            db.scalars(
                select(IssueReminder).where(IssueReminder.issue_id == ticket["id"])
            )
        )
        assert {reminder.reminder_type for reminder in reminders} == {
            "response_at_risk",
            "response_breach",
            "resolution_breach",
        }
