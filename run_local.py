"""Start the local help desk without launching a duplicate server."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

HOST = "127.0.0.1"
PORT = 8000
BASE_URL = f"http://{HOST}:{PORT}"
PROJECT_ROOT = Path(__file__).resolve().parent

# This launcher is explicitly for local use. Keep the fresh workspace isolated
# from the older default database unless a developer selects another database.
os.environ.setdefault("DATABASE_URL", "sqlite:///./issuedesk-fresh.db")
os.environ["AUTH_MODE"] = "password"
os.environ.setdefault("SEED_LOCAL_TEST_ACCOUNTS", "0")
os.environ["RUN_BACKGROUND_WORKERS"] = "0"


def existing_help_desk() -> bool:
    """Return True when this app already serves the local port."""
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex((HOST, PORT)) != 0:
            return False

    try:
        with urlopen(f"{BASE_URL}/api/health", timeout=2) as response:
            payload = json.loads(response.read().decode("utf-8"))
            if response.status == 200 and payload.get("status") == "ok":
                with urlopen(f"{BASE_URL}/api/auth/config", timeout=2) as config_response:
                    auth_config = json.loads(config_response.read().decode("utf-8"))
                if auth_config.get("auth_mode") != "password":
                    raise SystemExit(
                        f"A TNS Help Desk server is already running at {BASE_URL} "
                        f"with AUTH_MODE={auth_config.get('auth_mode', 'unknown')}. "
                        "Stop that server with Ctrl+C in its terminal, then run run-local.bat again."
                    )
                print(f"TNS Help Desk is already running with email/password login at {BASE_URL}")
                print("Open that address. To restart or change its database, stop the existing server first (Ctrl+C in its terminal).")
                return True
    except (OSError, ValueError, URLError):
        pass

    raise SystemExit(
        f"Port {PORT} is already occupied by another application. "
        "Close that application or free the port, then run this launcher again."
    )


def run_server() -> None:
    if existing_help_desk():
        return

    import uvicorn

    print(f"Starting TNS Help Desk at {BASE_URL}")
    print("Local code auto-reload is enabled; refresh the browser after frontend changes.")
    print("Keep this window open while using the application; press Ctrl+C to stop it.")
    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        reload=True,
        reload_dirs=[str(PROJECT_ROOT)],
    )


if __name__ == "__main__":
    run_server()
