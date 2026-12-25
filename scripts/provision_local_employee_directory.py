"""Provision local test accounts and an employee-directory view.

Run from the repository root with the project's virtual environment. This is
for local testing only; never point it at a production database.
"""

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import inspect, text

from app import models  # noqa: F401 - registers ORM tables
from app.config import settings
from app.db import Base, SessionLocal, engine, migrate_schema
from app.models import User
from app.passwords import hash_password
from app.seed import seed


def local_test_passwords() -> list[tuple[str, str]]:
    """Return explicitly configured local passwords for active test users."""
    pairs = [
        ("LOCAL_TEST_ADMIN_EMAIL", "admin@example.org", "LOCAL_TEST_ADMIN_PASSWORD"),
        ("LOCAL_TEST_EMPLOYEE_EMAIL", "employee.finance@example.org", "LOCAL_TEST_EMPLOYEE_PASSWORD"),
        ("LOCAL_TEST_EMPLOYEE_2_EMAIL", "employee.admin@example.org", "LOCAL_TEST_EMPLOYEE_2_PASSWORD"),
        ("LOCAL_TEST_EMPLOYEE_3_EMAIL", "employee.procurement@example.org", "LOCAL_TEST_EMPLOYEE_3_PASSWORD"),
        ("LOCAL_TEST_EMPLOYEE_4_EMAIL", "employee.hr@example.org", "LOCAL_TEST_EMPLOYEE_4_PASSWORD"),
        ("LOCAL_TEST_EMPLOYEE_5_EMAIL", "employee.facilities@example.org", "LOCAL_TEST_EMPLOYEE_5_PASSWORD"),
        ("LOCAL_TEST_TICKET_ADMIN_EMAIL", "manager.test@example.org", "LOCAL_TEST_TICKET_ADMIN_PASSWORD"),
        ("LOCAL_TEST_TICKET_ADMIN_2_EMAIL", "ticket.admin.admin@example.org", "LOCAL_TEST_TICKET_ADMIN_2_PASSWORD"),
        ("LOCAL_TEST_TICKET_ADMIN_3_EMAIL", "ticket.admin.procurement@example.org", "LOCAL_TEST_TICKET_ADMIN_3_PASSWORD"),
        ("LOCAL_TEST_MANAGER_EMAIL", "supervisor.test@example.org", "LOCAL_TEST_MANAGER_PASSWORD"),
        ("LOCAL_TEST_HEAD_ADMIN_EMAIL", "supervisor.admin@example.org", "LOCAL_TEST_HEAD_ADMIN_PASSWORD"),
        ("LOCAL_TEST_HEAD_PROCUREMENT_EMAIL", "supervisor.procurement@example.org", "LOCAL_TEST_HEAD_PROCUREMENT_PASSWORD"),
        ("LOCAL_TEST_DIRECTOR_EMAIL", "director.test@example.org", "LOCAL_TEST_DIRECTOR_PASSWORD"),
        ("LOCAL_TEST_DIRECTOR_2_EMAIL", "director.2@example.org", "LOCAL_TEST_DIRECTOR_2_PASSWORD"),
    ]
    missing = [password_key for _, _, password_key in pairs if not os.getenv(password_key, "").strip()]
    if missing:
        raise RuntimeError(
            "Set these local password variables before resetting test accounts: "
            + ", ".join(missing)
        )
    return [
        (os.getenv(email_key, email_default), os.environ[password_key].strip())
        for email_key, email_default, password_key in pairs
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reset-test-passwords",
        action="store_true",
        help="Reset local test-account passwords to values configured in your untracked .env file.",
    )
    args = parser.parse_args()
    settings.seed_local_test_accounts = True
    Base.metadata.create_all(engine)
    migrate_schema()
    with SessionLocal() as db:
        seed(db)
        if args.reset_test_passwords:
            for email, password in local_test_passwords():
                user = db.query(User).filter(User.email == email).one_or_none()
                if user is not None:
                    user.password_hash = hash_password(password)
            db.commit()

    if "employee_directory" not in inspect(engine).get_view_names():
        with engine.begin() as connection:
            connection.execute(text("""
                CREATE VIEW employee_directory AS
                SELECT
                    u.employee_id,
                    u.name AS employee_name,
                    COALESCE(d.name, 'Organization-wide') AS employee_department,
                    u.designation AS employee_designation,
                    u.email,
                    u.role
                FROM users AS u
                LEFT JOIN departments AS d ON d.id = u.department_id
                WHERE u.employee_id <> ''
            """))

    print("Local test accounts are provisioned and employee_directory is ready.")
    print("Requested roles: 5 employees, 5 department heads, 4 admins, 3 directors.")
    print("Five department handler test accounts are also provisioned for ticket assignment.")
    print("Directory query: SELECT * FROM employee_directory ORDER BY employee_department, employee_name;")


if __name__ == "__main__":
    main()
