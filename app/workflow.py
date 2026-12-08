"""Durable ticket auto-close and SLA reminder worker."""
import asyncio
import json
import logging
from datetime import timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from . import notifier
from .config import AUTO_CLOSE_AFTER_HOURS, SLA_TARGETS_HOURS, settings
from .db import SessionLocal
from .api.common import department_head
from .models import CategoryManagerRoute, Issue, IssueAutomationEvent, IssueReminder, NotificationJob, User, utcnow
from .sheets_sync import enqueue_issue_sync

log = logging.getLogger("issuedesk.workflow")


def process_notification_jobs_once(limit: int = 25) -> int:
    """Claim and deliver durable email/chat jobs with bounded retries."""
    now = utcnow()
    with SessionLocal() as db:
        jobs = list(db.scalars(
            select(NotificationJob)
            .where(or_(
                and_(NotificationJob.status == "pending", NotificationJob.next_attempt_at <= now),
                and_(NotificationJob.status == "processing", NotificationJob.lease_until <= now),
            ))
            .order_by(NotificationJob.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        ))
        claimed = []
        for job in jobs:
            job.status = "processing"
            job.lease_until = now + timedelta(minutes=2)
            job.attempt_count += 1
            job.updated_at = now
            claimed.append((job.id, job.channel, job.payload, job.attempt_count))
        db.commit()

    delivered = 0
    for job_id, channel, serialized_payload, attempt in claimed:
        try:
            payload = json.loads(serialized_payload)
            if channel == "email":
                notifier.deliver_email(payload)
            elif channel == "chat":
                notifier.deliver_chat(payload)
            else:
                raise ValueError("Unknown notification channel")
        except Exception as exc:
            log.warning("Outbound notification job %s failed (%s)", job_id, type(exc).__name__)
            with SessionLocal() as db:
                job = db.get(NotificationJob, job_id)
                if job:
                    job.status = "needs_attention" if attempt >= 8 else "pending"
                    job.next_attempt_at = utcnow() + timedelta(seconds=min(30 * (2 ** (attempt - 1)), 3600))
                    job.lease_until = None
                    job.last_error = type(exc).__name__[:500]
                    job.updated_at = utcnow()
                    db.commit()
        else:
            with SessionLocal() as db:
                job = db.get(NotificationJob, job_id)
                if job:
                    job.status = "sent"
                    job.lease_until = None
                    job.last_error = ""
                    job.updated_at = utcnow()
                    db.commit()
                    delivered += 1
    return delivered


def _claim_reminder(db, issue_id: int, reminder_type: str, now, repeat: bool) -> bool:
    insert = sqlite_insert if db.bind.dialect.name == "sqlite" else postgresql_insert
    result = db.execute(
        insert(IssueReminder)
        .values(issue_id=issue_id, reminder_type=reminder_type, last_sent_at=now)
        .on_conflict_do_nothing(index_elements=["issue_id", "reminder_type"])
    )
    if result.rowcount:
        return True
    if not repeat:
        return False
    result = db.execute(
        update(IssueReminder)
        .where(
            IssueReminder.issue_id == issue_id,
            IssueReminder.reminder_type == reminder_type,
            IssueReminder.last_sent_at <= now - timedelta(hours=24),
        )
        .values(last_sent_at=now)
    )
    return bool(result.rowcount)


def process_workflows_once() -> int:
    """Process due closures and alerts once; return the number of mails queued."""
    now = utcnow()
    notifications: list[tuple[dict, list[str], str, str]] = []
    with SessionLocal() as db:
        issues = list(
            db.scalars(
                select(Issue)
                .where(Issue.status.not_in(("closed",)))
                .order_by(Issue.id)
            ).unique()
        )
        admins = set(settings.admin_emails) | set(settings.issue_notification_emails)
        admins.update(db.scalars(select(User.email).where(User.role == "admin")))
        for issue in issues:
            recipients = set(admins)
            if issue.assigned_manager:
                recipients.add(issue.assigned_manager.email)
            default_routes = db.scalars(
                select(CategoryManagerRoute).where(
                    CategoryManagerRoute.department_id == issue.department_id,
                    CategoryManagerRoute.category == "*",
                ).order_by(CategoryManagerRoute.id)
            )
            recipients.update(
                route.manager.email for route in default_routes
                if route.manager.role == "manager" and route.manager.is_active
            )
            head = department_head(db, issue.department_id)
            if head:
                recipients.add(head.email)

            if settings.auto_close_enabled and issue.status == "resolved" and issue.resolved_at:
                close_at = issue.resolved_at + timedelta(hours=AUTO_CLOSE_AFTER_HOURS[issue.priority])
                if close_at <= now:
                    closed = db.execute(
                        update(Issue)
                        .where(
                            Issue.id == issue.id,
                            Issue.status == "resolved",
                            Issue.resolved_at == issue.resolved_at,
                            Issue.priority == issue.priority,
                        )
                        .values(status="closed", closed_at=now, updated_at=now)
                    )
                    if not closed.rowcount:
                        continue
                    issue.status = "closed"
                    issue.closed_at = now
                    issue.updated_at = now
                    db.add(
                        IssueAutomationEvent(
                            issue_id=issue.id,
                            event_type="auto_closed",
                            summary=f"Automatically closed after {AUTO_CLOSE_AFTER_HOURS[issue.priority]} hours at {issue.priority} priority.",
                        )
                    )
                    enqueue_issue_sync(db, issue)
                    recipients.add(issue.raised_by.email)
                    notifications.append(
                        (
                            {
                                "ref": issue.ticket_code,
                                "priority": issue.priority,
                                "status": issue.status,
                                "title": issue.title,
                            },
                            sorted(recipients),
                            "Ticket automatically closed",
                            f"The ticket was closed after its {AUTO_CLOSE_AFTER_HOURS[issue.priority]}-hour resolution grace period.",
                        )
                    )
                    continue

            if issue.status in {"resolved", "closed"}:
                continue

            if not settings.sla_targets_approved:
                continue

            targets = SLA_TARGETS_HOURS[issue.priority]
            elapsed = max(0.0, (now - issue.created_at).total_seconds() / 3600)
            response_elapsed = (
                max(0.0, (issue.first_response_at - issue.created_at).total_seconds() / 3600)
                if issue.first_response_at
                else elapsed
            )
            for kind, current, target, complete in (
                ("response", response_elapsed, targets["response"], issue.first_response_at is not None),
                ("resolution", elapsed, targets["resolution"], False),
            ):
                if complete:
                    continue
                if current >= target:
                    reminder_type = f"{kind}_breach"
                    if _claim_reminder(db, issue.id, reminder_type, now, repeat=True):
                        db.add(
                            IssueAutomationEvent(
                                issue_id=issue.id,
                                event_type=reminder_type,
                                summary=f"{kind.title()} SLA breached; reminder sent.",
                            )
                        )
                        enqueue_issue_sync(db, issue)
                        notifications.append(
                            (
                                {
                                    "ref": issue.ticket_code,
                                    "priority": issue.priority,
                                    "status": issue.status,
                                    "title": issue.title,
                                },
                                sorted(recipients),
                                f"{kind.title()} SLA overdue reminder",
                                f"The {kind} SLA target of {target} hours has been exceeded. This reminder repeats every 24 hours while overdue.",
                            )
                        )
                elif current >= target * 0.8:
                    reminder_type = f"{kind}_at_risk"
                    if _claim_reminder(db, issue.id, reminder_type, now, repeat=False):
                        db.add(
                            IssueAutomationEvent(
                                issue_id=issue.id,
                                event_type=reminder_type,
                                summary=f"{kind.title()} SLA reached 80% of its target; reminder sent.",
                            )
                        )
                        enqueue_issue_sync(db, issue)
                        notifications.append(
                            (
                                {
                                    "ref": issue.ticket_code,
                                    "priority": issue.priority,
                                    "status": issue.status,
                                    "title": issue.title,
                                },
                                sorted(recipients),
                                f"{kind.title()} SLA at risk",
                                f"The {kind} SLA is at least 80% of its {target}-hour target.",
                            )
                        )
        db.commit()

    for issue, recipients, subject, details in notifications:
        notifier.notify_workflow_event(issue, recipients, subject, details)
    return len(notifications)


async def run_workflow_worker() -> None:
    """Poll independently from Sheets so mail and closure never depend on sync."""
    while True:
        try:
            await asyncio.to_thread(process_workflows_once)
        except Exception:
            log.exception("Ticket workflow worker iteration failed")
        await asyncio.sleep(60)


async def run_notification_worker() -> None:
    """Deliver queued mail/chat promptly and retry without blocking workflow checks."""
    while True:
        try:
            await asyncio.to_thread(process_notification_jobs_once)
        except Exception:
            log.exception("Notification worker iteration failed")
        await asyncio.sleep(5)
