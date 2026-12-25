import hashlib
import os
import re

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import CATEGORIES, LEGACY_PROGRAMMES, ORGANIZATION_DEPARTMENTS, settings
from .models import (
    CategoryManagerRoute,
    Department,
    LoginFailure,
    SupportCategory,
    User,
)
from .passwords import hash_password

DEMO_USERS = [
    ("admin@example.org", "Admin", "admin", None),
    ("chris.tnsif@gmail.com", "Chris", "admin", None),
    ("manager@example.org", "Finance Ticket Admin", "manager", "Finance"),
    ("employee@example.org", "Organization Employee", "employee", "Finance"),
]


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _local_test_department_from_email(email: str, fallback: str | None) -> str | None:
    """Infer a department tag from local test addresses like employee.hr@domain."""
    local_part = email.partition("@")[0].casefold()
    department_tags = {
        "admin": "Admin",
        "finance": "Finance",
        "procurement": "Procurement",
        "hr": "HR",
        "facilities": "Facilities",
    }
    tag = local_part.rsplit(".", 1)[-1]
    return department_tags.get(tag, fallback)


def seed(db: Session) -> None:
    """Create organization departments/categories and optional local demo roles."""
    category_names = {name.casefold() for name in db.scalars(select(SupportCategory.name))}
    for name in CATEGORIES:
        if name.casefold() not in category_names:
            db.add(SupportCategory(name=name))
    existing = set(db.scalars(select(Department.name)))
    for name in ORGANIZATION_DEPARTMENTS:
        if name not in existing:
            db.add(Department(name=name, is_programme=True))
        else:
            department = db.scalar(select(Department).where(Department.name == name))
            if department:
                department.is_programme = True
    for old_name in LEGACY_PROGRAMMES:
        old_department = db.scalar(select(Department).where(Department.name == old_name))
        if old_department:
            old_department.is_programme = False
    db.commit()

    if settings.seed_local_test_accounts:
        _seed_local_test_accounts(db)

    if not settings.seed_demo:
        return

    departments = {d.name: d for d in db.scalars(select(Department))}
    for email, name, role, dept_name in DEMO_USERS:
        user = db.scalar(select(User).where(User.email == email))
        department_id = departments[dept_name].id if dept_name else None
        profile_department = dept_name or role
        department_slug = _slug(profile_department).upper()[:12]
        demo_employee_id = (
            f"EID-{department_slug}-{hashlib.sha256(email.casefold().encode('utf-8')).hexdigest()[:6].upper()}"
        )
        legacy_demo_employee_id = f"EID-{_slug(profile_department).upper()}-001"
        demo_designations = {
            "employee": "Employee",
            "manager": f"{dept_name} Ticket Admin",
            "supervisor": f"{dept_name} Manager",
            "director": "Organization Director",
            "admin": "System Administrator",
        }
        demo_designation = demo_designations[role]
        if user is None:
            user = User(
                email=email,
                name=name,
                employee_id=demo_employee_id,
                designation=demo_designation,
                role=role,
                department_id=department_id,
            )
            db.add(user)
        else:
            if user.role == "member" and role != "admin":
                user.role = role
            if dept_name and user.department_id is None:
                user.department_id = department_id
            if not user.employee_id or user.employee_id == legacy_demo_employee_id:
                user.employee_id = demo_employee_id
            if not user.designation or user.designation == f"{dept_name} staff":
                user.designation = demo_designation
    db.flush()

    db.commit()


def _seed_local_test_accounts(db: Session) -> None:
    """Make local testing logins available in whichever DB the launcher uses."""
    departments = {item.name: item for item in db.scalars(select(Department))}
    department_names = ("Finance", "Admin", "Procurement", "HR", "Facilities")
    if any(name not in departments for name in department_names):
        return
    accounts = (
        (
            "LOCAL_TEST_EMPLOYEE_EMAIL", "employee.finance@example.org",
            "Finance Test Employee", "employee", "Finance",
            "LOCAL_TEST_EMPLOYEE_PASSWORD", "TNS-E-001",
        ),
        (
            "LOCAL_TEST_EMPLOYEE_2_EMAIL", "employee.admin@example.org",
            "Admin Department Test Employee", "employee", "Admin",
            "LOCAL_TEST_EMPLOYEE_2_PASSWORD", "TNS-E-002",
        ),
        (
            "LOCAL_TEST_EMPLOYEE_3_EMAIL", "employee.procurement@example.org",
            "Procurement Test Employee", "employee", "Procurement",
            "LOCAL_TEST_EMPLOYEE_3_PASSWORD", "TNS-E-003",
        ),
        (
            "LOCAL_TEST_EMPLOYEE_4_EMAIL", "employee.hr@example.org",
            "HR Test Employee", "employee", "HR",
            "LOCAL_TEST_EMPLOYEE_4_PASSWORD", "TNS-E-004",
        ),
        (
            "LOCAL_TEST_EMPLOYEE_5_EMAIL", "employee.facilities@example.org",
            "Facilities Test Employee", "employee", "Facilities",
            "LOCAL_TEST_EMPLOYEE_5_PASSWORD", "TNS-E-005",
        ),
        (
            "LOCAL_TEST_TICKET_ADMIN_EMAIL", "manager.test@example.org",
            "Finance Ticket Admin", "manager", "Finance",
            "LOCAL_TEST_TICKET_ADMIN_PASSWORD", "TNS-TA-001",
        ),
        (
            "LOCAL_TEST_TICKET_ADMIN_2_EMAIL", "ticket.admin.admin@example.org",
            "Admin Department Ticket Admin", "manager", "Admin",
            "LOCAL_TEST_TICKET_ADMIN_2_PASSWORD", "TNS-TA-002",
        ),
        (
            "LOCAL_TEST_TICKET_ADMIN_3_EMAIL", "ticket.admin.procurement@example.org",
            "Procurement Ticket Admin", "manager", "Procurement",
            "LOCAL_TEST_TICKET_ADMIN_3_PASSWORD", "TNS-TA-003",
        ),
        (
            "LOCAL_TEST_MANAGER_EMAIL", "supervisor.test@example.org",
            "Finance Manager", "supervisor", "Finance",
            "LOCAL_TEST_MANAGER_PASSWORD", "TNS-MGR-001",
        ),
        (
            "LOCAL_TEST_HEAD_ADMIN_EMAIL", "supervisor.admin@example.org",
            "Admin Manager", "supervisor", "Admin",
            "LOCAL_TEST_HEAD_ADMIN_PASSWORD", "TNS-MGR-002",
        ),
        (
            "LOCAL_TEST_HEAD_PROCUREMENT_EMAIL", "supervisor.procurement@example.org",
            "Procurement Manager", "supervisor", "Procurement",
            "LOCAL_TEST_HEAD_PROCUREMENT_PASSWORD", "TNS-MGR-003",
        ),
        (
            "LOCAL_TEST_ADMIN_EMAIL", "admin@example.org", "System Admin",
            "admin", "Admin", "LOCAL_TEST_ADMIN_PASSWORD", "TNS-SA-001",
        ),
        (
            "LOCAL_TEST_DIRECTOR_EMAIL", "director.test@example.org",
            "Test Director 1", "director", "Admin",
            "LOCAL_TEST_DIRECTOR_PASSWORD", "TNS-DIR-001",
        ),
        (
            "LOCAL_TEST_DIRECTOR_2_EMAIL", "director.2@example.org",
            "Test Director 2", "director", "Finance",
            "LOCAL_TEST_DIRECTOR_2_PASSWORD", "TNS-DIR-002",
        ),
    )
    # Disable accounts from the previous larger local seed set while preserving
    # their users and ticket history in an existing development database.
    retired_emails = (
        "ticket.admin.hr@example.org", "ticket.admin.facilities@example.org",
        "supervisor.hr@example.org", "supervisor.facilities@example.org",
        "admin.monitor2@example.org", "admin.monitor3@example.org", "admin.monitor4@example.org",
        "director.3@example.org",
    )
    retired_users = list(db.scalars(select(User).where(User.email.in_(retired_emails))))
    retired_ids = [user.id for user in retired_users]
    for user in retired_users:
        user.is_active = False
        user.manager_available = False
    if retired_ids:
        db.execute(delete(CategoryManagerRoute).where(CategoryManagerRoute.manager_id.in_(retired_ids)))
    users = {}
    for email_key, default_email, name, role, dept_name, password_key, employee_id in accounts:
        email = os.getenv(email_key, default_email)
        if role == "employee":
            dept_name = _local_test_department_from_email(email, dept_name)
        department = db.scalar(select(Department).where(Department.name == dept_name)) if dept_name else None
        user = db.scalar(select(User).where(User.email == email))
        created = user is None
        if user is None:
            user = User(email=email, name=name)
            db.add(user)
        user.name = name
        user.role = role
        user.is_active = True
        user.department_id = department.id if department else None
        user.employee_id = employee_id
        role_designations = {
            "employee": "Employee",
            "supervisor": f"{dept_name} Manager",
            "director": "Organization Director",
            "admin": "System Administrator",
            "manager": f"{dept_name} Ticket Admin",
        }
        user.designation = role_designations.get(role, role.title())
        if role == "manager":
            user.manager_available = True
        if created or not user.password_hash:
            password = os.getenv(password_key, "").strip()
            if not password:
                raise RuntimeError(
                    f"{password_key} must be set in the local environment to create this test account."
                )
            user.password_hash = hash_password(password)
        users[email] = user

    db.flush()
    for email_key, default_email, _, role, dept_name, _, _ in accounts:
        email = os.getenv(email_key, default_email)
        if role != "manager" or not dept_name:
            continue
        department = departments[dept_name]
        routes = list(db.scalars(select(CategoryManagerRoute).where(
            CategoryManagerRoute.department_id == department.id,
            CategoryManagerRoute.category == "*",
        ).order_by(CategoryManagerRoute.id)))
        route = next((item for item in routes if item.manager_id == users[email].id), None)
        if route is None:
            route = CategoryManagerRoute(department_id=department.id, category="*", manager_id=users[email].id)
            db.add(route)
        for extra in routes:
            if extra is not route:
                db.delete(extra)

    blocked_hashes = [
        hashlib.sha256(f"{os.getenv(email_key, default_email)}\0{host}".encode()).hexdigest()
        for email_key, default_email, _, _, _, _, _ in accounts
        for host in ("127.0.0.1", "::1")
    ]
    db.execute(delete(LoginFailure).where(LoginFailure.attempt_hash.in_(blocked_hashes)))
    db.commit()
