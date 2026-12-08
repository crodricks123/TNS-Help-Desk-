# TNS Help Desk

A single organization-wide service desk with department-first routing. Tickets go to an available handler in the affected department; System Admins stay informed and handle exceptions. Employees track their own tickets, Department Heads oversee their departments, and Directors track the organization. New account requests require System Admin approval.

For client review, scope disposition, unresolved service-owner decisions and a staging acceptance walkthrough, see [Client Handoff](docs/CLIENT_HANDOFF.md). The supplied BRD v1.6 is marked draft; its Should/Could requirements are not treated as approved scope.

## Features

- One branded login page with application-managed email/password sessions; deployed installations can also use Azure App Service Authentication.
- Public product overview with an interactive simulated ticket lifecycle, searchable draft help, role descriptions and draft Terms of Service and Privacy Policy pages.
- Password recovery uses one-time, short-lived links sent through configured Google Workspace SMTP. Password hashes and reset-token hashes are stored in the database.
- Access requests require administrator approval. The app does not self-register users or send passwords.
- Roles: Employee, Department Head, Director and System Admin, with Department Handlers as operational assignees. Department Heads are employees with department-scoped oversight; Directors track organization-wide; System Admins manage configuration and see every ticket. API permissions are authoritative.
- Five organization departments are seeded; System Admins can add departments and categories. Former programme values are removed from new department choices while historical ticket records retain their department.
- Ticket requester ID, name, designation, email and organization department are stored from the approved employee profile.
- Users can maintain their own profile details. Agents and administrators can add support-only internal notes. Ticket comments, assignments, status changes and attachments appear in ticket history; administrators can review the activity audit.
- Ticket attachments are access-checked and stored in PostgreSQL (10 per ticket, 5 MB each; PDF, common images, text, CSV, DOCX and XLSX).
- A searchable employee help area covers sign-in, clear ticket details, ticket lifecycle, attachments, access requests and escalation; it links employees to ticket submission when self-service does not help.
- Open tickets show their calculated resolution target and current SLA state. SLA figures remain provisional until service hours and pause rules are approved.
- The queue has category, priority, owner, ownership-state, SLA, status, search and date filters. Open tickets sort Critical, High, Normal, Low, then oldest first. Department Heads reassign within their department; Directors and System Admins may reassign across departments but keep handlers in the affected department.
- Weekly, monthly and custom-period operational reports include raised/resolved summaries, workload, reassignments, deadline performance, per-report CSV and multi-sheet XLSX exports. Integration reporting is System Admin-only.
- Optional AI reply drafts remain off until configured. A support agent requests a draft, reviews it and submits it manually. Only ticket text and public comments are sent; internal notes are excluded.
- Tickets are incidents or service requests. Department and category rules route tickets within the affected department; category skills, availability, capacity, workload and urgency guide handler selection. No automatic cross-department assignment occurs.
- System Admins can select CAPR active or observe mode in the workspace. The setting is stored in PostgreSQL and shared across web workers; `CAPR_MODE` supplies the default until an admin saves an override.
- Assignment considers availability, capacity, category skills, deadline pressure, urgency and rotation within the department; each decision stores its factors and routing reason. Unassigned exceptions remain visible to System Admins and the Department Head.
- Workload balancing has two layers: CAPR balances tickets among qualified, available Department Handlers; Gunicorn worker processes handle concurrent HTTP requests. Azure App Service distributes requests across app instances when the plan is scaled out. Keep PostgreSQL shared across instances and run one background worker service to avoid duplicate jobs.
- Clear New → In Progress → Waiting → Resolved → Closed lifecycle, employee-facing searchable help and visible response/resolution deadline cues.
- PostgreSQL is the official record. Google Sheets remains an optional reporting integration, not the database. Email and optional Google Chat/Sheets integrations run asynchronously.
- Separate web and background worker processes, bounded PostgreSQL connections, CSRF protection, security headers, searchable/paged queues, comments and ticket history.

## Run locally

Requirements: Python 3.12 and dependencies from `requirements.txt`. On Windows, the local launcher calls the project's `.venv` Python directly, so it does not depend on the `python` command or the Windows Store alias.

```powershell
# If .venv does not exist yet:
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Start the password-enabled local test app and seed test accounts:
.\run-local.bat
```

Open <http://127.0.0.1:8000/login.html> and use one of the local credentials below. The launcher sets `AUTH_MODE=password`, provisions these password hashes on startup, and disables background workers so you can use the real email/password login page without SMTP. It detects an existing server and refuses to mistake a development-header server for the password-enabled app. Stop an older server with Ctrl+C before switching its auth mode. Local SQLite is supported; production uses PostgreSQL.

Local launchers provision thirteen local-only test accounts in the selected database, including one Employee test login for each organization department. Use these at `/login.html`:

| Role | Email | Password |
|---|---|---|
| System Admin | `admin@example.org` | `Admin1234567` |
| Employee — Finance | `employee.finance@example.org` | `FinanceEmployee123` |
| Employee — Admin | `employee.admin@example.org` | `EmployeeAdmin123` |
| Employee — Procurement | `employee.procurement@example.org` | `EmployeeProcure123` |
| Employee — HR | `employee.hr@example.org` | `EmployeeHR123456` |
| Employee — Facilities | `employee.facilities@example.org` | `EmployeeFacilities123` |
| Department Handler — Finance | `manager.test@example.org` | `TicketAdmin123` |
| Department Handler — Admin | `ticket.admin.admin@example.org` | `AdminDept123456` |
| Department Handler — Procurement | `ticket.admin.procurement@example.org` | `Procurement123` |
| Department Handler — HR | `ticket.admin.hr@example.org` | `HRAdmin123456` |
| Department Handler — Facilities | `ticket.admin.facilities@example.org` | `Facilities123` |
| Department Head (Finance) | `supervisor.test@example.org` | `Manager123456` |
| Director | `director.test@example.org` | `Director123456` |

These are development-only accounts with known credentials. The launcher enables local seeding; values can be changed with the `LOCAL_TEST_*` entries in your local `.env` (copy `.env.example` first). Do not enable `SEED_LOCAL_TEST_ACCOUNTS` in a deployed environment. To keep test tickets separate from your normal local database, set a dedicated database URL before starting the batch launcher:

```powershell
$env:DATABASE_URL = "sqlite:///./issuedesk-local-test.db"
.\run-local.bat
```

For a walkthrough of the roles and features, see [Local test guide](docs/LOCAL_TEST_GUIDE.md). To run automated checks, use `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider`.

For a new SQLite database, create the first administrator from a trusted terminal with `python -m app.bootstrap_admin`. For PostgreSQL, run `python run_local_postgres.py --bootstrap-admin`; it prompts for the database password, then prompts for the admin email and password. These credentials are not written to project files. Admins can then approve user access requests. Approved users can use **Forgot password?** to set their initial password once the local Mailpit inbox or a configured mail provider is available.

For local password reset testing, copy `.env.example` to `.env`, then start Mailpit in another terminal with `docker run --name issuedesk-mailpit --rm -p 1025:1025 -p 8025:8025 axllent/mailpit` and open <http://localhost:8025>. The copied `.env` configuration sends reset links to this inbox through `localhost:1025`. Reset links expire after 30 minutes and are single-use; saving a new password updates its database hash and revokes the account's active sessions. Initial demo passwords are seeded only when each local test account is first created, so a changed password persists after restarting the app.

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
| `AUTH_MODE` | `password` for email/password sessions, `easyauth` for Azure-managed sign-in, or `dev` for legacy local preview. |
| `ALLOWED_EMAIL_DOMAIN` | Optional organization-domain restriction. |
| `ADMIN_EMAILS` | Explicit administrator allowlist. |
| `AUTH_SESSION_HOURS` | Lifetime of an application sign-in session (default 12 hours). |
| `RUN_BACKGROUND_WORKERS` | `0` on web instances; `1` only for dedicated worker process. |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | Per-process database connection limits. Set against PostgreSQL capacity and web/worker count. |
| `PASSWORD_HASH_CONCURRENCY` | Maximum simultaneous memory-hard password hashes per web process (default 2); lower this on memory-constrained app hosts. |
| `APP_ENV` | Set to `production`/`staging` on hosted installs; disables unsafe development-header auth and requires HTTPS app URLs. |
| `PORT` | HTTP listen port supplied by the container or hosting platform. |
| `CAPR_MODE` | Fallback mode (`active` or `observe`) until a System Admin saves the shared mode in System Administration. |
| `SLA_TARGETS_APPROVED` | `0` keeps SLA reminders disabled; set to `1` only after the service owner approves targets, calendar, pauses and reopening rules. |
| `AUTO_CLOSE_ENABLED` | `0` disables automatic ticket closure until closure policy is approved. |
| `SMTP_USER`, `SMTP_PASSWORD` | Optional SMTP authentication. Required for production mail providers; leave blank for local Mailpit on loopback. |
| `SMTP_STARTTLS` | Use STARTTLS (`1` by default); set to `0` only for local Mailpit/MailHog testing. |
| `APP_URL` | Public HTTPS app address used in ticket notices and password-reset links. |
| `GOOGLE_CHAT_WEBHOOK_URL` | Optional operational alerts. |
| `GOOGLE_SHEETS_*` | Optional report sync configuration. |
| `AI_API_URL`, `AI_MODEL`, `AI_API_KEY` | Optional OpenAI-compatible chat-completions service; leave unset to keep AI drafts disabled. |

The example SLA values are provisional calendar-hour figures and require service-owner approval before launch.

### Scaling and load balancing

Ticket assignment checks the affected department/category route, then that department default, then other eligible handlers in the same department. CAPR (Capacity-Aware Problem Routing) ranks candidates using capacity headroom, skill match, active-ticket deadline pressure, urgency and rotation. The chosen handler and a readable scoring explanation are saved to the ticket. If no eligible handler exists in the department, the ticket remains visible and unassigned for System Admin or Department Head reassignment. Set `CAPR_MODE=observe` to record scores while retaining configured candidate order, or `CAPR_MODE=active` to use ranking.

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

Set `RUN_BACKGROUND_WORKERS=0` on Vercel. Ticket notifications, scheduled workflows and Google Sheets synchronization need a separate always-on worker deployment using `python -m app.worker` and the same PostgreSQL database. Until that worker is running, the web app remains available, but queued background jobs will not be processed. Configure secrets in Vercel's environment settings; the repository `.env` file is ignored and is not uploaded.

`deploy/azure-deploy.sh` creates the Azure PostgreSQL and web app, disables App Service Easy Auth so the application login can run, sets bounded connection pools and keeps web background workers disabled. Provide `SMTP_USER` and `SMTP_PASSWORD` as environment variables when deploying to enable Google SMTP delivery; the script sets `APP_URL` to the Azure web app address. Deploy `python -m app.worker` separately as one continuous Azure WebJob (or equivalent) using the same package, database and integration settings. Keep worker count limited and watch job backlog, retries, exception queues and database connection waits. The deployment script does not create this worker process automatically.

The five organization departments (Admin, Finance, Procurement, HR and Facilities) are seeded and can be maintained from System Administration. The seeded Finance Department Head is `supervisor.test@example.org` / `Manager123456`. Former programme rows are excluded from new department choices; historical tickets keep their stored department. After this update, System Admins should assign employees with an old programme-only account to their current organization department. Configure active Department Handlers, capacity, availability and category skills before ticket intake. Configure exact department/category routes and one default route for each department. Keep at least one available handler in each department.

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
  sheets_sync.py       Optional reporting outbox/worker
docs/                  BRD summary, architecture and workflow
deploy/                Azure provisioning script
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/WORKFLOW.md](docs/WORKFLOW.md) for system design and process diagrams.
