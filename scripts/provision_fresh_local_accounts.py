"""Create one-time generated local logins for all five access roles.

Run this only against an empty local SQLite database. Generated passwords are
printed once and are never written to the project or database in plaintext.
"""

from __future__ import annotations

import os
import secrets
import string
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
os.chdir(PROJECT_ROOT)
os.environ.setdefault("DATABASE_URL", "sqlite:///./issuedesk-fresh.db")
os.environ["AUTH_MODE"] = "password"
os.environ["SEED_DEMO"] = "0"
os.environ["SEED_LOCAL_TEST_ACCOUNTS"] = "0"
os.environ["RUN_BACKGROUND_WORKERS"] = "0"
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import select

from app.config import settings
from app.db import Base, SessionLocal, engine, migrate_schema
from app.models import CategoryManagerRoute, Department, User
from app.passwords import hash_password
from app.seed import seed


def new_password() -> str:
    alphabet = string.ascii_letters + string.digits
    characters = [
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.digits),
    ]
    characters.extend(secrets.choice(alphabet) for _ in range(21))
    secrets.SystemRandom().shuffle(characters)
    return "".join(characters)


def main() -> None:
    if not settings.database_url.lower().startswith("sqlite:"):
        raise SystemExit("Refusing to provision local accounts into a non-SQLite database.")

    configured_database = engine.url.database
    if not configured_database or configured_database == ":memory:":
        raise SystemExit("Set DATABASE_URL to a local SQLite file before provisioning.")
    database_path = Path(configured_database)
    if not database_path.is_absolute():
        database_path = PROJECT_ROOT / database_path
    database_path = database_path.resolve()
    if database_path.exists() and database_path.stat().st_size:
        raise SystemExit(
            f"Refusing to overwrite existing database {database_path}. "
            "Choose an empty database before provisioning."
        )

    Base.metadata.create_all(engine)
    migrate_schema()

    with SessionLocal() as db:
        seed(db)
        if db.scalar(select(User.id).limit(1)) is not None:
            raise SystemExit("The selected database already contains users; no accounts were added.")

        finance = db.scalar(select(Department).where(Department.name == "Finance"))
        if finance is None:
            raise RuntimeError("The seeded Finance department is missing.")

        accounts = (
            ("local.employee@example.org", "Local Employee", "employee", "TNS-E-9001", "Employee"),
            ("local.ticketadmin@example.org", "Local Ticket Admin", "manager", "TNS-TA-9001", "Ticket Admin"),
            ("local.manager@example.org", "Local Manager", "supervisor", "TNS-MGR-9001", "Manager"),
            ("local.director@example.org", "Local Director", "director", "TNS-DIR-9001", "Director"),
            ("local.admin@example.org", "Local System Admin", "admin", "TNS-SA-9001", "System Admin"),
        )
        credentials = []
        created_users = {}
        for email, name, role, employee_id, designation in accounts:
            password = new_password()
            user = User(
                email=email,
                name=name,
                employee_id=employee_id,
                designation=designation,
                role=role,
                department_id=finance.id if role in {"employee", "manager", "supervisor"} else None,
                is_active=True,
                manager_available=True,
                manager_capacity=10,
                password_hash=hash_password(password),
            )
            db.add(user)
            created_users[email] = user
            credentials.append((role, employee_id, email, password))

        db.flush()
        db.add(CategoryManagerRoute(
            department_id=finance.id,
            category="*",
            manager_id=created_users["local.ticketadmin@example.org"].id,
        ))
        db.commit()

    print("Fresh local role accounts (save these passwords; they are shown only once):")
    for role, employee_id, email, password in credentials:
        print(f"{role}\t{employee_id}\t{email}\t{password}")


if __name__ == "__main__":
    main()
