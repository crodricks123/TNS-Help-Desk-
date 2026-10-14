from uuid import uuid4

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import ORGANIZATION_DEPARTMENTS, LEGACY_PROGRAMMES, settings

_is_sqlite = settings.database_url.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _is_sqlite else {}
_pool_options = {} if _is_sqlite else {
    "pool_size": settings.db_pool_size,
    "max_overflow": settings.db_max_overflow,
    "pool_timeout": 30,
}

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args=_connect_args,
    **_pool_options,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def migrate_schema() -> None:
    """Add ticket routing/code fields and normalize legacy data."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "users" in tables:
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        if "password_hash" not in user_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)"))
        role_column = next((column for column in inspector.get_columns("users") if column["name"] == "role"), None)
        if role_column and engine.dialect.name == "postgresql" and getattr(role_column["type"], "length", None) == 10:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE users ALTER COLUMN role TYPE VARCHAR(20)"))
    if "issues" not in tables:
        return

    columns = {column["name"] for column in inspector.get_columns("issues")}
    with engine.begin() as connection:
        if "departments" in tables:
            programme_columns = {column["name"] for column in inspector.get_columns("departments")}
            if "is_programme" not in programme_columns:
                connection.execute(text("ALTER TABLE departments ADD COLUMN is_programme BOOLEAN NOT NULL DEFAULT FALSE"))
            values = {f"department_{index}": name for index, name in enumerate(ORGANIZATION_DEPARTMENTS)}
            placeholders = ", ".join(f":{key}" for key in values)
            connection.execute(
                text(f"UPDATE departments SET is_programme = TRUE WHERE name IN ({placeholders})"),
                values,
            )
            legacy_values = {f"legacy_{index}": name for index, name in enumerate(LEGACY_PROGRAMMES)}
            legacy_placeholders = ", ".join(f":{key}" for key in legacy_values)
            connection.execute(
                text(f"UPDATE departments SET is_programme = FALSE WHERE name IN ({legacy_placeholders})"),
                legacy_values,
            )
        if "ticket_code" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN ticket_code VARCHAR(16)"))
        if "ticket_type" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN ticket_type VARCHAR(20) NOT NULL DEFAULT 'incident'"))
        if "assigned_manager_id" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN assigned_manager_id INTEGER REFERENCES users(id)"))
        if "first_response_at" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN first_response_at TIMESTAMP"))
        if "resolved_at" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN resolved_at TIMESTAMP"))
        if "closed_at" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN closed_at TIMESTAMP"))
        if "priority_reported" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN priority_reported VARCHAR(10) DEFAULT 'normal'"))
            connection.execute(text("UPDATE issues SET priority_reported = priority"))
        if "priority_reason" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN priority_reason TEXT DEFAULT ''"))
        if "priority_override_reason" not in columns:
            connection.execute(text("ALTER TABLE issues ADD COLUMN priority_override_reason TEXT DEFAULT ''"))
        for name, sql_type in (
            ("requester_employee_id", "VARCHAR(50) DEFAULT ''"),
            ("requester_name", "VARCHAR(120) DEFAULT ''"),
            ("requester_designation", "VARCHAR(120) DEFAULT ''"),
            ("requester_email", "VARCHAR(254) DEFAULT ''"),
            ("routing_reason", "VARCHAR(500) DEFAULT ''"),
        ):
            if name not in columns:
                connection.execute(text(f"ALTER TABLE issues ADD COLUMN {name} {sql_type}"))

        if "users" in tables:
            user_columns = {column["name"] for column in inspector.get_columns("users")}
            if "employee_id" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN employee_id VARCHAR(50) DEFAULT ''"))
            if "designation" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN designation VARCHAR(120) DEFAULT ''"))
            if "is_active" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT TRUE"))
            if "manager_available" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN manager_available BOOLEAN NOT NULL DEFAULT TRUE"))
            if "manager_capacity" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN manager_capacity INTEGER NOT NULL DEFAULT 10"))
            if "manager_skills" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN manager_skills TEXT DEFAULT ''"))
        if "access_requests" in tables:
            request_columns = {column["name"] for column in inspector.get_columns("access_requests")}
            if "employee_id" not in request_columns:
                connection.execute(text("ALTER TABLE access_requests ADD COLUMN employee_id VARCHAR(50) DEFAULT ''"))
            if "designation" not in request_columns:
                connection.execute(text("ALTER TABLE access_requests ADD COLUMN designation VARCHAR(120) DEFAULT ''"))

        if "issue_comments" in tables:
            comment_columns = {column["name"] for column in inspector.get_columns("issue_comments")}
            if "is_internal" not in comment_columns:
                connection.execute(text("ALTER TABLE issue_comments ADD COLUMN is_internal BOOLEAN NOT NULL DEFAULT FALSE"))

        if "category_manager_routes" in tables:
            # Each programme/category can have several eligible managers.
            connection.execute(text("DROP INDEX IF EXISTS uq_route_department_category"))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_route_department_category_manager "
                "ON category_manager_routes (department_id, category, manager_id)"
            ))

        missing_codes = connection.execute(
            text("SELECT id FROM issues WHERE ticket_code IS NULL OR ticket_code = ''")
        ).scalars()
        for issue_id in missing_codes:
            connection.execute(
                text("UPDATE issues SET ticket_code = :code WHERE id = :issue_id"),
                {"code": f"ISD-{uuid4().hex[:12].upper()}", "issue_id": issue_id},
            )
        connection.execute(
            text(
                "UPDATE issues SET assigned_manager_id = ("
                "SELECT MIN(manager_id) FROM category_manager_routes "
                "WHERE category_manager_routes.department_id = issues.department_id "
                "AND category_manager_routes.category = issues.category"
                ") WHERE assigned_manager_id IS NULL AND EXISTS ("
                "SELECT 1 FROM category_manager_routes "
                "WHERE category_manager_routes.department_id = issues.department_id "
                "AND category_manager_routes.category = issues.category)"
            )
        )
        connection.execute(
            text(
                "UPDATE issues SET assigned_manager_id = ("
                "SELECT MIN(manager_id) FROM category_manager_routes "
                "WHERE category_manager_routes.department_id = issues.department_id "
                "AND category_manager_routes.category = '*'"
                ") WHERE assigned_manager_id IS NULL AND EXISTS ("
                "SELECT 1 FROM category_manager_routes "
                "WHERE category_manager_routes.department_id = issues.department_id "
                "AND category_manager_routes.category = '*'"
                ")"
            )
        )
        connection.execute(text("UPDATE users SET role = 'employee' WHERE role = 'member'"))
        # Normalize an alternate legacy label to the current Ticket Admin role.
        connection.execute(text("UPDATE users SET role = 'manager' WHERE role = 'ticket_admin'"))
        connection.execute(
            text(
                "UPDATE issues SET requester_name = (SELECT name FROM users WHERE users.id = issues.raised_by_id) "
                "WHERE requester_name = '' OR requester_name IS NULL"
            )
        )
        connection.execute(
            text(
                "UPDATE issues SET requester_email = (SELECT email FROM users WHERE users.id = issues.raised_by_id) "
                "WHERE requester_email = '' OR requester_email IS NULL"
            )
        )
        connection.execute(
            text(
                "UPDATE issues SET first_response_at = updated_at "
                "WHERE first_response_at IS NULL AND status != 'new'"
            )
        )
        connection.execute(
            text("UPDATE issues SET resolved_at = updated_at WHERE resolved_at IS NULL AND status = 'resolved'")
        )
        connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_issues_ticket_code ON issues (ticket_code)"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
