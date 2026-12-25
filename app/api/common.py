from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import AUTO_CLOSE_AFTER_HOURS, SLA_TARGETS_HOURS, settings
from ..models import (
    CategoryAgentRoute,
    CategoryManagerRoute,
    Issue,
    IssueComment,
    RuntimeSetting,
    User,
    utcnow,
)
from ..permissions import ROLE_LABELS, capabilities_for_role, has_capability
from ..sla import sla_summary

STATUS_LABEL = {
    "new": "New",
    "in_progress": "In progress",
    "waiting": "Waiting for Requester",
    "resolved": "Resolved",
    "closed": "Closed",
}
TICKET_REOPEN_WINDOW = timedelta(days=3)

def iso(moment) -> str:
    return moment.isoformat() + "Z"


def ticket_reopen_deadline(issue: Issue) -> datetime | None:
    resolved_or_closed_at = issue.closed_at or issue.resolved_at
    return resolved_or_closed_at + TICKET_REOPEN_WINDOW if resolved_or_closed_at else None


def can_reopen_ticket(issue: Issue, now: datetime | None = None) -> bool:
    deadline = ticket_reopen_deadline(issue)
    return bool(issue.status in {"resolved", "closed"} and deadline and deadline > (now or utcnow()))


def can_access_ticket_pipeline(user: User, issue: Issue) -> bool:
    if issue.raised_by_id == user.id:
        return True
    if user.role in {"admin", "director"}:
        return True
    if user.role == "manager":
        return issue.assigned_manager_id == user.id
    if user.role == "supervisor":
        return issue.department_id is not None and issue.department_id == user.department_id
    return False


def user_dict(user: User, hide_department: bool = False) -> dict:
    department = user.department.name if user.department else None
    if hide_department:
        department = None
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "employee_id": user.employee_id or "",
        "designation": user.designation or "",
        "role": user.role,
        "identity": "employee",
        "access_role": user.role,
        "access_role_label": ROLE_LABELS.get(user.role, user.role),
        "permissions": capabilities_for_role(user.role),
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
    if viewer and viewer.role == "employee":
        department = None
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
        "is_resolved": issue.status in {"resolved", "closed"} or issue.resolved_at is not None,
        "department_id": issue.department_id,
        "department": department,
        "programme_id": issue.department_id,
        "programme": department,
        "raised_by": raised_by.name if raised_by else None,
        "raised_by_email": raised_by.email if raised_by else None,
        "is_requester": bool(viewer and issue.raised_by_id == viewer.id),
        "employee_id": issue.requester_employee_id or (raised_by.employee_id if raised_by else "") or "",
        "employee_name": issue.requester_name or (raised_by.name if raised_by else ""),
        "designation": issue.requester_designation or (raised_by.designation if raised_by else "") or "",
        "employee_email": issue.requester_email or (raised_by.email if raised_by else ""),
        "routing_reason": issue.routing_reason or "",
        "assignee": issue.assignee,
        "assigned_manager_id": issue.assigned_manager_id,
        "assigned_manager": issue.assigned_manager.name if issue.assigned_manager else None,
        "assigned_manager_role": issue.assigned_manager.role if issue.assigned_manager else None,
        "assigned_manager_role_label": ROLE_LABELS.get(issue.assigned_manager.role, issue.assigned_manager.role)
        if issue.assigned_manager else None,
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
    if viewer:
        in_pipeline = can_access_ticket_pipeline(viewer, issue)
        data["can_manage_lifecycle"] = any(
            has_capability(viewer.role, capability)
            for capability in ("tickets.start_visible", "tickets.close_resolved", "tickets.reopen_visible")
        )
        data["can_reopen"] = (
            has_capability(viewer.role, "tickets.reopen_visible")
            and can_reopen_ticket(issue)
        )
        data["can_resolve"] = (
            has_capability(viewer.role, "tickets.resolve_pipeline")
            and in_pipeline
            and issue.status not in {"resolved", "closed"}
        )
        reopen_deadline = ticket_reopen_deadline(issue)
        data["reopen_deadline_at"] = iso(reopen_deadline) if reopen_deadline else None
        data["can_access_attachments"] = in_pipeline
    data.update(sla_summary(issue))
    targets = SLA_TARGETS_HOURS[issue.priority]
    data["response_due_at"] = iso(issue.created_at + timedelta(hours=targets["response"]))
    data["resolution_due_at"] = iso(issue.created_at + timedelta(hours=targets["resolution"]))
    if viewer and viewer.role == "employee":
        data.pop("routing_reason", None)
        if issue.raised_by_id != viewer.id:
            data["raised_by"] = "Organization employee"
            for field in ("raised_by_email", "employee_id", "employee_name", "designation", "employee_email"):
                data.pop(field, None)
    if viewer and viewer.role == "director" and issue.raised_by_id != viewer.id:
        data.pop("employee_id", None)
        data.pop("designation", None)
        data.pop("employee_email", None)
    if detail:
        can_access_attachments = bool(viewer and can_access_ticket_pipeline(viewer, issue))
        can_see_internal = bool(
            viewer and (
                has_capability(viewer.role, "tickets.work_any")
                or (
                    has_capability(viewer.role, "tickets.work_assigned")
                    and issue.assigned_manager_id == viewer.id
                )
            )
        )
        data["history"] = [
            {"summary": u.summary, "by": actor_label(u.changed_by, "System"), "at": iso(u.created_at)}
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
                "by": actor_label(comment.author, "User"),
                "at": iso(comment.created_at),
            }
            for comment in issue.comments
            if can_see_internal or not comment.is_internal
        ] + [
            {
                "summary": f"Attachment added: {attachment.filename}",
                "by": actor_label(attachment.uploaded_by, "User"),
                "at": iso(attachment.created_at),
            }
            for attachment in issue.attachments
            if can_access_attachments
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
                "uploaded_by": actor_label(attachment.uploaded_by, "User"),
            }
            for attachment in issue.attachments
            if can_access_attachments
        ]
    return data


def comment_dict(comment: IssueComment) -> dict:
    author = comment.author
    return {
        "id": comment.id,
        "body": comment.body,
        "is_internal": comment.is_internal,
        "author": actor_label(author, "") or None,
        "role": author.role if author else None,
        "created_at": iso(comment.created_at),
    }


def actor_label(user: User | None, fallback: str) -> str:
    if user is None:
        return fallback
    if user.role == "employee" and user.employee_id:
        return f"Employee ID {user.employee_id}"
    return user.name


def ensure_employee_id_available(db: Session, employee_id: str, exclude_user_id: int | None = None) -> None:
    normalized_id = employee_id.strip()
    if not normalized_id:
        return
    query = select(User.id).where(
        func.lower(User.employee_id) == normalized_id.lower(),
        User.employee_id != "",
    )
    if exclude_user_id is not None:
        query = query.where(User.id != exclude_user_id)
    if db.scalar(query.limit(1)) is not None:
        raise HTTPException(status_code=409, detail="That Employee ID is already assigned to another account.")


def load_issue(db: Session, issue_id: int) -> Issue | None:
    return db.scalar(select(Issue).where(Issue.id == issue_id).execution_options(populate_existing=True))


def can_view(user: User, issue: Issue) -> bool:
    del issue
    return has_capability(user.role, "tickets.view_organization")


def admin_recipients(db: Session) -> list[str]:
    in_db = set(db.scalars(select(User.email).where(User.role == "admin")))
    return sorted(in_db | set(settings.admin_emails) | set(settings.issue_notification_emails))


def resolve_manager_route(
    db: Session, category: str, priority: str = "normal", department_id: int | None = None
) -> tuple[User | None, str]:
    """Route within the affected department; never silently send work elsewhere."""
    mode = db.get(RuntimeSetting, "capr_mode")
    capr_mode = mode.value if mode and mode.value in {"sequential", "active", "observe"} else settings.capr_mode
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
    route_source = "Ticket Admin"
    for group, source in (
        (exact, "department category rule"),
        (department_category_agents, "category specialists in this department"),
        (defaults, "department default route"),
        (department_agents, "Ticket Admin fallback"),
    ):
        eligible = [manager for manager in group if workload.get(manager.id, 0) < manager.manager_capacity]
        if eligible:
            candidates = eligible
            route_source = source
            break
    if not candidates:
        system_admins = list(db.scalars(select(User).where(
            User.role == "admin",
            User.is_active.is_(True),
            User.manager_available.is_(True),
        ).order_by(User.id)))
        system_admin_ids = [admin.id for admin in system_admins]
        system_admin_loads = dict(db.execute(
            select(Issue.assigned_manager_id, func.count(Issue.id))
            .where(
                Issue.assigned_manager_id.in_(system_admin_ids),
                Issue.status.notin_(["resolved", "closed"]),
            )
            .group_by(Issue.assigned_manager_id)
        ).all()) if system_admin_ids else {}
        eligible_admins = [
            admin for admin in system_admins
            if system_admin_loads.get(admin.id, 0) < admin.manager_capacity
        ]
        if eligible_admins:
            selected_admin = min(
                eligible_admins,
                key=lambda admin: (system_admin_loads.get(admin.id, 0), admin.id),
            )
            reason = (
                "no affected department was supplied"
                if department_id is None
                else "no available, in-capacity Ticket Admin for this department"
            )
            return selected_admin, (
                f"CAPR-v1 {capr_mode}; {reason}. "
                f"Automatically assigned to available System Admin {selected_admin.name}."
            )
        reason = (
            "no affected department was supplied"
            if department_id is None
            else "no available, in-capacity Ticket Admin is configured for this department"
        )
        return None, (
            f"Routing exception: {reason} "
            "and no available, in-capacity System Admin can take the ticket. Ticket remains in the System Admin queue."
        )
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
    if capr_mode == "active":
        ranked = sorted(candidates, key=lambda manager: (-score(manager)[0], manager.id))
        selected = ranked[0]
        selected_factors = factors[selected.id]
        selection_reason = (
            f"workload score {selected_factors[0]:.0f}: headroom {selected_factors[1]:.0f}, "
            f"category skill {selected_factors[2]:.0f}, deadline readiness {selected_factors[3]:.0f}, "
            f"rotation fairness {selected_factors[4]:.0f}"
        )
    else:
        selected = candidates[0]
        selection_reason = f"first eligible candidate in configured order: {selected.name}"
    reason = (
        f"CAPR-v1 {capr_mode}; {route_source} route "
        f"for department {department_id} ({category}); {len(candidates)} eligible departmental candidates; "
        f"{selection_reason}."
    )
    return selected, reason


def department_head(db: Session, department_id: int) -> User | None:
    """Return the active department head for ticket visibility/notification CC."""
    return db.scalar(select(User).where(
        User.role == "supervisor",
        User.department_id == department_id,
        User.is_active.is_(True),
    ).order_by(User.id).limit(1))
