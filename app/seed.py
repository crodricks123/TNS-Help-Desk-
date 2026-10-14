import hashlib
import re

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import CATEGORIES, LEGACY_PROGRAMMES, ORGANIZATION_DEPARTMENTS, settings
from .models import CategoryManagerRoute, Department, LoginFailure, SupportCategory, User
from .passwords import hash_password, verify_password

DEMO_USERS = [
    ("admin@example.org", "Admin", "admin", None),
    ("chris.tnsif@gmail.com", "Chris", "admin", None),
    ("manager@example.org", "Ticket Admin", "manager", None),
    ("employee@example.org", "Organization Employee", "employee", "Finance"),
]


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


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
        demo_employee_id = f"EID-{_slug(dept_name).upper()}-001" if role == "employee" and dept_name else ""
        if user is None:
            db.add(User(
                email=email,
                name=name,
                employee_id=demo_employee_id,
                designation=f"{dept_name} staff" if role == "employee" and dept_name else "",
                role=role,
                department_id=department_id,
            ))
        else:
            if user.role == "member" and role != "admin":
                user.role = role
            if dept_name and user.department_id is None:
                user.department_id = department_id
            if role == "employee":
                user.employee_id = user.employee_id or demo_employee_id
                user.designation = user.designation or f"{dept_name} staff"
    db.flush()

    db.commit()


def _seed_local_test_accounts(db: Session) -> None:
    """Make local testing logins available in whichever DB the launcher uses."""
    department = db.scalar(select(Department).where(Department.name == "Finance"))
    if department is None:
        department = db.scalar(select(Department).where(Department.is_programme.is_(True)))
    if department is None:
        return

    accounts = (
        ("admin@example.org", "Admin", "admin", "Admin1234567"),
        ("employee.test@example.org", "Test Employee", "employee", "Employee123456"),
        ("manager.test@example.org", "Test Ticket Admin", "manager", "TicketAdmin123"),
        ("supervisor.test@example.org", "Test Manager", "supervisor", "Manager123456"),
        ("director.test@example.org", "Test Director", "director", "Director123456"),
    )
    users = {}
    for email, name, role, password in accounts:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, name=name)
            db.add(user)
        user.name = name
        user.role = role
        user.is_active = True
        user.department_id = None if role == "admin" else department.id
        user.employee_id = "TEST-E-001" if role == "employee" else ""
        user.designation = "Test Employee" if role == "employee" else ""
        if role == "manager":
            user.manager_available = True
        if not verify_password(password, user.password_hash):
            user.password_hash = hash_password(password)
        users[email] = user

    db.flush()
    route = db.scalar(select(CategoryManagerRoute).where(
        CategoryManagerRoute.department_id == department.id,
        CategoryManagerRoute.category == "*",
    ))
    if route is None:
        db.add(CategoryManagerRoute(
            department_id=department.id,
            category="*",
            manager_id=users["manager.test@example.org"].id,
        ))
    else:
        route.manager_id = users["manager.test@example.org"].id

    blocked_hashes = [
        hashlib.sha256(f"{email}\0{host}".encode()).hexdigest()
        for email, _, _, _ in accounts
        for host in ("127.0.0.1", "::1")
    ]
    db.execute(delete(LoginFailure).where(LoginFailure.attempt_hash.in_(blocked_hashes)))
    db.commit()
