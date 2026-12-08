from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session
from ..config import AUTO_CLOSE_AFTER_HOURS, SLA_TARGETS_HOURS, settings
from ..models import CategoryAgentRoute, CategoryManagerRoute, Issue, IssueComment, RuntimeSetting, User, utcnow
from ..sla import sla_summary


STATUS_LABEL = {
    "new": "New",
    "in_progress": "In progress",
    "waiting": "Waiting for Requester",
    "resolved": "Resolved",
    "closed": "Closed",
}

def iso(moment) -> str:
    return moment.isoformat() + "Z"


def user_dict(user: User) -> dict:
    department = user.department.name if user.department else None
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "employee_id": user.employee_id or "",
        "designation": user.designation or "",
        "role": user.role,
        "department_id": user.department_id,
        "department": department,
        "programme_id": user.department_id,
        "programme": department,
        "is_active": user.is_active,
        "manager_available": user.manager_available,
        "manager_capacity": user.manager_capacity,
        "manager_skills": [item.strip() for item in (user.manager_skills or "").split(",") if item.strip()],
    }


def issue_dict(issue: Issue, detail: bool = False, viewer: User | None = None) -> dict:
    raised_by = issue.raised_by
    department = issue.department.name if issue.department else None
    auto_close_hours = AUTO_CLOSE_AFTER_HOURS.get(issue.priority, 0)
    data = {
        "id": issue.id,
        "ref": issue.ticket_code,
        "ticket_code": issue.ticket_code,
        "title": issue.title,
        "description": issue.description,
        "ticket_type": issue.ticket_type or "incident",
        "category": issue.category,
        "priority": issue.priority,
        "priority_reported": issue.priority_reported,
        "priority_reason": issue.priority_reason,
        "priority_override_reason": issue.priority_override_reason,
        "status": issue.status,
        "department_id": issue.department_id,
        "department": department,
        "programme_id": issue.department_id,
        "programme": department,
        "raised_by": raised_by.name if raised_by else None,
        "raised_by_email": raised_by.email if raised_by else None,
        "employee_id": issue.requester_employee_id or (raised_by.employee_id if raised_by else "") or "",
        "employee_name": issue.requester_name or (raised_by.name if raised_by else ""),
        "designation": issue.requester_designation or (raised_by.designation if raised_by else "") or "",
        "employee_email": issue.requester_email or (raised_by.email if raised_by else ""),
        "routing_reason": issue.routing_reason or "",
        "assignee": issue.assignee,
        "assigned_manager_id": issue.assigned_manager_id,
        "assigned_manager": issue.assigned_manager.name if issue.assigned_manager else None,
        "admin_note": issue.admin_note,
        "created_at": iso(issue.created_at),
        "updated_at": iso(issue.updated_at),
        "first_response_at": iso(issue.first_response_at) if issue.first_response_at else None,
        "resolved_at": iso(issue.resolved_at) if issue.resolved_at else None,
        "closed_at": iso(issue.closed_at) if issue.closed_at else None,
        "auto_close_at": (
            iso(issue.resolved_at + timedelta(hours=auto_close_hours))
            if issue.resolved_at and issue.status == "resolved" and auto_close_hours
            else None
        ),
    }
    data.update(sla_summary(issue))
    targets = SLA_TARGETS_HOURS[issue.priority]
    data["response_due_at"] = iso(issue.created_at + timedelta(hours=targets["response"]))
    data["resolution_due_at"] = iso(issue.created_at + timedelta(hours=targets["resolution"]))
    if viewer and viewer.role == "employee":
        data.pop("routing_reason", None)
    if viewer and viewer.role == "director" and issue.raised_by_id != viewer.id:
        data.pop("employee_id", None)
        data.pop("designation", None)
        data.pop("employee_email", None)
    if detail:
        can_see_internal = bool(
            viewer and (
                viewer.role == "admin"
                or (viewer.role == "manager" and issue.assigned_manager_id == viewer.id)
            )
        )
        data["history"] = [
            {"summary": u.summary, "by": u.changed_by.name if u.changed_by else "System", "at": iso(u.created_at)}
            for u in issue.updates
        ] + [
            {
                "summary": (
                    "Ticket created and assigned to support."
                    if viewer and viewer.role == "employee" and issue.assigned_manager_id
                    else "Ticket created. A System Admin will assign this ticket."
                    if viewer and viewer.role == "employee"
                    else event.summary
                ),
                "by": "System",
                "at": iso(event.created_at),
            }
            for event in issue.automation_events
        ] + [
            {
                "summary": "Internal note added" if comment.is_internal else "Public comment added",
                "by": comment.author.name if comment.author else "User",
                "at": iso(comment.created_at),
            }
            for comment in issue.comments
            if can_see_internal or not comment.is_internal
        ] + [
            {
                "summary": f"Attachment added: {attachment.filename}",
                "by": attachment.uploaded_by.name if attachment.uploaded_by else "User",
                "at": iso(attachment.created_at),
            }
            for attachment in issue.attachments
        ]
        data["history"].sort(key=lambda event: event["at"])
        data["comments"] = [
            comment_dict(comment) for comment in issue.comments
            if can_see_internal or not comment.is_internal
        ]
        data["attachments"] = [
            {
                "id": attachment.id,
                "filename": attachment.filename,
                "size_bytes": attachment.size_bytes,
                "created_at": iso(attachment.created_at),
                "uploaded_by": attachment.uploaded_by.name if attachment.uploaded_by else "User",
            }
            for attachment in issue.attachments
        ]
    return data


def comment_dict(comment: IssueComment) -> dict:
    author = comment.author
    return {
        "id": comment.id,
        "body": comment.body,
        "is_internal": comment.is_internal,
        "author": author.name if author else None,
        "role": author.role if author else None,
        "created_at": iso(comment.created_at),
    }


def load_issue(db: Session, issue_id: int) -> Issue | None:
    return db.scalar(select(Issue).where(Issue.id == issue_id).execution_options(populate_existing=True))


def can_view(user: User, issue: Issue) -> bool:
    if user.role == "admin":
        return True
    if user.role == "manager":
        return issue.assigned_manager_id == user.id or issue.raised_by_id == user.id
    if user.role == "director":
        return True
    if user.role == "supervisor":
        return issue.department_id == user.department_id or issue.raised_by_id == user.id
    return issue.raised_by_id == user.id


def admin_recipients(db: Session) -> list[str]:
    in_db = set(db.scalars(select(User.email).where(User.role == "admin")))
    return sorted(in_db | set(settings.admin_emails) | set(settings.issue_notification_emails))


def resolve_manager_route(
    db: Session, category: str, priority: str = "normal", department_id: int | None = None
) -> tuple[User | None, str]:
    """Route within the affected department; never silently send work elsewhere."""
    mode = db.get(RuntimeSetting, "capr_mode")
    capr_mode = mode.value if mode and mode.value in {"active", "observe"} else settings.capr_mode
    if department_id is None:
        return None, "No affected department was supplied; ticket is awaiting System Admin assignment."

    department_agents = list(db.scalars(select(User).where(
        User.role == "manager",
        User.department_id == department_id,
        User.is_active.is_(True),
        User.manager_available.is_(True),
    ).order_by(User.id)))
    agent_by_id = {agent.id: agent for agent in department_agents}
    manager_ids = [agent.id for agent in department_agents]
    exact_routes = list(db.scalars(select(CategoryManagerRoute).where(
        CategoryManagerRoute.department_id == department_id,
        CategoryManagerRoute.category == category,
    ).order_by(CategoryManagerRoute.id)))
    default_routes = list(db.scalars(select(CategoryManagerRoute).where(
        CategoryManagerRoute.department_id == department_id,
        CategoryManagerRoute.category == "*",
    ).order_by(CategoryManagerRoute.id)))
    exact = [agent_by_id[route.manager_id] for route in exact_routes if route.manager_id in agent_by_id]
    defaults = [agent_by_id[route.manager_id] for route in default_routes if route.manager_id in agent_by_id]
    department_category_agents = list(db.scalars(
        select(User)
        .join(CategoryAgentRoute, CategoryAgentRoute.manager_id == User.id)
        .where(
            CategoryAgentRoute.category == category,
            User.id.in_(manager_ids),
        )
        .order_by(CategoryAgentRoute.id)
    ))
    workload: dict[int, int] = {}
    last_assigned: dict[int, object] = {}
    active = list(db.scalars(select(Issue).where(
        Issue.assigned_manager_id.in_(manager_ids),
        Issue.status.notin_(["resolved", "closed"]),
    )))
    for issue in active:
        workload[issue.assigned_manager_id] = workload.get(issue.assigned_manager_id, 0) + 1
    candidates = []
    route_source = "department handler"
    for group, source in (
        (exact, "department category rule"),
        (department_category_agents, "category specialists in this department"),
        (defaults, "department default route"),
        (department_agents, "department handler fallback"),
    ):
        eligible = [manager for manager in group if workload.get(manager.id, 0) < manager.manager_capacity]
        if eligible:
            candidates = eligible
            route_source = source
            break
    if not candidates:
        return None, "Routing exception: no available in-capacity handler is configured for this department. Ticket is visible to the System Admin team for assignment."
    recent = db.execute(
        select(Issue.assigned_manager_id, Issue.created_at)
        .where(Issue.assigned_manager_id.in_(manager_ids))
        .order_by(Issue.created_at.desc())
    )
    for manager_id, assigned_at in recent:
        last_assigned.setdefault(manager_id, assigned_at)

    deadline_pressure: dict[int, float] = {}
    incoming_urgency = {"critical": 1.5, "high": 1.2, "normal": 1.0, "low": 0.8}.get(priority, 1.0)
    for issue in active:
        age_hours = max(0, (utcnow() - issue.created_at).total_seconds() / 3600)
        target = SLA_TARGETS_HOURS.get(issue.priority, SLA_TARGETS_HOURS["normal"])["resolution"]
        pressure = 2.0 if age_hours >= target else (1.0 if age_hours >= target * 0.8 else age_hours / max(1, target) * 0.5)
        deadline_pressure[issue.assigned_manager_id] = deadline_pressure.get(issue.assigned_manager_id, 0.0) + pressure * incoming_urgency
    factors: dict[int, tuple[float, float, float, float, float]] = {}
    def score(manager: User) -> tuple[float, int]:
        load = workload.get(manager.id, 0)
        headroom = max(0, manager.manager_capacity - load) / max(1, manager.manager_capacity) * 100
        skills = {value.strip().casefold() for value in (manager.manager_skills or "").split(",") if value.strip()}
        skill_fit = 100 if category.casefold() in skills else (50 if not skills else 0)
        deadline_readiness = max(0, 100 - (deadline_pressure.get(manager.id, 0.0) / max(1, manager.manager_capacity) * 50))
        last = last_assigned.get(manager.id)
        rotation = 50
        # Use stable sequence fairness when there is no manager history yet.
        if last is not None:
            rotation = min(100, max(0, (utcnow() - last).total_seconds() / (30 * 86400) * 100))
        combined = 0.40 * headroom + 0.30 * skill_fit + 0.20 * deadline_readiness + 0.10 * rotation
        factors[manager.id] = (combined, headroom, skill_fit, deadline_readiness, rotation)
        return combined, manager.id

    # Keep configured candidate order as a deterministic tie-breaker. Reversing
    # the full (score, id) tuple would bias equal scores toward later candidates.
    ranked = sorted(candidates, key=lambda manager: (-score(manager)[0], manager.id))
    selected = ranked[0] if capr_mode == "active" else candidates[0]
    selected_factors = factors[selected.id]
    reason = (
        f"CAPR-v1 {capr_mode}; {route_source} route "
        f"for department {department_id} ({category}); {len(ranked)} eligible departmental candidates; assigned to {selected.name}. "
        f"Selected score {selected_factors[0]:.0f}: headroom {selected_factors[1]:.0f}, "
        f"category skill {selected_factors[2]:.0f}, deadline readiness {selected_factors[3]:.0f}, "
        f"rotation fairness {selected_factors[4]:.0f}."
    )
    return selected, reason


def department_head(db: Session, department_id: int) -> User | None:
    """Return the active department head for ticket visibility/notification CC."""
    return db.scalar(select(User).where(
        User.role == "supervisor",
        User.department_id == department_id,
        User.is_active.is_(True),
    ).order_by(User.id).limit(1))
