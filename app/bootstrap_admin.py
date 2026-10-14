"""Create or reset the first administrator from a trusted local shell."""
from getpass import getpass

from sqlalchemy import select

from .config import settings
from .db import Base, SessionLocal, engine, migrate_schema
from .models import User
from .passwords import hash_password


def main() -> None:
    email = input("Administrator email: ").strip().lower()
    if "@" not in email or any(character.isspace() for character in email):
        raise SystemExit("Enter a valid email address.")
    domain = settings.allowed_email_domain
    if domain and not email.endswith("@" + domain):
        raise SystemExit(f"Only @{domain} accounts can be administrators.")
    password = getpass("New password (minimum 12 characters): ")
    confirmation = getpass("Confirm password: ")
    if len(password) < 12 or len(password) > 256:
        raise SystemExit("Password must be between 12 and 256 characters.")
    if password != confirmation:
        raise SystemExit("Passwords do not match.")

    Base.metadata.create_all(engine)
    migrate_schema()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, name=email.split("@", 1)[0].replace(".", " ").title())
            db.add(user)
        user.role = "admin"
        user.is_active = True
        user.password_hash = hash_password(password)
        db.commit()
    print(f"Administrator account ready for {email}.")


if __name__ == "__main__":
    main()
