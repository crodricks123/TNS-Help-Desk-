"""Run the local help desk against PostgreSQL without saving credentials."""

from getpass import getpass
import os
import sys
from urllib.parse import quote

DATABASE_NAME = "issuedesk"


def ensure_database(username: str, password: str) -> None:
    """Create the local app database if the PostgreSQL login is allowed to."""
    import psycopg
    from psycopg import sql

    try:
        with psycopg.connect(
            host="localhost", port=5432, dbname="postgres",
            user=username, password=password, connect_timeout=5,
            autocommit=True,
        ) as connection:
            exists = connection.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (DATABASE_NAME,)
            ).fetchone()
            if exists:
                print(f"PostgreSQL database '{DATABASE_NAME}' already exists.")
                return
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DATABASE_NAME)))
            print(f"Created PostgreSQL database '{DATABASE_NAME}'.")
    except psycopg.OperationalError as exc:
        raise SystemExit(
            "Could not connect to PostgreSQL on localhost:5432. Check that the PostgreSQL service is running, "
            "and use a valid PostgreSQL login and password."
        ) from exc
    except psycopg.errors.InsufficientPrivilege as exc:
        raise SystemExit(
            f"The PostgreSQL login '{username}' cannot create databases. Create '{DATABASE_NAME}' in pgAdmin "
            "and set its owner to this login, or use a PostgreSQL administrator account."
        ) from exc


def main() -> None:
    username = input("PostgreSQL login name used in pgAdmin [postgres]: ").strip() or "postgres"
    password = getpass("PostgreSQL password (input hidden): ")
    if not password:
        raise SystemExit("A PostgreSQL password is required.")

    ensure_database(username, password)

    os.environ["DATABASE_URL"] = (
        f"postgresql+psycopg://{quote(username, safe='')}:{quote(password, safe='')}"
        f"@localhost:5432/{DATABASE_NAME}"
    )
    os.environ["AUTH_MODE"] = "password"
    os.environ["SEED_DEMO"] = "0"
    os.environ["SEED_LOCAL_TEST_ACCOUNTS"] = "1"
    os.environ["RUN_BACKGROUND_WORKERS"] = "0"

    if "--bootstrap-admin" in sys.argv[1:]:
        from app.bootstrap_admin import main as bootstrap_admin

        bootstrap_admin()
        return

    print(f"Starting TNS Help Desk against PostgreSQL database '{DATABASE_NAME}'.")
    print("Open http://127.0.0.1:8000; press Ctrl+C here to stop the server.")

    from run_local import run_server

    run_server()


if __name__ == "__main__":
    main()
