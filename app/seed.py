import hashlib
import os
import re

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import CATEGORIES, LEGACY_PROGRAMMES, ORGANIZATION_DEPARTMENTS, settings
from .models import CategoryManagerRoute, Department, LoginFailure, SupportCategory, User
from .passwords import hash_password

DEMO_USERS = [
    ("admin@example.org", "Admin", "admin", None),
    ("chris.tnsif@gmail.com", "Chris", "admin", None),
    ("manager@example.org", "Finance Department Handler", "manager", "Finance"),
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
    departments = {item.name: item for item in db.scalars(select(Department))}
    department_names = ("Finance", "Admin", "Procurement", "HR", "Facilities")
    if any(name not in departments for name in department_names):
        return
    accounts = (
        (os.getenv("LOCAL_TEST_ADMIN_EMAIL", "admin@example.org"), "System Admin", "admin", None, os.getenv("LOCAL_TEST_ADMIN_PASSWORD", "Admin1234567")),
        (os.getenv("LOCAL_TEST_EMPLOYEE_EMAIL", "employee.finance@example.org"), "Finance Test Employee", "employee", "Finance", os.getenv("LOCAL_TEST_EMPLOYEE_PASSWORD", "FinanceEmployee123")),
        (os.getenv("LOCAL_TEST_EMPLOYEE_2_EMAIL", "employee.admin@example.org"), "Admin Department Test Employee", "employee", "Admin", os.getenv("LOCAL_TEST_EMPLOYEE_2_PASSWORD", "EmployeeAdmin123")),
        (os.getenv("LOCAL_TEST_EMPLOYEE_3_EMAIL", "employee.procurement@example.org"), "Procurement Test Employee", "employee", "Procurement", os.getenv("LOCAL_TEST_EMPLOYEE_3_PASSWORD", "EmployeeProcure123")),
        (os.getenv("LOCAL_TEST_EMPLOYEE_4_EMAIL", "employee.hr@example.org"), "HR Test Employee", "employee", "HR", os.getenv("LOCAL_TEST_EMPLOYEE_4_PASSWORD", "EmployeeHR123456")),
        (os.getenv("LOCAL_TEST_EMPLOYEE_5_EMAIL", "employee.facilities@example.org"), "Facilities Test Employee", "employee", "Facilities", os.getenv("LOCAL_TEST_EMPLOYEE_5_PASSWORD", "EmployeeFacilities123")),
        (os.getenv("LOCAL_TEST_TICKET_ADMIN_EMAIL", "manager.test@example.org"), "Finance Ticket Admin", "manager", "Finance", os.getenv("LOCAL_TEST_TICKET_ADMIN_PASSWORD", "TicketAdmin123")),
        (os.getenv("LOCAL_TEST_TICKET_ADMIN_2_EMAIL", "ticket.admin.admin@example.org"), "Admin Department Ticket Admin", "manager", "Admin", os.getenv("LOCAL_TEST_TICKET_ADMIN_2_PASSWORD", "AdminDept123456")),
        (os.getenv("LOCAL_TEST_TICKET_ADMIN_3_EMAIL", "ticket.admin.procurement@example.org"), "Procurement Ticket Admin", "manager", "Procurement", os.getenv("LOCAL_TEST_TICKET_ADMIN_3_PASSWORD", "Procurement123")),
        (os.getenv("LOCAL_TEST_TICKET_ADMIN_4_EMAIL", "ticket.admin.hr@example.org"), "HR Ticket Admin", "manager", "HR", os.getenv("LOCAL_TEST_TICKET_ADMIN_4_PASSWORD", "HRAdmin123456")),
        (os.getenv("LOCAL_TEST_TICKET_ADMIN_5_EMAIL", "ticket.admin.facilities@example.org"), "Facilities Ticket Admin", "manager", "Facilities", os.getenv("LOCAL_TEST_TICKET_ADMIN_5_PASSWORD", "Facilities123")),
        (os.getenv("LOCAL_TEST_MANAGER_EMAIL", "supervisor.test@example.org"), "Finance Department Head", "supervisor", "Finance", os.getenv("LOCAL_TEST_MANAGER_PASSWORD", "Manager123456")),
        (os.getenv("LOCAL_TEST_DIRECTOR_EMAIL", "director.test@example.org"), "Test Director", "director", None, os.getenv("LOCAL_TEST_DIRECTOR_PASSWORD", "Director123456")),
    )
    users = {}
    for email, name, role, dept_name, password in accounts:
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
        is_employee_account = role in {"employee", "supervisor", "director"}
        user.employee_id = (f"TEST-E-{_slug(dept_name or role).upper()}-001" if is_employee_account else "")
        user.designation = (f"{dept_name} employee" if dept_name else role.title()) if is_employee_account else ""
        if role == "manager":
            user.manager_available = True
        if created or not user.password_hash:
            user.password_hash = hash_password(password)
        users[email] = user

    db.flush()
    for email, _, role, dept_name, _ in accounts:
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
        hashlib.sha256(f"{email}\0{host}".encode()).hexdigest()
        for email, _, _, _, _ in accounts
        for host in ("127.0.0.1", "::1")
    ]
    db.execute(delete(LoginFailure).where(LoginFailure.attempt_hash.in_(blocked_hashes)))
    db.commit()
