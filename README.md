# TNS Help Desk

A single organization-wide service desk with department-first routing. Tickets go to an available Ticket Admin in the affected department; System Admins stay informed and handle exceptions. Employees track their own tickets, Managers oversee their departments, and Directors track the organization. New account requests require System Admin approval.

For client review, scope disposition, unresolved service-owner decisions and a staging acceptance walkthrough, see [Client Handoff](docs/CLIENT_HANDOFF.md). The supplied BRD v1.6 is marked draft; its Should/Could requirements are not treated as approved scope.

## Features

- One branded login page with application-managed Employee ID or email/password sessions; deployed installations can also use Azure App Service Authentication.
- Public product overview with an interactive simulated ticket lifecycle, searchable draft help, role descriptions and draft Terms of Service and Privacy Policy pages.
- Password recovery uses one-time, short-lived links sent through configured Google Workspace SMTP. Password hashes and reset-token hashes are stored in the database.
- Access requests require administrator approval. The app does not self-register users or send passwords.
- Roles: Employee, Ticket Admin, Manager, Director and System Admin. Managers provide department-scoped oversight; Directors track organization-wide; System Admins manage configuration and see every ticket. Ticket Admins are operational assignees. API permissions are authoritative.
- Five organization departments are seeded; System Admins can add departments and categories. Former programme values are removed from new department choices while historical ticket records retain their department.
- Ticket requester ID, name, designation, email and organization department are stored from the approved employee profile.
- Users can maintain their own profile details. Agents and administrators can add support-only internal notes. Ticket comments, assignments, status changes and attachments appear in ticket history; administrators can review the activity audit.
- Ticket attachments are access-checked and stored in PostgreSQL (10 per ticket, 5 MB each; PDF, common images, text, CSV, DOCX and XLSX).
- A searchable employee help area covers sign-in, clear ticket details, ticket lifecycle, attachments, access requests and escalation; it links employees to ticket submission when self-service does not help.
- Open tickets show their calculated resolution target and current SLA state. SLA figures remain provisional until service hours and pause rules are approved.
- The queue has category, priority, owner, ownership-state, SLA, status, search and date filters. Open tickets sort Critical, High, Normal, Low, then oldest first. Managers reassign within their department; Directors and System Admins may reassign across departments but keep Ticket Admins in the affected department.
- Weekly, monthly and custom-period operational reports include raised/resolved summaries, workload, reassignments, deadline performance, and downloadable CSV/PDF exports. A weekly wrap-up reports resolved counts by Ticket Admin.
- Optional AI reply drafts remain off until configured. A support agent requests a draft, reviews it and submits it manually. Only ticket text and public comments are sent; internal notes are excluded.
- Tickets are incidents or service requests. Department and category rules route tickets within the affected department. Sequential assignment is the default: the first active, available Ticket Admin with capacity is assigned; if unavailable or full, the next configured eligible Ticket Admin is selected. No automatic cross-department assignment occurs.
- System Admins can select sequential, active-score or observe-order routing in the workspace. Sequential mode is the default; existing routing-mode overrides are migrated to sequential once at startup, and admins can save a new override afterward.
- Assignment considers availability, capacity, category skills, deadline pressure, urgency and rotation within the department; each decision stores its factors and routing reason. Unassigned exceptions remain visible to System Admins and the Manager.
- Workload balancing has two layers: CAPR balances tickets among qualified, available Ticket Admins; Gunicorn worker processes handle concurrent HTTP requests. Azure App Service distributes requests across app instances when the plan is scaled out. Keep PostgreSQL shared across instances and run one background worker service to avoid duplicate jobs.
- Clear New → In Progress → Waiting → Resolved → Closed lifecycle, employee-facing searchable help and visible response/resolution deadline cues.
- PostgreSQL is the source of truth for tickets, users, audit history and reports. Email and optional Google Chat notifications run asynchronously.
- Separate web and background worker processes, bounded PostgreSQL connections, CSRF protection, security headers, searchable/paged queues, comments and ticket history.

## Run locally

Requirements: Python 3.12 and dependencies from `requirements.txt`. On Windows, the local launcher calls the project's `.venv` Python directly, so it does not depend on the `python` command or the Windows Store alias.

```powershell
# If .venv does not exist yet:
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Provision fresh local accounts once, then start the app:
.\.venv\Scripts\python.exe scripts\provision_fresh_local_accounts.py
.\run-local.bat
```

Open <http://127.0.0.1:8000/login.html> and sign in using a generated Employee ID or email and password printed by the provisioning command. It creates one fresh account for each role in `issuedesk-fresh.db`; passwords are only printed once, so save them somewhere safe. The launcher sets `AUTH_MODE=password`, uses this separate SQLite database by default, and disables background workers so you can use the real sign-in page without SMTP. It does not create canned-password demo accounts. Local runs watch project files for backend changes and send no-cache headers for local pages and assets; refresh the browser after frontend changes. If the launcher says the app is already running, stop its terminal with Ctrl+C and run it again to load the latest backend code. Local SQLite is supported; production uses PostgreSQL.

The generated account set includes an Employee, Ticket Admin, Manager, Director, and System Admin. The Employee, Ticket Admin, and Manager are in Finance; the Ticket Admin is configured as the default Finance route. Employee ID, name, department, and designation are saved on each profile. The optional local sample-account seed requires passwords configured in your untracked `.env` and is enabled only with `SEED_LOCAL_TEST_ACCOUNTS=1`; account names and required variables are in [Local test accounts](docs/LOCAL_TEST_ACCOUNTS.md).

To provision the directory and its SQL view into a separate local SQLite database, run:

```powershell
$env:DATABASE_URL = "sqlite:///./issuedesk-employees.db"
.\.venv\Scripts\python.exe scripts\provision_local_employee_directory.py --reset-test-passwords
.\run-local.bat
```

The script creates the app schema, provisions the development accounts, and creates the read-only `employee_directory` view. `--reset-test-passwords` deliberately resets only those local test accounts to the values configured in your untracked `.env`. For a database you already created in PostgreSQL, set `$env:DATABASE_URL` to its SQLAlchemy connection URL instead. Do not run this against production.

For the optional sample accounts, values can be changed with the `LOCAL_TEST_*` entries in your local `.env` (copy `.env.example` first). Do not enable `SEED_LOCAL_TEST_ACCOUNTS` in a deployed environment. To use a different local database, set a dedicated database URL before starting the batch launcher:

```powershell
$env:DATABASE_URL = "sqlite:///./issuedesk-local-test.db"
.\run-local.bat
```

For a walkthrough of the roles and features, see [Local test guide](docs/LOCAL_TEST_GUIDE.md). To run automated checks, use `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`.

For a new SQLite database, create the first administrator from a trusted terminal with `python -m app.bootstrap_admin`. For PostgreSQL, run `python run_local_postgres.py --bootstrap-admin`; it prompts for the database password, then prompts for the admin email and password. These credentials are not written to project files. Admins can then approve user access requests. Approved users can use **Forgot password?** to set their initial password once the local Mailpit inbox or a configured mail provider is available.

For local password reset testing, copy `.env.example` to `.env`, then start Mailpit in another terminal with `docker run --name issuedesk-mailpit --rm -p 1025:1025 -p 8025:8025 axllent/mailpit` and open <http://localhost:8025>. The copied `.env` configuration sends reset links to this inbox through `localhost:1025`. Reset links expire after 30 minutes and are single-use; saving a new password updates its database hash and revokes the account's active sessions. Optional local test accounts require explicit `LOCAL_TEST_*_PASSWORD` values in `.env`; their existing passwords persist after restarting the app.

For PostgreSQL and the separate worker, first copy `.env.example` to `.env` and set `POSTGRES_PASSWORD` to a unique, URL-safe random value (letters, numbers, `_` and `-`; do not reuse a real account password). Then run:

```sh
docker compose up --build
```

To use PostgreSQL already installed on Windows, run `run-local-postgres.bat`. It prompts for the PostgreSQL login and hides the password. If that login can create databases, the launcher creates the empty `issuedesk` database automatically; otherwise, create it in pgAdmin and set its owner to the login you will use. Credentials stay in process memory and are not written to project files. The app creates its tables on startup. Keep the terminal open while using the app; press Ctrl+C there to stop it.

## Configuration

`.env.example` documents supported settings. The app reads the local SMTP and `LOCAL_TEST_*` values from a project `.env`; other settings must be set in the process environment. Docker Compose reads `.env` for its environment-variable substitutions. Never commit secrets. Important settings:

| Setting | Purpose |
|---|---|
| `DATABASE_URL` | SQLite locally or PostgreSQL in production. |
| `AUTH_MODE` | `password` for Employee ID/email and password sessions, `easyauth` for Azure-managed sign-in, or `dev` for legacy local preview. |
| `ALLOWED_EMAIL_DOMAIN` | Optional organization-domain restriction. |
| `ADMIN_EMAILS` | Explicit administrator allowlist. |
| `AUTH_SESSION_HOURS` | Lifetime of an application sign-in session (default 12 hours). |
| `RUN_BACKGROUND_WORKERS` | `0` on web instances; `1` only for dedicated worker process. |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | Per-process database connection limits. Set against PostgreSQL capacity and web/worker count. |
| `PASSWORD_HASH_CONCURRENCY` | Maximum simultaneous memory-hard password hashes per web process (default 2); lower this on memory-constrained app hosts. |
| `APP_ENV` | Set to `production`/`staging` on hosted installs; disables unsafe development-header auth and requires HTTPS app URLs. |
| `PORT` | HTTP listen port supplied by the container or hosting platform. |
| `CAPR_MODE` | Initial routing mode (`sequential`, `active` or `observe`). Defaults to `sequential`; existing saved modes are migrated to sequential once when upgrading. |
| `SLA_TARGETS_APPROVED` | `0` keeps SLA reminders disabled; set to `1` only after the service owner approves targets, calendar, pauses and reopening rules. |
| `AUTO_CLOSE_ENABLED` | `0` disables automatic ticket closure until closure policy is approved. |
| `SMTP_USER`, `SMTP_PASSWORD` | Optional SMTP authentication. Required for production mail providers; leave blank for local Mailpit on loopback. |
| `SMTP_STARTTLS` | Use STARTTLS (`1` by default); set to `0` only for local Mailpit/MailHog testing. |
| `APP_URL` | Public HTTPS app address used in ticket notices and password-reset links. |
| `GOOGLE_CHAT_WEBHOOK_URL` | Optional operational alerts. |
| `AI_API_URL`, `AI_MODEL`, `AI_API_KEY` | Optional OpenAI-compatible chat-completions service; leave unset to keep AI drafts disabled. |

The example SLA values are provisional calendar-hour figures and require service-owner approval before launch.

### Scaling and load balancing

Ticket assignment checks the affected department/category route, then that department default, then other eligible handlers in the same department. By default (`CAPR_MODE=sequential`), candidates are tried in configured order; inactive, unavailable and at-capacity Ticket Admins are skipped. `CAPR_MODE=active` opts into ranking by capacity headroom, skill match, active-ticket deadline pressure, urgency and rotation. `CAPR_MODE=observe` retains configured candidate order. If no eligible handler exists in the department, the ticket remains visible and unassigned for System Admin reassignment.

Web request balancing is separate. The container and Azure startup command run two Gunicorn/Uvicorn workers per app instance. Azure App Service routes requests across instances after the App Service plan is scaled out; the checked-in deployment script creates a single-instance B1 plan and does not enable autoscale. Increase instance count only after measuring response times and database capacity. Each web worker uses its own bounded SQLAlchemy pool; budget PostgreSQL connections as `(web instances × web workers + background workers) × (DB_POOL_SIZE + DB_MAX_OVERFLOW)`, plus administrative headroom. Keep only one background worker process for scheduled notifications and report sync unless those jobs gain distributed locking.

For local email testing, run Mailpit, copy the SMTP entries from `.env.example` into `.env`, and restart the app. With Docker installed, start Mailpit in a separate terminal with `docker run --name issuedesk-mailpit --rm -p 1025:1025 -p 8025:8025 axllent/mailpit`. View captured email at `http://localhost:8025`; messages are captured locally and are not delivered to the recipient. The app enables unauthenticated SMTP only for loopback hosts on port `1025`. For production, use an approved SMTP provider, enable STARTTLS, and provide credentials. For Google Workspace, use a dedicated mailbox and its app password (2-Step Verification is required); restart the app after changing settings. Use an approved account's address on the Forgot password page; reset messages are sent only to that address.

For security regression cases, load-test setup and instructions for adding tests, see [Security and load testing](docs/SECURITY_AND_LOAD_TESTING.md).

## Deployment notes

### Deploying to Vercel

Vercel detects the FastAPI app at `app/main.py`. `vercel.json` includes the browser assets required by the app and excludes local development files from the function bundle. The Vercel Python function is suitable for the web/API process; it is not a persistent database or a continuously running background worker.

Before deploying:

1. Create a managed PostgreSQL database reachable from Vercel. Do not use the default local SQLite database for a deployment. Set `DATABASE_URL` in the Vercel project's **Settings → Environment Variables** for Preview and Production, using the provider's PostgreSQL URL and TLS requirements.
2. Set `AUTH_MODE=password`, `RUN_BACKGROUND_WORKERS=0`, and `APP_URL` to the deployed HTTPS URL (for example, `https://your-project.vercel.app`). Set `ADMIN_EMAILS` only when using `AUTH_MODE=dev` or `AUTH_MODE=easyauth`; password mode uses provisioned database accounts.
3. If organization access is restricted, set `ALLOWED_EMAIL_DOMAIN` to the email domain. Add SMTP settings only if password reset and email notifications should be enabled.
4. Deploy from the Vercel dashboard connected to this repository, or from the project root with `vercel --prod`. Redeploy after changing environment variables.
5. Bootstrap the first System Admin once, from a trusted environment with the production `DATABASE_URL` available, by running `python -m app.bootstrap_admin`. Use a secure shell and do not put database credentials in source files. The command prompts for the admin email and password.
6. After deployment, open `/api/health` and confirm it returns `{"status":"ok"}`. Then sign in at `/login.html` and verify the admin can approve access requests.

Set `RUN_BACKGROUND_WORKERS=0` on Vercel. Ticket notifications and scheduled workflows need a separate always-on worker deployment using `python -m app.worker` and the same PostgreSQL database. Until that worker is running, the web app remains available, but queued background jobs will not be processed. Configure secrets in Vercel's environment settings; the repository `.env` file is ignored and is not uploaded.

`deploy/azure-deploy.sh` creates the Azure PostgreSQL and web app, disables App Service Easy Auth so the application login can run, sets bounded connection pools and keeps web background workers disabled. Provide `SMTP_USER` and `SMTP_PASSWORD` as environment variables when deploying to enable Google SMTP delivery; the script sets `APP_URL` to the Azure web app address. Deploy `python -m app.worker` separately as one continuous Azure WebJob (or equivalent) using the same package, database and integration settings. Keep worker count limited and watch job backlog, retries, exception queues and database connection waits. The deployment script does not create this worker process automatically.

The five organization departments (Admin, Finance, Procurement, HR and Facilities) are seeded and can be maintained from System Administration. The optional local Finance Manager account is `supervisor.test@example.org`; its password is configured privately through `LOCAL_TEST_MANAGER_PASSWORD`. Former programme rows are excluded from new department choices; historical tickets keep their stored department. After this update, System Admins should assign employees with an old programme-only account to their current organization department. Configure active Ticket Admins, capacity, availability and category skills before ticket intake. Configure exact department/category routes and one default route for each department. Keep at least one available Ticket Admin in each department.

## Project layout

```text
app/
  api/                 FastAPI routers for system, routing, tickets and administration
  static/              Single page UI, styles and browser modules
  auth.py              Organization identity and role checks
  config.py            Environment settings and organization support defaults
  db.py, models.py     SQLAlchemy persistence and forward schema migration
  worker.py            Dedicated background worker entry point
  workflow.py          Durable notification and ticket workflow jobs
docs/                  BRD summary, architecture and workflow
deploy/                Azure provisioning script
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/WORKFLOW.md](docs/WORKFLOW.md) for system design and process diagrams.
