# Project guide

Use the current organization workflow in [BRD.md](BRD.md) as the product baseline and [WORKFLOW.md](WORKFLOW.md) for the lifecycle/routing diagram.

## Main components

| Path | Responsibility |
|---|---|
| `app/main.py` | FastAPI setup, request security and web process lifecycle. |
| `app/api/system.py` | Health, authentication configuration, profile and organization department endpoints. |
| `app/api/routing.py` | Global problem-category to Ticket Admin candidate rules. |
| `app/api/tickets.py` | Incident/service-request intake, organization queue, comments, attachments and triage. |
| `app/api/admin.py` | System Admin dashboard, access, users, audit and reporting operations. |
| `app/auth.py`, `app/api/authentication.py`, `app/passwords.py` | Sessions, role enforcement, password hashing and one-time reset links. |
| `app/models.py`, `app/db.py` | PostgreSQL/SQLite persistence, indexes and forward schema migration. |
| `app/priority.py`, `app/sla.py`, `app/api/common.py` | Priority assessment, deadline calculations and fair global assignment. |
| `app/worker.py`, `app/workflow.py`, `app/sheets_sync.py` | Durable ticket notifications, lifecycle jobs and optional Sheets reporting. |
| `app/static/index.html`, `app/static/js/app.js` | Responsive role-aware workspace and ticket operations. |

## Local setup

Use Python 3.12, install `requirements.txt`, then run `run-local.bat`. Open `http://127.0.0.1:8000/login.html`. The local launcher provisions local-only test accounts. Do not enable `SEED_LOCAL_TEST_ACCOUNTS` in a deployed environment. For a fresh production database, create the first System Admin from a trusted terminal with `python -m app.bootstrap_admin`.

Configure Google Workspace SMTP values to deliver password-reset links and ticket notifications. PostgreSQL is the primary record in production; Google Sheets is an optional reporting adapter.

## System Admin operations

- Approve employee and Ticket Admin account requests. Assign each employee a current department.
- Activate the appropriate Ticket Admin users, set their availability, skills and open-ticket capacity.
- Add multiple Ticket Admin candidates to categories where explicit routing is needed. Otherwise automatic assignment uses skill and workload fallback.
- Review ownership exceptions, SLA pressure, queue activity, reporting sync and notification health.
- Administer ticket types, categories and department choices. Do not use historical programme names as new employee departments.

## Before production

- Approve service hours, holidays, pause/reopen rules and SLA targets. Current hour targets are provisional.
- Set data retention, backup and restore, incident response and worker-retry monitoring.
- Configure the organization domain, System Admin allowlist, HTTPS `APP_URL` and SMTP app-password secrets.
- Keep API-side authorization and internal-note/attachment checks enabled. Don't rely on hidden UI controls.

The database keeps the historical table/column names (`departments`, `department_id`, and `is_programme`) for compatibility. In the current product, active rows represent organization departments. Old programme rows are retained for ticket history but are not offered for new accounts or tickets.
