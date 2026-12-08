from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
import json
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import notifier
from ..auth import get_current_user, require_admin
from ..audit import record_audit
from ..config import STATUSES, settings
from ..db import get_db
from ..models import AccessRequest, AuditEvent, CategoryAgentRoute, CategoryManagerRoute, Department, Issue, NotificationJob, SheetSyncJob, User, utcnow
from ..schemas import AccessRequestApproval, AccessRequestCreate, UserUpdate
from ..sheets_sync import retry_attention_jobs, sheets_configured
from ..sla import sla_summary
from ..reporting import REPORTS, REPORT_LABELS, build_report, csv_bytes, xlsx_bytes
from .common import admin_recipients, iso, user_dict

router = APIRouter(tags=["Administration"])


def _require_report_role(user: User) -> None:
    if user.role not in {"admin", "supervisor", "director"}:
        raise HTTPException(status_code=403, detail="Reports are available to System Admins, Managers, and Directors.")


def _report_filters(status, department_id, assigned_manager_id, category, priority, owner_state, sla_state, q):
    return {
        "status": status, "department_id": department_id, "assigned_manager_id": assigned_manager_id,
        "category": category, "priority": priority, "owner_state": owner_state, "sla_state": sla_state, "q": q,
    }


def _scope_report_filters(filters: dict, user: User) -> dict:
    if user.role == "supervisor":
        if user.department_id is None:
            raise HTTPException(status_code=403, detail="A Department Head account must be assigned a department to view reports.")
        filters["department_id"] = user.department_id
    return filters


@router.get("/reports")
def operational_reports(
    period: str = "this_week", start_date: str | None = None, end_date: str | None = None,
    status: str = "all", department_id: int | None = None, assigned_manager_id: int | None = None,
    category: str | None = None, priority: str | None = None, owner_state: str | None = None,
    sla_state: str | None = None, q: str = Query(default="", max_length=100),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _require_report_role(user)
    filters = _scope_report_filters(_report_filters(status, department_id, assigned_manager_id, category, priority, owner_state, sla_state, q), user)
    try:
        return build_report(db, period=period, start_date=start_date, end_date=end_date,
                            filters=filters, include_integrations=user.role == "admin")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/reports/export.csv")
def export_operational_report_csv(
    report: str, period: str = "this_week", start_date: str | None = None, end_date: str | None = None,
    status: str = "all", department_id: int | None = None, assigned_manager_id: int | None = None,
    category: str | None = None, priority: str | None = None, owner_state: str | None = None,
    sla_state: str | None = None, q: str = Query(default="", max_length=100),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _require_report_role(user)
    if report not in REPORTS:
        raise HTTPException(status_code=422, detail="Choose a valid report.")
    if report == "integrations" and user.role != "admin":
        raise HTTPException(status_code=403, detail="Integration status is restricted to System Admins.")
    filters = _scope_report_filters(_report_filters(status, department_id, assigned_manager_id, category, priority, owner_state, sla_state, q), user)
    try:
        result = build_report(db, period=period, start_date=start_date, end_date=end_date, filters=filters,
                              include_integrations=report == "integrations")
        content = csv_bytes(result, report)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="tns-{report}-{period}.csv"', "X-Content-Type-Options": "nosniff"})


@router.get("/reports/export.xlsx")
def export_operational_report_xlsx(
    period: str = "this_week", start_date: str | None = None, end_date: str | None = None,
    status: str = "all", department_id: int | None = None, assigned_manager_id: int | None = None,
    category: str | None = None, priority: str | None = None, owner_state: str | None = None,
    sla_state: str | None = None, q: str = Query(default="", max_length=100),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    _require_report_role(user)
    filters = _scope_report_filters(_report_filters(status, department_id, assigned_manager_id, category, priority, owner_state, sla_state, q), user)
    try:
        result = build_report(db, period=period, start_date=start_date, end_date=end_date, filters=filters,
                              include_integrations=user.role == "admin")
        content = xlsx_bytes(result, include_integrations=user.role == "admin")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Response(content=content,
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="tns-help-desk-{period}.xlsx"', "X-Content-Type-Options": "nosniff"})

@router.get("/summary")
def summary(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    issues = list(db.scalars(select(Issue)).unique())
    counts = {s: 0 for s in STATUSES}
    critical_open = 0
    unassigned_open = 0
    per_department: dict[str, int] = {}
    open_by_department: dict[str, int] = {}
    open_by_manager: dict[str, int] = {}
    per_category: dict[str, int] = {}
    sla_by_category: dict[str, dict] = {}
    per_priority: dict[str, int] = {}
    per_manager: dict[str, int] = {}
    response_times: list[float] = []
    resolution_times: list[float] = []
    resolved_count = compliant_count = at_risk = breached = 0
    for issue in issues:
        counts[issue.status] += 1
        per_department[issue.department.name] = per_department.get(issue.department.name, 0) + 1
        per_category[issue.category] = per_category.get(issue.category, 0) + 1
        category_sla = sla_by_category.setdefault(issue.category, {
            "tickets": 0, "open": 0, "at_risk": 0, "breached": 0,
            "resolved": 0, "within_sla": 0, "response_times": [], "resolution_times": [],
        })
        category_sla["tickets"] += 1
        per_priority[issue.priority] = per_priority.get(issue.priority, 0) + 1
        manager_name = issue.assigned_manager.name if issue.assigned_manager else "Unassigned"
        per_manager[manager_name] = per_manager.get(manager_name, 0) + 1
        sla = sla_summary(issue)
        if issue.status in {"resolved", "closed"}:
            resolved_count += 1
            compliant_count += bool(sla["sla_compliant"])
            category_sla["resolved"] += 1
            category_sla["within_sla"] += bool(sla["sla_compliant"])
        elif sla["sla_status"] == "At Risk":
            at_risk += 1
            category_sla["at_risk"] += 1
        if issue.status not in {"resolved", "closed"}:
            category_sla["open"] += 1
        if sla["sla_status"] == "Breached":
            breached += 1
            category_sla["breached"] += 1
        if sla["response_time_hours"] is not None:
            response_times.append(sla["response_time_hours"])
            category_sla["response_times"].append(sla["response_time_hours"])
        if sla["resolution_time_hours"] is not None:
            resolution_times.append(sla["resolution_time_hours"])
            category_sla["resolution_times"].append(sla["resolution_time_hours"])
        if issue.status not in {"resolved", "closed"}:
            open_by_department[issue.department.name] = open_by_department.get(issue.department.name, 0) + 1
            open_by_manager[manager_name] = open_by_manager.get(manager_name, 0) + 1
            if issue.priority == "critical":
                critical_open += 1
            if issue.assigned_manager_id is None:
                unassigned_open += 1
    category_sla_result = {
        category: {
            key: value for key, value in metrics.items()
            if key not in {"response_times", "resolution_times"}
        } | {
            "average_response_hours": round(sum(metrics["response_times"]) / len(metrics["response_times"]), 2) if metrics["response_times"] else None,
            "average_resolution_hours": round(sum(metrics["resolution_times"]) / len(metrics["resolution_times"]), 2) if metrics["resolution_times"] else None,
        }
        for category, metrics in sla_by_category.items()
    }
    return {
        "total": len(issues),
        "by_status": counts,
        "critical_open": critical_open,
        "unassigned_open": unassigned_open,
        "open_by_department": [
            {"department": d, "open": n}
            for d, n in sorted(open_by_department.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "open_by_manager": [
            {"manager": manager, "open": count}
            for manager, count in sorted(open_by_manager.items(), key=lambda row: (-row[1], row[0]))
        ],
        "high_priority": per_priority.get("high", 0),
        "sla_at_risk": at_risk,
        "sla_breached": breached,
        "sla_compliance": compliant_count / resolved_count if resolved_count else 0,
        "average_response_hours": round(sum(response_times) / len(response_times), 2) if response_times else None,
        "average_resolution_hours": round(sum(resolution_times) / len(resolution_times), 2) if resolution_times else None,
        "by_department": per_department,
        "by_category": per_category,
        "sla_by_category": category_sla_result,
        "by_priority": per_priority,
        "by_manager": per_manager,
        "auto_closed": sum(issue.status == "closed" for issue in issues),
        "priority_reclassified": sum(
            issue.priority != issue.priority_reported for issue in issues
        ),
    }


@router.get("/integrations/sheets/status")
def sheets_sync_status(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    jobs = list(
        db.scalars(
            select(SheetSyncJob)
            .where(SheetSyncJob.status.in_(("pending", "processing", "needs_attention")))
            .order_by(SheetSyncJob.updated_at.desc())
            .limit(100)
        )
    )
    counts = {
        status: db.scalar(select(func.count()).select_from(SheetSyncJob).where(SheetSyncJob.status == status)) or 0
        for status in ("pending", "processing", "synced", "needs_attention")
    }
    return {
        "enabled": sheets_configured(),
        "provider": (
            "apps_script"
            if settings.google_sheets_apps_script_url and settings.google_sheets_apps_script_token
            else "service_account"
            if settings.google_sheets_service_account_file or settings.google_sheets_service_account_json
            else None
        ),
        "spreadsheet_configured": bool(settings.google_sheets_spreadsheet_id),
        "counts": counts,
        "jobs": [
            {
                "ticket_id": job.issue.ticket_code,
                "department": job.issue.department.name,
                "target_sheet": job.target_sheet,
                "status": job.status,
                "attempt_count": job.attempt_count,
                "next_attempt_at": iso(job.next_attempt_at),
                "last_error": job.last_error,
            }
            for job in jobs
        ],
    }


@router.post("/integrations/sheets/retry")
def retry_sheet_sync(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    requeued = retry_attention_jobs(db)
    if requeued:
        record_audit(db, admin, "sheets.requeued", "sheet_sync_job", "multiple", {"count": requeued})
        db.commit()
    return {"requeued": requeued}


@router.get("/integrations/notifications/status")
def notification_status(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    statuses = ("pending", "processing", "sent", "needs_attention")
    counts = {
        status: db.scalar(select(func.count()).select_from(NotificationJob).where(NotificationJob.status == status)) or 0
        for status in statuses
    }
    jobs = db.scalars(select(NotificationJob)
        .where(NotificationJob.status.in_(("pending", "processing", "needs_attention")))
        .order_by(NotificationJob.created_at.desc()).limit(100))
    return {
        "configured": bool(settings.smtp_configured or settings.google_chat_webhook),
        "counts": counts,
        "jobs": [{
            "id": job.id, "channel": job.channel, "status": job.status,
            "attempt_count": job.attempt_count, "next_attempt_at": iso(job.next_attempt_at),
            "last_error": job.last_error,
        } for job in jobs],
    }


@router.post("/integrations/notifications/retry")
def retry_notification_jobs(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    jobs = list(db.scalars(select(NotificationJob).where(NotificationJob.status == "needs_attention")))
    now = utcnow()
    for job in jobs:
        job.status = "pending"
        job.attempt_count = 0
        job.next_attempt_at = now
        job.lease_until = None
        job.last_error = ""
        job.updated_at = now
    if jobs:
        record_audit(db, admin, "notifications.requeued", "notification_job", "multiple", {"count": len(jobs)})
    db.commit()
    return {"requeued": len(jobs)}


@router.get("/users")
def list_users(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [user_dict(u) for u in db.scalars(select(User).order_by(User.name))]


def access_request_dict(request: AccessRequest) -> dict:
    return {
        "id": request.id,
        "name": request.name,
        "email": request.email,
        "employee_id": request.employee_id or "",
        "designation": request.designation or "",
        "requested_role": request.requested_role,
        "requested_department": request.requested_department,
        "requested_programme": request.requested_department,
        "message": request.message,
        "status": request.status,
        "created_at": iso(request.created_at),
    }


@router.post("/access-requests", status_code=202)
def create_access_request(
    body: AccessRequestCreate,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Queue an access request; only an admin can provision the account."""
    email = body.email.strip().lower()
    domain = settings.allowed_email_domain
    if domain and not email.endswith("@" + domain):
        raise HTTPException(status_code=403, detail=f"Only @{domain} accounts can request Issue Desk access.")
    if body.requested_department:
        department = db.scalar(select(Department).where(Department.name.ilike(body.requested_department)))
        if department is None or not department.is_programme:
            raise HTTPException(status_code=422, detail="Choose an active organization department from the list.")

    exists = db.scalar(select(User.id).where(User.email == email))
    pending = db.scalar(
        select(AccessRequest.id).where(
            AccessRequest.email == email,
            AccessRequest.status == "pending",
        )
    )
    if not exists and not pending:
        request = AccessRequest(
            name=body.name.strip(),
            email=email,
            employee_id=body.employee_id.strip(),
            designation=body.designation.strip(),
            requested_role=body.requested_role,
            requested_department=body.requested_department.strip(),
            message=body.message.strip(),
        )
        db.add(request)
        db.commit()
        background.add_task(
            notifier.notify_access_request,
            access_request_dict(request),
            admin_recipients(db),
        )
    return {"message": "If eligible, your access request is in the administrator review queue."}


@router.get("/access-requests")
def list_access_requests(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    requests = db.scalars(
        select(AccessRequest).where(AccessRequest.status == "pending").order_by(AccessRequest.created_at)
    )
    return [access_request_dict(request) for request in requests]


@router.post("/access-requests/{request_id}/approve")
def approve_access_request(
    request_id: int,
    body: AccessRequestApproval,
    background: BackgroundTasks,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    request = db.get(AccessRequest, request_id)
    if request is None or request.status != "pending":
        raise HTTPException(status_code=404, detail="Pending access request not found.")
    department = db.get(Department, body.department_id) if body.department_id else None
    if request.requested_role in {"employee", "manager", "supervisor"} and department is None:
        raise HTTPException(status_code=400, detail="Choose a department before approving this account.")
    if body.department_id and department is None:
        raise HTTPException(status_code=404, detail="That department does not exist.")
    if department and not department.is_programme:
        raise HTTPException(status_code=400, detail="Select an active organization department.")

    user = db.scalar(select(User).where(User.email == request.email))
    if user is None:
        user = User(
            email=request.email,
            name=request.name,
            employee_id=request.employee_id or "",
            designation=request.designation or "",
            role=request.requested_role,
            department_id=department.id if department else None,
            is_active=True,
        )
        db.add(user)
    elif user.role == "admin":
        raise HTTPException(status_code=409, detail="An administrator account already exists for this email.")
    else:
        user.name = request.name
        user.employee_id = request.employee_id or ""
        user.designation = request.designation or ""
        user.role = request.requested_role
        user.department_id = department.id if department else None
        user.is_active = True
    db.flush()
    request.status = "approved"
    record_audit(db, admin, "access.approved", "access_request", request.id, {
        "role": request.requested_role,
        "programme": department.name if department else None,
        "user_id": user.id,
    })
    db.commit()
    db.refresh(user)
    background.add_task(notifier.notify_access_decision, request.email, request.requested_role, True)
    return {"status": request.status, "user": user_dict(user)}


@router.post("/access-requests/{request_id}/reject")
def reject_access_request(
    request_id: int,
    background: BackgroundTasks,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    request = db.get(AccessRequest, request_id)
    if request is None or request.status != "pending":
        raise HTTPException(status_code=404, detail="Pending access request not found.")
    request.status = "rejected"
    record_audit(db, admin, "access.rejected", "access_request", request.id, {"role": request.requested_role})
    db.commit()
    background.add_task(notifier.notify_access_decision, request.email, request.requested_role, False)
    return {"status": request.status}


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found.")
    before = {
        "name": target.name,
        "employee_id": target.employee_id,
        "designation": target.designation,
        "role": target.role,
        "department": target.department.name if target.department else None,
        "active": target.is_active,
        "manager_available": target.manager_available,
        "manager_capacity": target.manager_capacity,
        "manager_skills": target.manager_skills,
    }
    if body.role is not None and target.id == admin.id and body.role != "admin":
        raise HTTPException(status_code=400, detail="You cannot remove your own admin role.")
    new_role = body.role if body.role is not None else target.role
    new_department_id = body.department_id if body.department_id is not None else target.department_id
    if body.department_id is not None:
        department = db.get(Department, body.department_id)
        if department is None:
            raise HTTPException(status_code=404, detail="That department does not exist.")
        if not department.is_programme:
            raise HTTPException(status_code=400, detail="Choose an active organization department.")
    if new_role in {"employee", "manager", "supervisor"}:
        if new_department_id is None:
            raise HTTPException(status_code=400, detail="Assign an organization department before assigning this role.")
        assigned_department = db.get(Department, new_department_id)
        if assigned_department is None or not assigned_department.is_programme:
            raise HTTPException(status_code=400, detail="Assign an active organization department before assigning this role.")
    if target.role == "manager" and (new_role != "manager" or new_department_id != target.department_id):
        has_routes = db.scalar(
            select(CategoryManagerRoute.id).where(CategoryManagerRoute.manager_id == target.id).limit(1)
        )
        has_category_routes = db.scalar(
            select(CategoryAgentRoute.id).where(CategoryAgentRoute.manager_id == target.id).limit(1)
        )
        if new_role != "manager" and (has_routes or has_category_routes):
            raise HTTPException(status_code=409, detail="Remove this Ticket Admin from routing rules before changing their role.")
    target.department_id = new_department_id
    target.role = new_role
    if body.name:
        target.name = body.name.strip()
    if body.employee_id is not None:
        target.employee_id = body.employee_id.strip()
    if body.designation is not None:
        target.designation = body.designation.strip()
    if body.is_active is not None:
        if target.id == admin.id and not body.is_active:
            raise HTTPException(status_code=400, detail="You cannot suspend your own account.")
        target.is_active = body.is_active
    if body.manager_available is not None:
        target.manager_available = body.manager_available
    if body.manager_capacity is not None:
        target.manager_capacity = body.manager_capacity
    if body.manager_skills is not None:
        target.manager_skills = ",".join(body.manager_skills)
    after_department = db.get(Department, target.department_id) if target.department_id else None
    after = {
        "name": target.name,
        "employee_id": target.employee_id,
        "designation": target.designation,
        "role": target.role,
        "department": after_department.name if after_department else None,
        "active": target.is_active,
        "manager_available": target.manager_available,
        "manager_capacity": target.manager_capacity,
        "manager_skills": target.manager_skills,
    }
    if before != after:
        record_audit(db, admin, "user.updated", "user", target.id, {"before": before, "after": after})
    db.commit()
    db.refresh(target)
    return user_dict(target)


@router.get("/audit")
def list_audit_events(page: int = 1, page_size: int = 50, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    page_size = min(max(page_size, 1), 100)
    events = db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .limit(page_size).offset((max(1, page) - 1) * page_size))
    return [{
        "id": event.id, "actor_email": event.actor_email, "action": event.action,
        "object_type": event.object_type, "object_id": event.object_id,
        "details": json.loads(event.details or "{}"), "created_at": iso(event.created_at),
    } for event in events]
