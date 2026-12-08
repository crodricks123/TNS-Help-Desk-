from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Index, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    """Naive UTC timestamp, stored the same way on SQLite and PostgreSQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def generate_ticket_code() -> str:
    return f"ISD-{uuid4().hex[:12].upper()}"


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    is_programme: Mapped[bool] = mapped_column(default=True, nullable=False)


class SupportCategory(Base):
    """Admin-managed ticket category; ticket rows retain the selected name as a snapshot."""

    __tablename__ = "support_categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(40), unique=True)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    employee_id: Mapped[str] = mapped_column(String(50), default="")
    designation: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(20), default="employee")  # manager=department handler; supervisor=department head
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    manager_available: Mapped[bool] = mapped_column(default=True, nullable=False)
    manager_capacity: Mapped[int] = mapped_column(default=10, nullable=False)
    manager_skills: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    department: Mapped[Department | None] = relationship(lazy="joined")


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_user_expiry", "user_id", "expires_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    __table_args__ = (Index("ix_password_reset_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LoginFailure(Base):
    __tablename__ = "login_failures"
    __table_args__ = (Index("ix_login_failures_attempt_created", "attempt_hash", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_hash: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class AccessRequest(Base):
    __tablename__ = "access_requests"
    __table_args__ = (Index("ix_access_requests_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), index=True)
    employee_id: Mapped[str] = mapped_column(String(50), default="")
    designation: Mapped[str] = mapped_column(String(120), default="")
    requested_role: Mapped[str] = mapped_column(String(10))
    requested_department: Mapped[str] = mapped_column(String(80), default="")
    message: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(12), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Issue(Base):
    __tablename__ = "issues"
    __table_args__ = (
        Index("ix_issues_dept_status", "department_id", "status"),
        Index("ix_issues_manager_status", "assigned_manager_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_code: Mapped[str] = mapped_column(String(16), unique=True, index=True, default=generate_ticket_code)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    ticket_type: Mapped[str] = mapped_column(String(20), default="incident")
    category: Mapped[str] = mapped_column(String(40))
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    priority_reported: Mapped[str] = mapped_column(String(10), default="normal")
    priority_reason: Mapped[str] = mapped_column(Text, default="")
    priority_override_reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="new", index=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    raised_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    requester_employee_id: Mapped[str] = mapped_column(String(50), default="")
    requester_name: Mapped[str] = mapped_column(String(120), default="")
    requester_designation: Mapped[str] = mapped_column(String(120), default="")
    requester_email: Mapped[str] = mapped_column(String(254), default="")
    assigned_manager_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    routing_reason: Mapped[str] = mapped_column(String(500), default="")
    assignee: Mapped[str] = mapped_column(String(120), default="")
    admin_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    department: Mapped[Department] = relationship(lazy="joined")
    raised_by: Mapped[User] = relationship(foreign_keys=[raised_by_id], lazy="joined")
    assigned_manager: Mapped[User | None] = relationship(foreign_keys=[assigned_manager_id], lazy="joined")
    updates: Mapped[list["IssueUpdate"]] = relationship(
        back_populates="issue", order_by="IssueUpdate.id", lazy="selectin"
    )
    comments: Mapped[list["IssueComment"]] = relationship(
        back_populates="issue",
        order_by=lambda: (IssueComment.created_at, IssueComment.id),
        lazy="select",
    )
    attachments: Mapped[list["IssueAttachment"]] = relationship(
        back_populates="issue", order_by="IssueAttachment.id", lazy="selectin"
    )
    automation_events: Mapped[list["IssueAutomationEvent"]] = relationship(
        back_populates="issue",
        order_by="IssueAutomationEvent.id",
        lazy="select",
    )


class IssueUpdate(Base):
    """One row per admin change, so the history of every issue is kept."""

    __tablename__ = "issue_updates"

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), index=True)
    changed_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    summary: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    issue: Mapped[Issue] = relationship(back_populates="updates")
    changed_by: Mapped[User] = relationship(lazy="joined")


class IssueComment(Base):
    """Append-only conversation entries on a ticket."""

    __tablename__ = "issue_comments"
    __table_args__ = (Index("ix_issue_comments_ticket_created", "issue_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"))
    author_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    is_internal: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    issue: Mapped[Issue] = relationship(back_populates="comments")
    author: Mapped[User] = relationship(lazy="joined")


class IssueAttachment(Base):
    """Private ticket file stored in the authoritative database."""

    __tablename__ = "issue_attachments"
    __table_args__ = (Index("ix_issue_attachments_ticket", "issue_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), index=True)
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    filename: Mapped[str] = mapped_column(String(180))
    size_bytes: Mapped[int] = mapped_column()
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    issue: Mapped[Issue] = relationship(back_populates="attachments")
    uploaded_by: Mapped[User] = relationship(lazy="joined")


class IssueAutomationEvent(Base):
    __tablename__ = "issue_automation_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    summary: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    issue: Mapped[Issue] = relationship(back_populates="automation_events")


class IssueReminder(Base):
    __tablename__ = "issue_reminders"
    __table_args__ = (
        UniqueConstraint("issue_id", "reminder_type", name="uq_issue_reminder_type"),
        Index("ix_issue_reminders_last_sent", "last_sent_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), index=True)
    reminder_type: Mapped[str] = mapped_column(String(40))
    last_sent_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CategoryManagerRoute(Base):
    __tablename__ = "category_manager_routes"
    __table_args__ = (Index(
        "uq_route_department_category_manager",
        "department_id", "category", "manager_id", unique=True,
    ),)

    id: Mapped[int] = mapped_column(primary_key=True)
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"), index=True)
    category: Mapped[str] = mapped_column(String(40), default="*")
    manager_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)

    department: Mapped[Department] = relationship(lazy="joined")
    manager: Mapped[User] = relationship(lazy="joined")


class CategoryAgentRoute(Base):
    """Legacy category candidates; the resolver filters them to the affected department."""

    __tablename__ = "category_agent_routes"
    __table_args__ = (UniqueConstraint("category", "manager_id", name="uq_category_agent_route"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(40), index=True)
    manager_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    manager: Mapped[User] = relationship(lazy="joined")


class SheetSyncJob(Base):
    """Transactional outbox job for one ticket in one reporting worksheet."""

    __tablename__ = "sheet_sync_jobs"
    __table_args__ = (
        UniqueConstraint("issue_id", "target_sheet", name="uq_sheet_sync_issue_target"),
        Index("ix_sheet_sync_ready", "status", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id"), index=True)
    target_sheet: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    version: Mapped[int] = mapped_column(default=1)
    synced_version: Mapped[int] = mapped_column(default=0)
    attempt_count: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    issue: Mapped[Issue] = relationship()


class SheetSyncAttempt(Base):
    """Durable sync log entry; copied to Google Sheets when the API is available."""

    __tablename__ = "sheet_sync_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    sync_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("sheet_sync_jobs.id"), index=True)
    ticket_code: Mapped[str] = mapped_column(String(16))
    programme: Mapped[str] = mapped_column(String(80))
    operation: Mapped[str] = mapped_column(String(16), default="UPSERT")
    target_sheet: Mapped[str] = mapped_column(String(80))
    attempt_number: Mapped[int] = mapped_column()
    attempted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    error_message: Mapped[str] = mapped_column(Text, default="")
    sheet_logged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)

    job: Mapped[SheetSyncJob] = relationship()


class NotificationJob(Base):
    """Durable outbound email/chat message with bounded retries and lease."""

    __tablename__ = "notification_jobs"
    __table_args__ = (Index("ix_notification_jobs_ready", "status", "next_attempt_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    channel: Mapped[str] = mapped_column(String(12))
    payload: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class UserNotification(Base):
    """Unread in-app notification, linked to a ticket the user may access."""

    __tablename__ = "user_notifications"
    __table_args__ = (Index("ix_user_notifications_user_read_created", "user_id", "read_at", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditEvent(Base):
    """Append-only record for changes to access, ownership and configuration."""

    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_created", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_email: Mapped[str] = mapped_column(String(254), default="")
    action: Mapped[str] = mapped_column(String(80))
    object_type: Mapped[str] = mapped_column(String(40))
    object_id: Mapped[str] = mapped_column(String(80))
    details: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RuntimeSetting(Base):
    """Small set of database-backed settings shared by all web workers."""

    __tablename__ = "runtime_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(120), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
