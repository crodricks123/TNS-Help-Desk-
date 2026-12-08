import base64
import binascii
import re
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from .. import notifier
from ..auth import get_current_user
from ..config import AUTO_CLOSE_AFTER_HOURS, STATUSES, settings
from ..db import get_db
from ..audit import record_audit
from ..models import Department, Issue, IssueAttachment, IssueAutomationEvent, IssueComment, IssueUpdate, SupportCategory, User, UserNotification, utcnow
from ..priority import classify_priority
from ..schemas import BulkTicketReassignment, IssueAttachmentCreate, IssueCommentCreate, IssueCreate, IssueTriage, TicketReassignment
from ..sheets_sync import enqueue_issue_sync
from ..sla import sla_summary
from .common import (
    STATUS_LABEL,
    admin_recipients,
    can_view,
    comment_dict,
    department_head,
    issue_dict,
    load_issue,
    resolve_manager_route,
)

router = APIRouter(tags=["Tickets"])
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
MAX_ATTACHMENTS_PER_TICKET = 10
ALLOWED_ATTACHMENT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".txt", ".csv", ".docx", ".xlsx"}


@router.get("/ticket-admins")
def list_ticket_admins(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role not in {"admin", "supervisor", "director"}:
        raise HTTPException(status_code=403, detail="Department handler directory is restricted to department heads, directors, and System Admins.")
    open_loads = dict(db.execute(
        select(Issue.assigned_manager_id, func.count(Issue.id))
        .where(Issue.status.not_in(("resolved", "closed")))
        .group_by(Issue.assigned_manager_id)
    ).all())
    agents_query = select(User).where(User.role == "manager")
    if user.role == "supervisor":
        agents_query = agents_query.where(User.department_id == user.department_id)
    return [{
        "id": agent.id,
        "role": agent.role,
        "name": agent.name,
        "email": agent.email,
        "department": agent.department.name if agent.department else None,
        "manager_available": agent.manager_available,
        "is_active": agent.is_active,
        "manager_capacity": agent.manager_capacity,
        "open_workload": open_loads.get(agent.id, 0),
        "skills": [skill.strip() for skill in (agent.manager_skills or "").split(",") if skill.strip()],
    } for agent in db.scalars(agents_query.order_by(User.name))]


def _reassignment_actor(user: User) -> bool:
    return user.role in {"admin", "supervisor", "director"}


def _queue_ownership_notice(db: Session, issue: Issue, target: User, previous: User | None, reason: str) -> None:
    ref = issue.ticket_code or f"#{issue.id}"
    subject = f"Ticket {ref} was assigned to you"
    body = (
        f"Ticket {ref}: {issue.title}\n"
        f"New owner: {target.name}\n"
        f"Previous owner: {previous.name if previous else 'Unassigned'}\n"
        f"Reason: {reason}\n"
        f"Open the help desk to review the ticket."
    )
    recipients = {target.email, issue.raised_by.email}
    if previous:
        recipients.add(previous.email)
    recipients.update(admin_recipients(db))
    head = department_head(db, issue.department_id)
    if head:
        recipients.add(head.email)
    for recipient in sorted(address for address in recipients if address):
        notifier.enqueue_in_transaction(db, "email", {"to": [recipient], "cc": [], "subject": subject, "body": body})
    notified_users = {target.id, issue.raised_by_id}
    if previous:
        notified_users.add(previous.id)
    if head:
        notified_users.add(head.id)
    for user_id in notified_users:
        db.add(UserNotification(
            user_id=user_id,
            issue_id=issue.id,
            message=f"Ticket {ref} ownership changed to {target.name}.",
        ))
    if settings.google_chat_webhook:
        notifier.enqueue_in_transaction(db, "chat", {"text": f"Ticket {ref} ownership changed to {target.name}. Reason: {reason}"})


def _locked_reassignment_target(db: Session, target_id: int) -> User:
    target = db.scalar(select(User).where(User.id == target_id).with_for_update())
    if target is None or target.role != "manager" or not target.is_active or not target.manager_available:
        raise HTTPException(status_code=409, detail="Choose an active, available handler.")
    return target


def _validate_reassignment_scope(actor: User, issue: Issue, target: User) -> None:
    if target.department_id != issue.department_id:
        raise HTTPException(status_code=403, detail="A ticket must stay assigned to a handler in its affected department.")
    if actor.role == "supervisor" and actor.department_id != issue.department_id:
        raise HTTPException(status_code=403, detail="Department heads can reassign only tickets and handlers in their own department.")


@router.get("/reassignment-options")
def reassignment_options(
    category: str = Query(min_length=2, max_length=40),
    department_id: int | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not _reassignment_actor(user):
        raise HTTPException(status_code=403, detail="Handler options are restricted to reassignment roles.")
    if user.role == "supervisor":
        department_id = user.department_id
    load_rows = db.execute(
        select(Issue.assigned_manager_id, func.count(Issue.id))
        .where(Issue.status.not_in(("resolved", "closed")))
        .group_by(Issue.assigned_manager_id)
    ).all()
    loads = dict(load_rows)
    suggested, reason = resolve_manager_route(db, category, department_id=department_id)
    options = []
    agents_query = select(User).where(
        User.role == "manager", User.is_active.is_(True), User.manager_available.is_(True),
    )
    if department_id is not None:
        agents_query = agents_query.where(User.department_id == department_id)
    for agent in db.scalars(agents_query.order_by(User.name)):
        workload = loads.get(agent.id, 0)
        if workload >= agent.manager_capacity:
            continue
        skills = [skill.strip() for skill in (agent.manager_skills or "").split(",") if skill.strip()]
        options.append({
            "id": agent.id,
            "name": agent.name,
            "department": agent.department.name if agent.department else None,
            "open_workload": workload,
            "capacity": agent.manager_capacity,
            "skills": skills,
            "category_match": category.casefold() in {skill.casefold() for skill in skills},
            "suggested": bool(suggested and suggested.id == agent.id),
            "suggestion_reason": reason if suggested and suggested.id == agent.id else "",
        })
    return {"category": category, "suggested_id": suggested.id if suggested else None, "suggestion_reason": reason, "items": options}


@router.get("/notifications")
def list_notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    notices = list(db.scalars(
        select(UserNotification).where(UserNotification.user_id == user.id)
        .order_by(UserNotification.created_at.desc()).limit(50)
    ))
    return [{
        "id": notice.id,
        "issue_id": notice.issue_id,
        "message": notice.message,
        "created_at": notice.created_at.isoformat(),
        "read": notice.read_at is not None,
    } for notice in notices]


@router.post("/notifications/{notification_id}/read", status_code=204)
def mark_notification_read(notification_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    notice = db.scalar(select(UserNotification).where(
        UserNotification.id == notification_id, UserNotification.user_id == user.id,
    ))
    if notice:
        notice.read_at = utcnow()
        db.commit()


@router.post("/issues/{issue_id}/reassign")
def reassign_issue(issue_id: int, body: TicketReassignment, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not _reassignment_actor(user):
        raise HTTPException(status_code=403, detail="Only a System Admin, Manager, or Director can reassign a ticket.")
    issue = load_issue(db, issue_id)
    if issue is None or not can_view(user, issue):
        raise HTTPException(status_code=404, detail="Ticket not found.")
    target = _locked_reassignment_target(db, body.assigned_manager_id)
    _validate_reassignment_scope(user, issue, target)
    current_load = db.scalar(select(func.count(Issue.id)).where(
        Issue.assigned_manager_id == target.id,
        Issue.status.not_in(("resolved", "closed")),
        Issue.id != issue.id,
    )) or 0
    if issue.status not in {"resolved", "closed"} and current_load >= target.manager_capacity:
        raise HTTPException(status_code=409, detail="That department handler is at open-ticket capacity. Choose another available handler in this department.")
    if issue.assigned_manager_id == target.id:
        raise HTTPException(status_code=409, detail="This ticket is already assigned to that handler.")
    previous = issue.assigned_manager
    previous_name = previous.name if previous else "Unassigned"
    issue.assigned_manager_id = target.id
    issue.assigned_manager = target
    issue.routing_reason = f"{user.name} reassigned from {previous_name} to {target.name}: {body.reason}"
    issue.updated_at = utcnow()
    db.add(IssueUpdate(issue_id=issue.id, changed_by_id=user.id, summary=issue.routing_reason))
    record_audit(db, user, "ticket.reassigned", "issue", issue.id, {
        "ticket_code": issue.ticket_code,
        "previous_owner_id": previous.id if previous else None,
        "previous_owner": previous_name,
        "new_owner_id": target.id,
        "new_owner": target.name,
        "reason": body.reason,
    })
    _queue_ownership_notice(db, issue, target, previous, body.reason)
    enqueue_issue_sync(db, issue)
    db.commit()
    db.refresh(issue)
    return issue_dict(issue, detail=True, viewer=user)


@router.post("/issues/reassign-bulk")
def reassign_issues_bulk(body: BulkTicketReassignment, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not _reassignment_actor(user):
        raise HTTPException(status_code=403, detail="Only a System Admin, Manager, or Director can reassign tickets.")
    target = _locked_reassignment_target(db, body.assigned_manager_id)
    issues = list(db.scalars(select(Issue).where(Issue.id.in_(body.issue_ids)).with_for_update()).unique())
    if len(issues) != len(body.issue_ids) or any(not can_view(user, issue) for issue in issues):
        raise HTTPException(status_code=404, detail="One or more selected tickets are not available to reassign.")
    moving = [issue for issue in issues if issue.assigned_manager_id != target.id and issue.status not in {"resolved", "closed"}]
    current_load = db.scalar(select(func.count(Issue.id)).where(
        Issue.assigned_manager_id == target.id,
        Issue.status.not_in(("resolved", "closed")),
        Issue.id.not_in(body.issue_ids),
    )) or 0
    if current_load + len(moving) > target.manager_capacity:
        raise HTTPException(status_code=409, detail="That department handler does not have capacity for the selected tickets.")
    changed = []
    for issue in issues:
        _validate_reassignment_scope(user, issue, target)
        if issue.assigned_manager_id == target.id:
            continue
        previous = issue.assigned_manager
        previous_name = previous.name if previous else "Unassigned"
        issue.assigned_manager_id = target.id
        issue.assigned_manager = target
        issue.routing_reason = f"{user.name} reassigned from {previous_name} to {target.name}: {body.reason}"
        issue.updated_at = utcnow()
        db.add(IssueUpdate(issue_id=issue.id, changed_by_id=user.id, summary=issue.routing_reason))
        record_audit(db, user, "ticket.reassigned", "issue", issue.id, {
            "ticket_code": issue.ticket_code, "previous_owner_id": previous.id if previous else None,
            "previous_owner": previous_name, "new_owner_id": target.id,
            "new_owner": target.name, "reason": body.reason,
        })
        _queue_ownership_notice(db, issue, target, previous, body.reason)
        enqueue_issue_sync(db, issue)
        changed.append(issue.ticket_code)
    db.commit()
    return {"reassigned": len(changed), "ticket_codes": changed, "assigned_to": target.name}

@router.post("/issues", status_code=201)
def raise_issue(
    body: IssueCreate,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # Employees always report under the active department on their approved
    # profile. A client-supplied department must not rewrite that snapshot.
    if user.role in {"employee", "supervisor", "manager"}:
        dept_id = user.department_id
        if not dept_id:
            raise HTTPException(status_code=400, detail="A System Admin must assign your department before you can raise a ticket.")
        if body.department_id is not None and body.department_id != dept_id:
            raise HTTPException(status_code=403, detail="Tickets must use the department on your approved profile.")
    else:
        dept_id = body.department_id if body.department_id is not None else user.department_id
    if not dept_id:
        raise HTTPException(status_code=400, detail="Choose your department first.")
    department = db.get(Department, dept_id)
    if department is None:
        raise HTTPException(status_code=404, detail="That department does not exist.")
    if not department.is_programme:
        raise HTTPException(
            status_code=400,
            detail="Your organization department is inactive. Ask the system administrator to assign an active department.",
        )
    category = db.scalar(select(SupportCategory).where(
        func.lower(SupportCategory.name) == body.category.strip().lower(),
        SupportCategory.is_active.is_(True),
    ))
    if category is None:
        raise HTTPException(status_code=422, detail="Choose an active ticket category.")
    if user.role in {"employee", "supervisor", "director"} and (not (user.employee_id or "").strip() or not (user.designation or "").strip()):
        raise HTTPException(
            status_code=409,
            detail="Your employee ID and designation are missing. Complete your employee profile before submitting a ticket.",
        )
    classified = classify_priority(body.title, body.description)
    manager, routing_reason = resolve_manager_route(db, category.name, classified["priority"], dept_id)
    issue = Issue(
        title=body.title.strip(),
        description=body.description.strip(),
        ticket_type=body.ticket_type,
        category=category.name,
        priority=classified["priority"],
        priority_reported=body.priority,
        priority_reason=classified["reason"],
        department_id=dept_id,
        department=department,
        raised_by_id=user.id,
        requester_employee_id=user.employee_id or "",
        requester_name=user.name,
        requester_designation=user.designation or "",
        requester_email=user.email,
        assigned_manager_id=manager.id if manager else None,
        routing_reason=routing_reason,
    )
    db.add(issue)
    db.flush()
    db.add(
        IssueAutomationEvent(
            issue_id=issue.id,
            event_type="routing_exception" if manager is None else "ticket_created",
            summary=(
                f"{routing_reason} Ticket placed in the system administrator queue for assignment. "
                if manager is None
                else f"{routing_reason} Assigned to {manager.name}. "
            ) + f"Assessed priority {classified['priority']}: {classified['reason']}",
        )
    )
    enqueue_issue_sync(db, issue)
    record_audit(db, user, "ticket.created", "issue", issue.id, {
        "ticket_code": issue.ticket_code,
        "ticket_type": issue.ticket_type,
        "category": issue.category,
        "priority": issue.priority,
    })
    db.commit()

    fresh = load_issue(db, issue.id)
    head = department_head(db, dept_id)
    recipients = set(admin_recipients(db))
    if manager and (head is None or manager.id != head.id):
        recipients.add(manager.email)
    cc_recipients = {head.email} if head else set()
    cc_recipients.difference_update(recipients)
    cc_recipients.discard(user.email)
    background.add_task(
        notifier.notify_new_issue,
        issue_dict(fresh),
        sorted(recipients),
        sorted(cc_recipients),
    )
    background.add_task(notifier.notify_ticket_received, issue_dict(fresh), user.email)
    return issue_dict(fresh, detail=True, viewer=user)


@router.post("/priority/suggest")
def suggest_priority(body: IssueCreate, user: User = Depends(get_current_user)):
    del user
    return classify_priority(body.title, body.description)


@router.get("/issues")
def list_issues(
    status: str = "open",
    department_id: int | None = None,
    assigned_manager_id: int | None = None,
    category: str | None = Query(default=None, max_length=40),
    priority: str | None = None,
    owner_state: str | None = None,
    sla_state: str | None = None,
    q: str = Query(default="", max_length=100),
    date_from: date | None = None,
    date_to: date | None = None,
    page: int | None = Query(default=None, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if status not in {"all", "open", "unassigned", *STATUSES}:
        raise HTTPException(status_code=422, detail="Choose a valid ticket status filter.")
    if priority is not None and priority not in {"low", "normal", "high", "critical"}:
        raise HTTPException(status_code=422, detail="Choose a valid priority filter.")
    if owner_state is not None and owner_state not in {"unavailable", "unassigned"}:
        raise HTTPException(status_code=422, detail="Choose a valid ownership filter.")
    if sla_state is not None and sla_state not in {"on_track", "at_risk", "missed"}:
        raise HTTPException(status_code=422, detail="Choose a valid deadline filter.")
    stmt = select(Issue)

    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Start date must be on or before end date.")
    if date_from:
        stmt = stmt.where(Issue.created_at >= datetime.combine(date_from, time.min))
    if date_to:
        stmt = stmt.where(Issue.created_at <= datetime.combine(date_to, time.max))

    if department_id is not None:
        department = db.get(Department, department_id)
        if department is None or not department.is_programme:
            raise HTTPException(status_code=422, detail="Choose an active organization department.")
        stmt = stmt.where(Issue.department_id == department_id)
    if assigned_manager_id is not None:
        stmt = stmt.where(Issue.assigned_manager_id == assigned_manager_id)
    if category:
        stmt = stmt.where(func.lower(Issue.category) == category.strip().lower())
    if priority:
        stmt = stmt.where(Issue.priority == priority)
    if owner_state == "unassigned":
        stmt = stmt.where(Issue.assigned_manager_id.is_(None))
    elif owner_state == "unavailable":
        stmt = stmt.where(
            Issue.assigned_manager_id.is_not(None),
            or_(
                Issue.assigned_manager.has(User.is_active.is_(False)),
                Issue.assigned_manager.has(User.manager_available.is_(False)),
            ),
        )

    if user.role == "employee":
        stmt = stmt.where(Issue.raised_by_id == user.id)
    elif user.role == "manager":
        stmt = stmt.where(or_(Issue.assigned_manager_id == user.id, Issue.raised_by_id == user.id))
    elif user.role == "supervisor":
        stmt = stmt.where(or_(Issue.department_id == user.department_id, Issue.raised_by_id == user.id))

    if status == "unassigned":
        stmt = stmt.where(
            Issue.assigned_manager_id.is_(None),
            Issue.status.not_in(("resolved", "closed")),
        )
    elif status == "open":
        stmt = stmt.where(Issue.status.not_in(("resolved", "closed")))
    elif status in STATUSES:
        stmt = stmt.where(Issue.status == status)

    term = q.strip()
    if term:
        like = f"%{term}%"
        stmt = stmt.where(
            or_(
                Issue.title.ilike(like),
                Issue.description.ilike(like),
                Issue.requester_employee_id.ilike(like),
                Issue.requester_name.ilike(like),
                Issue.requester_email.ilike(like),
                Issue.requester_designation.ilike(like),
            )
        )

    priority_rank = case(
        (Issue.priority == "critical", 0),
        (Issue.priority == "high", 1),
        (Issue.priority == "normal", 2),
        (Issue.priority == "low", 3),
        else_=4,
    )
    stmt = stmt.order_by(priority_rank, Issue.created_at.asc(), Issue.id.asc())
    if sla_state:
        matching = [
            issue for issue in db.scalars(stmt).unique()
            if {
                "on_track": "Within SLA",
                "at_risk": "At Risk",
                "missed": "Breached",
            }[sla_state] == sla_summary(issue)["sla_status"]
        ]
        total = len(matching)
        new_count = sum(issue.status == "new" for issue in matching)
        if page is None:
            return [issue_dict(issue, viewer=user) for issue in matching[:500]]
        items = matching[(page - 1) * page_size : page * page_size]
        return {"items": [issue_dict(issue, viewer=user) for issue in items], "total": total, "page": page,
                "page_size": page_size, "new_count": new_count}
    if page is None:
        return [issue_dict(i, viewer=user) for i in db.scalars(stmt.limit(500)).unique()]

    new_count_query = select(func.count()).select_from(
        stmt.where(Issue.status == "new").order_by(None).subquery()
    )
    new_count = db.scalar(new_count_query) or 0
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    items = db.scalars(stmt.limit(page_size).offset((page - 1) * page_size)).unique()
    return {
        "items": [issue_dict(issue, viewer=user) for issue in items],
        "total": total,
        "page": page,
        "page_size": page_size,
        "new_count": new_count,
    }


@router.get("/issues/{issue_id}")
def get_issue(issue_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    issue = load_issue(db, issue_id)
    if issue is None or not can_view(user, issue):
        raise HTTPException(status_code=404, detail="Issue not found.")
    return issue_dict(issue, detail=True, viewer=user)


@router.post("/issues/{issue_id}/ai-draft")
def draft_issue_response(
    issue_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.role not in {"admin", "manager"}:
        raise HTTPException(status_code=403, detail="Only support staff can draft ticket responses.")
    if not settings.ai_enabled:
        raise HTTPException(status_code=503, detail="AI drafts are disabled until AI_API_URL, AI_MODEL, and AI_API_KEY are configured.")
    issue = load_issue(db, issue_id)
    if issue is None or not can_view(user, issue):
        raise HTTPException(status_code=404, detail="Issue not found.")
    if user.role == "manager" and issue.assigned_manager_id != user.id:
        raise HTTPException(status_code=403, detail="Only the assigned department handler can draft a response.")
    comments = [
        item.body[:600]
        for item in issue.comments if not item.is_internal
    ]
    conversation = "\n".join(comments[-8:])[:2400]
    prompt = (
        f"Ticket: {issue.title[:120]}\nCategory: {issue.category}\n"
        f"Priority: {issue.priority}\nDescription: {issue.description[:1800]}\n"
        f"Recent conversation:\n{conversation}"
    )
    payload = json.dumps({
        "model": settings.ai_model,
        "temperature": 0.3,
        "max_tokens": 350,
        "messages": [
            {"role": "system", "content": "Draft a concise, empathetic help-desk reply. Ask one useful follow-up if needed. Do not claim the issue is fixed, invent facts, expose internal notes, or include confidential data. Return only the draft text."},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    request = Request(
        settings.ai_api_url,
        data=payload,
        headers={"Authorization": f"Bearer {settings.ai_api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            result = json.loads(response.read(1_000_000))
        draft = result["choices"][0]["message"]["content"].strip()
        if not draft or len(draft) > 4000:
            raise ValueError("The AI provider returned an empty or oversized draft.")
        return {"draft": draft}
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=502, detail="The AI service could not create a draft. Try again or write a reply manually.") from exc


@router.post("/issues/{issue_id}/comments", status_code=201)
def add_issue_comment(
    issue_id: int,
    body: IssueCommentCreate,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issue = load_issue(db, issue_id)
    if issue is None or not can_view(user, issue):
        raise HTTPException(status_code=404, detail="Issue not found.")
    if user.role in {"supervisor", "director"} and issue.raised_by_id != user.id:
        raise HTTPException(status_code=403, detail="Department Heads and Directors can comment only on tickets they raised.")
    if user.role == "manager" and issue.assigned_manager_id != user.id and issue.raised_by_id != user.id:
        raise HTTPException(status_code=403, detail="You can track this ticket, but only its assigned manager can comment.")
    if body.is_internal and not (user.role == "admin" or (user.role == "manager" and issue.assigned_manager_id == user.id)):
        raise HTTPException(status_code=403, detail="Internal notes are only available to the support team.")

    comment = IssueComment(
        issue_id=issue.id,
        author_id=user.id,
        body=body.body,
        is_internal=body.is_internal,
    )
    db.add(comment)
    record_audit(
        db, user,
        "ticket.internal_note_added" if body.is_internal else "ticket.comment_added",
        "issue", issue.id, {"ticket_code": issue.ticket_code},
    )
    enqueue_issue_sync(db, issue)
    db.commit()
    db.refresh(comment)
    head = department_head(db, issue.department_id)
    recipients = set(admin_recipients(db))
    if not body.is_internal:
        recipients.add(issue.raised_by.email)
    if issue.assigned_manager and (head is None or issue.assigned_manager.id != head.id):
        recipients.add(issue.assigned_manager.email)
    cc_recipients = {head.email} if head else set()
    cc_recipients.difference_update(recipients)
    recipients.discard(user.email)
    cc_recipients.discard(user.email)
    background.add_task(
        notifier.notify_ticket_comment,
        issue_dict(issue),
        user.name,
        body.body,
        sorted(recipients),
        sorted(cc_recipients),
    )
    return comment_dict(comment)


@router.post("/issues/{issue_id}/attachments", status_code=201)
def add_issue_attachment(
    issue_id: int,
    body: IssueAttachmentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issue = load_issue(db, issue_id)
    if issue is None or not can_view(user, issue):
        raise HTTPException(status_code=404, detail="Issue not found.")
    if user.role in {"supervisor", "director"} and issue.raised_by_id != user.id:
        raise HTTPException(status_code=403, detail="Department Heads and Directors can add files only to tickets they raised.")
    if user.role == "manager" and issue.assigned_manager_id != user.id and issue.raised_by_id != user.id:
        raise HTTPException(status_code=403, detail="You can track this ticket, but only its assigned manager can add attachments.")
    filename = body.filename.replace("\\", "/").split("/")[-1].strip()
    filename = re.sub(r"[^A-Za-z0-9._ -]", "_", filename).strip(" .")[:180]
    extension = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if not filename or extension not in ALLOWED_ATTACHMENT_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Attach a PDF, image, text, CSV, DOCX, or XLSX file.")
    try:
        file_data = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=400, detail="The attachment data is invalid.") from exc
    if not file_data or len(file_data) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="Each attachment must be between 1 byte and 5 MB.")
    attachment_count = db.scalar(
        select(func.count()).select_from(IssueAttachment).where(IssueAttachment.issue_id == issue.id)
    ) or 0
    if attachment_count >= MAX_ATTACHMENTS_PER_TICKET:
        raise HTTPException(status_code=413, detail="A ticket can have at most 10 attachments.")

    attachment = IssueAttachment(
        issue_id=issue.id,
        uploaded_by_id=user.id,
        filename=filename,
        size_bytes=len(file_data),
        data=file_data,
    )
    db.add(attachment)
    record_audit(db, user, "ticket.attachment_added", "issue", issue.id, {
        "ticket_code": issue.ticket_code, "filename": filename, "size_bytes": len(file_data),
    })
    db.commit()
    db.refresh(attachment)
    return {
        "id": attachment.id,
        "filename": attachment.filename,
        "size_bytes": attachment.size_bytes,
        "created_at": attachment.created_at.isoformat() + "Z",
        "uploaded_by": user.name,
    }


@router.get("/issues/{issue_id}/attachments/{attachment_id}")
def download_issue_attachment(
    issue_id: int,
    attachment_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issue = load_issue(db, issue_id)
    if issue is None or not can_view(user, issue):
        raise HTTPException(status_code=404, detail="Issue not found.")
    attachment = db.get(IssueAttachment, attachment_id)
    if attachment is None or attachment.issue_id != issue.id:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    return Response(
        content=attachment.data,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{attachment.filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/issues/{issue_id}")
def triage_issue(
    issue_id: int,
    body: IssueTriage,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    issue = load_issue(db, issue_id)
    if issue is None:
        raise HTTPException(status_code=404, detail="Issue not found.")
    if not can_view(user, issue):
        raise HTTPException(status_code=404, detail="Issue not found.")
    can_reassign = user.role in {"admin", "supervisor", "director"}
    can_work_ticket = user.role == "manager" and user.id == issue.assigned_manager_id
    if not can_reassign and not can_work_ticket:
        raise HTTPException(status_code=403, detail="Only the assigned department handler or an authorized administrator can update this ticket.")
    if user.role in {"supervisor", "director"} and (
        body.status is not None or body.priority is not None or body.assignee is not None or body.admin_note is not None
    ):
        raise HTTPException(status_code=403, detail="Department Heads and Directors can reassign ownership; ticket work is reserved for the assigned handler.")

    changes: list[str] = []
    notify = False
    ownership_notice_queued = False
    now = utcnow()
    priority_changed = bool(body.priority and body.priority != issue.priority)
    if body.status and body.status != issue.status:
        if body.status == "closed" and user.role not in {"admin", "manager"}:
            raise HTTPException(status_code=403, detail="Only support administrators or the automatic workflow can close a ticket.")
        changes.append(f"Status {STATUS_LABEL[issue.status]} to {STATUS_LABEL[body.status]}")
        issue.status = body.status
        notify = True
        if body.status in {"in_progress", "waiting", "resolved"} and issue.first_response_at is None:
            issue.first_response_at = now
        if body.status == "closed":
            issue.resolved_at = issue.resolved_at or now
            issue.closed_at = now
        elif body.status == "resolved":
            issue.resolved_at = now
            issue.closed_at = None
        else:
            issue.resolved_at = None
            issue.closed_at = None
    if body.priority and body.priority != issue.priority:
        reason = (body.priority_override_reason or "").strip()
        if not reason:
            raise HTTPException(status_code=422, detail="Explain why the automatic priority is being overridden.")
        changes.append(f"Priority {issue.priority} to {body.priority}: {reason}")
        issue.priority = body.priority
        issue.priority_override_reason = reason
    if "assigned_manager_id" in body.model_fields_set:
        if user.role not in {"admin", "supervisor", "director"}:
            raise HTTPException(status_code=403, detail="Only a system administrator, manager, or director can change ticket ownership.")
        if body.assigned_manager_id is None:
            raise HTTPException(status_code=400, detail="Choose an eligible handler from this department.")
        manager = _locked_reassignment_target(db, body.assigned_manager_id)
        _validate_reassignment_scope(user, issue, manager)
        if issue.assigned_manager_id != manager.id:
            reason = (body.routing_override_reason or "").strip()
            if not reason:
                raise HTTPException(status_code=422, detail="Give a reason when manually reassigning a ticket.")
            current_load = db.scalar(select(func.count(Issue.id)).where(
                Issue.assigned_manager_id == manager.id,
                Issue.status.not_in(("resolved", "closed")),
                Issue.id != issue.id,
            )) or 0
            if issue.status not in {"resolved", "closed"} and current_load >= manager.manager_capacity:
                raise HTTPException(status_code=409, detail="That department handler is at open-ticket capacity. Choose another available handler in this department.")
            previous = issue.assigned_manager.name if issue.assigned_manager else "Unassigned"
            previous_user = issue.assigned_manager
            issue.assigned_manager_id = manager.id
            issue.assigned_manager = manager
            role_label = {"admin": "System Admin", "supervisor": "Department Head", "director": "Director"}.get(user.role, "System Admin")
            issue.routing_reason = f"{role_label} reassigned from {previous} to {manager.name}: {reason}"
            changes.append(issue.routing_reason)
            notify = True
            _queue_ownership_notice(db, issue, manager, previous_user, reason)
            ownership_notice_queued = True
    if body.assignee is not None and body.assignee.strip() != issue.assignee:
        issue.assignee = body.assignee.strip()
        changes.append(f"Assigned to {issue.assignee}" if issue.assignee else "Assignee cleared")
        notify = True
    if body.admin_note is not None and body.admin_note.strip() != issue.admin_note:
        issue.admin_note = body.admin_note.strip()
        changes.append("Note updated")
        notify = True
        if issue.first_response_at is None:
            issue.first_response_at = now

    if changes:
        issue.updated_at = now
        db.add(IssueUpdate(issue_id=issue.id, changed_by_id=user.id, summary="; ".join(changes)))
        record_audit(db, user, "ticket.updated", "issue", issue.id, {
            "ticket_code": issue.ticket_code,
            "changes": changes,
        })
        enqueue_issue_sync(db, issue)
        db.commit()
        issue = load_issue(db, issue_id)
        if notify and not ownership_notice_queued:
            recipients = {issue.raised_by.email}
            if issue.assigned_manager:
                recipients.add(issue.assigned_manager.email)
            recipients.update(admin_recipients(db))
            head = department_head(db, issue.department_id)
            if head:
                recipients.add(head.email)
            recipients.discard(user.email)
            background.add_task(notifier.notify_status_change, issue_dict(issue), sorted(recipients))
        if priority_changed:
            recipients = {issue.raised_by.email}
            if issue.assigned_manager:
                recipients.add(issue.assigned_manager.email)
            recipients.update(admin_recipients(db))
            head = department_head(db, issue.department_id)
            if head:
                recipients.add(head.email)
            recipients.discard(user.email)
            background.add_task(
                notifier.notify_priority_change,
                issue_dict(issue),
                sorted(recipients),
            )

    return issue_dict(issue, detail=True, viewer=user)
