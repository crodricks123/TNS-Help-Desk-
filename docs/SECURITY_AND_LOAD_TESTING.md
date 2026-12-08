# Security and load testing

## Automated project checks

The active test suite uses an isolated SQLite database and exercises API contracts, role access, ticket routing, password login and recovery, reports/exports, Google authentication parsing, Sheets helpers, public pages, configuration and validation. Legacy tests are kept as reference files and are intentionally not collected.

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

To run a focused file or test while developing:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_role_access_and_routing.py
.\.venv\Scripts\python.exe -m pytest -q tests\test_password_login.py::test_local_password_reset_email_token_updates_persisted_password
```

The current test fixture is in `tests/conftest.py`. It creates a clean database per test, seeds departments and categories, starts the FastAPI app with `TestClient`, and supplies the CSRF cookie/header. Import `ADMIN` and `as_user` from `.conftest` when testing permissions. Keep tests self-contained; do not use the project `.env`, real employee records, or live SMTP/Chat/Sheets credentials.

## Security regression cases

| ID | Test | Expected result |
|---|---|---|
| SEC-01 | Start settings with `AUTH_MODE=dev` and `VERCEL=1`, `WEBSITE_SITE_NAME` set, or `APP_ENV=staging/production`. | App startup fails with a safe configuration error; hosted users cannot impersonate another user with `X-Dev-User`. |
| SEC-02 | Call a protected API without a session, then with an Employee session against an admin-only route. | 401 without a session; 403 for the wrong role. Direct API calls enforce access even if the UI hides a control. |
| SEC-03 | Send a state-changing `/api/*` request without matching `tns_csrf` cookie and `X-CSRF-Token`. | 403 and no ticket, user, comment, profile, or routing change is saved. |
| SEC-04 | Submit repeated invalid credentials and inspect both a known account and an unknown account. | Same public error, lockout response after the configured failed-attempt window, and no account-existence details in the response. |
| SEC-05 | Request a password reset, use the token once, replay it, use an expired token, and sign in with an old session after reset. | Only the first valid token claim changes the password; replay/expired token fails; all existing account sessions are revoked. |
| SEC-06 | As an Employee, request another user’s ticket detail/comments/attachment by ID. | The API returns not found/forbidden and does not disclose the record or file. |
| SEC-07 | As a Manager/Director, attempt to change ticket status, priority, internal notes, or assignment without a reason. | Oversight actions allowed by policy require a reason; ticket work and private notes remain restricted to authorized support roles. |
| SEC-08 | Upload an unsupported extension, oversized file, malformed base64 payload, or a supported file owned by a different user. | Invalid uploads are rejected; authorized downloads enforce ticket visibility and safe download headers. |
| SEC-09 | Submit titles/comments containing HTML or script and spreadsheet formula prefixes. | Browser output is escaped; CSV/XLSX exports preserve untrusted values as text. |
| SEC-10 | Disable SMTP/Chat/Sheets or force provider failures while raising a ticket. | Ticket commit succeeds; failed outbound work is retried/visible to administrators and never exposes provider credentials. |
| SEC-11 | In PostgreSQL, concurrently assign two tickets to a Ticket Admin with one remaining capacity slot. | At most one reassignment succeeds; overflow is rejected and history/outbox rows match committed ownership. |
| SEC-12 | Verify public and authenticated responses for security headers and cache behavior. | CSP, frame/content-type/referrer protections are present; API and password pages are not cached. |

Existing coverage for many of these cases lives in `tests/test_api.py`, `tests/test_role_access_and_routing.py`, `tests/test_password_login.py`, `tests/test_google.py` and `tests/test_operational_reports.py`. PostgreSQL concurrency, real email delivery, real browsers and cloud identity require staging checks.

## Build a new automated test case

1. Choose the behavior and role boundary. Include a negative case when the feature changes access control.
2. Add a `test_*.py` file under `tests/` or add a focused case to the existing domain test module.
3. Use the `client` fixture for a clean database and app lifespan. Use `as_user("name@example.org")` for a role identity in local test auth, or provision a `User` in `SessionLocal` when role/profile fields matter.
4. For mutations, pass `headers=ADMIN` or another role helper; the fixture provides the CSRF token.
5. Assert both the HTTP response and persisted state. For denied requests, assert the database is unchanged.
6. Run the focused test, then the complete suite before delivering the change.

Example pattern:

```python
from .conftest import ADMIN, as_user


def test_employee_cannot_change_system_settings(client):
    response = client.put(
        "/api/capr-mode",
        json={"mode": "observe"},
        headers=as_user("employee@example.org"),
    )
    assert response.status_code == 403
    assert client.get("/api/capr-mode", headers=ADMIN).json()["mode"] == "active"
```

Adjust the expected setting if an earlier test changes the value; each test gets a fresh database. Tests should not rely on order.

## Multi-employee load check

The web container runs two Gunicorn/Uvicorn worker processes. Every worker and replica owns a separate bounded database pool. Budget the database’s connection limit with:

```text
(web instances × web workers + dedicated worker processes)
× (DB_POOL_SIZE + DB_MAX_OVERFLOW)
+ admin/migration/monitoring connections
```

Password verification uses memory-hard scrypt. `PASSWORD_HASH_CONCURRENCY` bounds active password hash/verify calls per web process (default `2`); lower it if the app host has a small memory limit. Never tune pool sizes or concurrency using SQLite results.

To run the included Locust profile, use an isolated PostgreSQL staging database, create disposable Employee accounts with active departments, and never point the load run at production:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-load.txt
$env:ISSUEDESK_TEST_ACCOUNTS = '[{"email":"load1@example.org","password":"A staging-only password"},{"email":"load2@example.org","password":"Another staging-only password"}]'
.\.venv\Scripts\locust.exe -f tests\load\locustfile.py --host https://staging.example.org
```

Open Locust’s local UI, start at 10 users, then ramp in stages (for example 25, 50, 100) while observing app memory/CPU, request p50/p95, failure rate, PostgreSQL active/idle connections, locks, slow queries and worker backlog. The profile mixes queue reads and ticket creates, so reset the staging database after a run. Choose a target load and acceptable latency/error budgets with the service owner before treating a run as a release gate. Also repeat reassignment-capacity tests on PostgreSQL; SQLite cannot verify row locking.

The repository test suite passing does not certify a particular production user count. A real capacity statement needs the selected App Service tier, PostgreSQL tier, pool settings and a staging load report.
