"""Durable outbound notification queue and Google Workspace delivery adapters."""
import json
import logging
import smtplib
import urllib.request
from email.message import EmailMessage

from .config import settings
from .db import SessionLocal
from .models import NotificationJob, utcnow

log = logging.getLogger("issuedesk.notifier")


def _enqueue(channel: str, payload: dict) -> None:
    try:
        with SessionLocal() as db:
            db.add(NotificationJob(channel=channel, payload=json.dumps(payload), next_attempt_at=utcnow()))
            db.commit()
    except Exception:
        log.exception("Could not enqueue outbound %s notification", channel)


def enqueue_in_transaction(db, channel: str, payload: dict) -> NotificationJob:
    """Add an outbound notification to the caller's transaction."""
    job = NotificationJob(channel=channel, payload=json.dumps(payload), next_attempt_at=utcnow())
    db.add(job)
    return job


def send_email(to: list[str], subject: str, body: str, cc: list[str] | None = None) -> None:
    to = sorted({address for address in to if address})
    cc = sorted({address for address in (cc or []) if address and address not in to})
    if not to:
        return
    if not settings.smtp_configured:
        log.info("Email notification skipped because SMTP is not configured.")
        return
    _enqueue("email", {"to": to, "cc": cc, "subject": subject, "body": body})


def deliver_email(payload: dict) -> None:
    """Deliver one claimed outbox message; exceptions are handled by the worker."""
    message = EmailMessage()
    message["From"] = settings.mail_sender
    message["To"] = ", ".join(payload["to"])
    if payload.get("cc"):
        message["Cc"] = ", ".join(payload["cc"])
    message["Subject"] = payload["subject"]
    message.set_content(payload["body"])
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
        if settings.smtp_starttls:
            server.starttls()
        if settings.smtp_user and settings.smtp_password:
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(message)


def send_password_reset_email(to: str, name: str, reset_url: str) -> None:
    """Send a reset link directly; do not persist bearer tokens in the outbox."""
    message = EmailMessage()
    message["From"] = settings.mail_sender
    message["To"] = to
    message["Subject"] = "Reset your TNS Help Desk password"
    message.set_content(
        f"Hello {name or 'there'},\n\n"
        "We received a request to reset your TNS Help Desk password. "
        "Use the one-time link below within 30 minutes:\n\n"
        f"{reset_url}\n\n"
        "If you did not request this, you can ignore this email.\n"
    )
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as server:
            if settings.smtp_starttls:
                server.starttls()
            if settings.smtp_user and settings.smtp_password:
                server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(message)
    except Exception:
        # Avoid logging the email body or token-bearing URL.
        log.error("Password reset email delivery failed.")


def post_chat_message(text: str) -> None:
    """Post to the Google Chat space behind GOOGLE_CHAT_WEBHOOK_URL, if set."""
    url = settings.google_chat_webhook
    if not url:
        return
    _enqueue("chat", {"text": text})


def deliver_chat(payload: dict) -> None:
    """Post one claimed chat notification; exceptions are handled by the worker."""
    url = settings.google_chat_webhook
    if not url:
        raise RuntimeError("Google Chat webhook is not configured.")
    request = urllib.request.Request(
        url,
        data=json.dumps({"text": payload["text"]}).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=UTF-8"},
        method="POST",
    )
    urllib.request.urlopen(request, timeout=10).close()


def _link() -> str:
    return f"\n\nOpen Issue Desk: {settings.app_url}/" if settings.app_url else ""


def notify_new_issue(issue: dict, admin_emails: list[str], department_head_emails: list[str] | None = None) -> None:
    subject = f"[{issue['ref']}] [{issue['priority'].title()}] New ticket from {issue['department']}: {issue['title']}"
    body = (
        f"{issue.get('employee_name') or issue['raised_by']} from {issue['department']} raised a new ticket.\n"
        f"Employee ID: {issue.get('employee_id') or 'Not provided'}\n"
        f"Designation: {issue.get('designation') or 'Not provided'}\n"
        f"Employee email: {issue.get('employee_email') or issue.get('raised_by_email', '')}\n\n"
        f"Ticket code: {issue['ref']}\n"
        f"Assigned {issue.get('assigned_manager_role_label') or 'Ticket Admin'}: {issue.get('assigned_manager') or 'Not assigned'}\n"
        f"Title: {issue['title']}\n"
        f"Ticket type: {'Service request' if issue.get('ticket_type') == 'service_request' else 'Incident'}\n"
        f"Problem category: {issue['category']}\n"
        f"Routing: {issue.get('routing_reason') or 'Awaiting Ticket Admin assignment'}\n"
        f"Urgency: {issue['priority']}\n\n"
        f"{issue['description']}"
        f"{_link()}"
    )
    send_email(admin_emails, subject, body, cc=department_head_emails)
    chat = (
        f"*New ticket {issue['ref']} from {issue['department']}* ({issue['priority']} urgency)\n"
        f"{issue['title']}\n"
        f"Raised by {issue.get('employee_name') or issue['raised_by']} ({issue.get('designation') or 'designation not provided'})."
    )
    if settings.app_url:
        chat += f"\n{settings.app_url}/"
    post_chat_message(chat)


def notify_status_change(issue: dict, recipients: str | list[str]) -> None:
    if isinstance(recipients, str):
        recipients = [recipients]
    subject = f"Issue status updated: {issue['status'].replace('_', ' ')}: {issue['title']}"
    body = f"The issue \"{issue['title']}\" was updated.\n\nStatus: {issue['status'].replace('_', ' ')}\n"
    if issue.get("assignee"):
        body += f"Assigned to: {issue['assignee']}\n"
    if issue.get("admin_note"):
        body += f"\nNote from the admin:\n{issue['admin_note']}\n"
    send_email(recipients, subject, body + _link())


def notify_ticket_received(issue: dict, email: str) -> None:
    send_email(
        [email],
        f"Ticket received: {issue['ref']}",
        f"We received your support request.\n\nTicket: {issue['ref']}\n"
        f"Priority: {issue['priority'].title()}\nStatus: {issue['status']}\n"
        f"Priority assessment: {issue.get('priority_reason', '')}{_link()}",
    )


def notify_priority_change(issue: dict, recipients: str | list[str]) -> None:
    if isinstance(recipients, str):
        recipients = [recipients]
    send_email(
        recipients,
        f"Priority updated for {issue['ref']}",
        f"The support team changed the priority of {issue['ref']} to "
        f"{issue['priority'].title()}.\nReason: {issue.get('priority_override_reason', '')}{_link()}",
    )


def notify_ticket_comment(
    issue: dict,
    author: str,
    comment: str,
    recipients: list[str],
    department_head_emails: list[str] | None = None,
) -> None:
    send_email(
        recipients,
        f"New comment on {issue['ref']}: {issue['title']}",
        f"{author} added a comment to ticket {issue['ref']}:\n\n{comment}{_link()}",
        cc=department_head_emails,
    )


def notify_access_request(request: dict, admin_emails: list[str]) -> None:
    role_name = {"admin": "System Admin", "manager": "Ticket Admin", "supervisor": "Manager", "employee": "Employee", "director": "Director"}.get(
        request["requested_role"], request["requested_role"]
    )
    send_email(
        admin_emails,
        f"Access request: {request['name']} ({role_name})",
        (
            f"{request['name']} ({request['email']}) requested {role_name} access.\n"
            + (
                f"Employee ID: {request.get('employee_id', '')}\nDesignation: {request.get('designation', '')}\n"
                if request["requested_role"] == "employee"
                else ""
            )
            + f"Department: {request['requested_department'] or 'Not applicable'}\n"
            + f"Message: {request['message'] or 'None'}{_link()}"
        ),
    )


def notify_access_decision(email: str, role: str, approved: bool) -> None:
    result = "approved" if approved else "declined"
    role_name = {"admin": "System Admin", "manager": "Ticket Admin", "supervisor": "Manager", "employee": "Employee", "director": "Director"}.get(role, role)
    body = (
        f"Your {role_name} access request has been {result}.\n"
        + ("You can now sign in to TNS Help Desk." if approved
           else "If you believe this was a mistake, contact your help desk administrator.")
        + _link()
    )
    send_email([email], f"TNS Help Desk access request {result}", body)


def notify_workflow_event(issue: dict, recipients: list[str], subject: str, details: str) -> None:
    send_email(
        recipients,
        f"[{issue['ref']}] {subject}: {issue['title']}",
        f"Ticket: {issue['ref']}\nPriority: {issue['priority'].title()}\n"
        f"Status: {issue['status'].replace('_', ' ').title()}\n\n{details}{_link()}",
    )
