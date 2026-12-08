# Project guide

Use the current organization workflow in [BRD.md](BRD.md) as the product baseline and [WORKFLOW.md](WORKFLOW.md) for the lifecycle/routing diagram.

## Main components

| Path | Responsibility |
|---|---|
| `app/main.py` | FastAPI setup, request security and web process lifecycle. |
| `app/api/system.py` | Health, authentication configuration, profile and organization department endpoints. |
| `app/api/routing.py` | Department/category routing and System Admin assignment mode. |
| `app/api/tickets.py` | Incident/service-request intake, organization queue, comments, attachments and triage. |
| `app/api/admin.py` | System Admin dashboard, access, users, audit and reporting operations. |
| `app/auth.py`, `app/api/authentication.py`, `app/passwords.py` | Sessions, role enforcement, password hashing and one-time reset links. |
| `app/models.py`, `app/db.py` | PostgreSQL/SQLite persistence, indexes and forward schema migration. |
| `app/priority.py`, `app/sla.py`, `app/api/common.py` | Priority assessment, deadline calculations and fair department-scoped assignment. |
| `app/worker.py`, `app/workflow.py`, `app/sheets_sync.py` | Durable ticket notifications, lifecycle jobs and optional Sheets reporting. |
| `app/static/index.html`, `app/static/js/app.js` | Responsive role-aware workspace and ticket operations. |

## Local setup

Use Python 3.12, install `requirements.txt`, then run `run-local.bat`. Open `http://127.0.0.1:8000/login.html`. The local launcher provisions local-only test accounts. Do not enable `SEED_LOCAL_TEST_ACCOUNTS` in a deployed environment. For a fresh production database, create the first System Admin from a trusted terminal with `python -m app.bootstrap_admin`.

Configure Google Workspace SMTP values to deliver password-reset links and ticket notifications. PostgreSQL is the primary record in production; Google Sheets is an optional reporting adapter.

## System Admin operations

- Approve Employee, Department Head and Director account requests; assign department-bound roles to the right department.
- Activate Department Handlers; set the correct department, category skills, availability and open-ticket capacity.
- Add department/category routes and a default route for each department. Automatic assignment never falls back to another department.
- Review unassigned exceptions, SLA pressure, priority order, queue activity, reports and notification health. System Admins receive ticket notifications; Department Heads receive their department notices.
- Administer ticket types, categories and department choices. Do not use historical programme names as new employee departments.

## Before production

- Approve service hours, holidays, pause/reopen rules and SLA targets. Current hour targets are provisional.
- Set data retention, backup and restore, incident response and worker-retry monitoring.
- Configure the organization domain, System Admin allowlist, HTTPS `APP_URL` and SMTP app-password secrets.
- Keep API-side authorization and internal-note/attachment checks enabled. Don't rely on hidden UI controls.

The database keeps the historical table/column names (`departments`, `department_id`, and `is_programme`) for compatibility. In the current product, active rows represent organization departments. Old programme rows are retained for ticket history but are not offered for new accounts or tickets.
