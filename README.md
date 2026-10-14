# TNS Help Desk

A single organization-wide service desk. Employees in Admin, Finance, Procurement, HR and Facilities submit incidents or service requests; problem categories route tickets to available, skilled Ticket Admins across the organization. New account requests require System Admin approval.

## Features

- One branded login page with application-managed email/password sessions; deployed installations can also use Azure App Service Authentication.
- Public product overview with an interactive simulated ticket lifecycle, searchable draft help, role descriptions and draft Terms of Service and Privacy Policy pages.
- Password recovery uses one-time, short-lived links sent through configured Google Workspace SMTP. Password hashes and reset-token hashes are stored in the database.
- Access requests require administrator approval. The app does not self-register users or send passwords.
- Roles: Employee, Ticket Admin, Manager, Director and System Admin. API permissions are authoritative. Ticket Admins see and work only their assigned tickets (and tickets they raised); Managers and Directors can view the organization queue and reassign to available Ticket Admins; only System Admins manage access and configuration.
- Five organization departments are seeded; System Admins can add departments and categories. Former programme values are removed from new department choices while historical ticket records retain their department.
- Ticket requester ID, name, designation, email and organization department are stored from the approved employee profile.
- Users can maintain their own profile details. Agents and administrators can add support-only internal notes. Ticket comments, assignments, status changes and attachments appear in ticket history; administrators can review the activity audit.
- Ticket attachments are access-checked and stored in PostgreSQL (10 per ticket, 5 MB each; PDF, common images, text, CSV, DOCX and XLSX).
- A searchable employee help area covers sign-in, clear ticket details, ticket lifecycle, attachments, access requests and escalation; it links employees to ticket submission when self-service does not help.
- Open tickets show their calculated resolution target and current SLA state. SLA figures remain provisional until service hours and pause rules are approved.
- The queue has a responsive table view, status/search/date filters, CSV export and print-to-PDF output. Users can switch between light and dark themes.
- Optional AI reply drafts remain off until configured. A support agent requests a draft, reviews it and submits it manually. Only ticket text and public comments are sent; internal notes are excluded.
- Tickets are explicitly incidents or service requests. Global problem-category rules can include multiple Ticket Admin candidates; fallback uses skill matching and organization-wide workload.
- System Admins can select CAPR active or observe mode in the workspace. The setting is stored in PostgreSQL and shared across web workers; `CAPR_MODE` supplies the default until an admin saves an override.
- Assignment considers availability, capacity, category skills, deadline pressure, urgency and rotation; each automatic decision stores its factors and routing reason. Unassigned exceptions remain visible for System Admin assignment.
- Workload balancing has two layers: CAPR balances tickets among qualified, available Ticket Admins; Gunicorn worker processes handle concurrent HTTP requests. Azure App Service distributes requests across app instances when the plan is scaled out. Keep PostgreSQL shared across instances and run one background worker service to avoid duplicate jobs.
- Clear New → In Progress → Waiting → Resolved → Closed lifecycle, employee-facing searchable help and visible response/resolution deadline cues.
- PostgreSQL is the official record. Google Sheets remains an optional reporting integration, not the database. Email and optional Google Chat/Sheets integrations run asynchronously.
- Separate web and background worker processes, bounded PostgreSQL connections, CSRF protection, security headers, searchable/paged queues, comments and ticket history.

## Run locally

Requirements: Python 3.12 and dependencies from `requirements.txt`.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
.\run-local.bat
```

Open <http://127.0.0.1:8000/login.html> and sign in with your email and password. The login form has only those two fields; account requests are on a separate page. After sign-in, each role opens the shared dashboard with role-specific actions. Local SQLite is supported; production uses PostgreSQL. The launcher detects an already-running help desk and avoids starting a duplicate on port 8000.

Local launchers provision five local-only test accounts in the selected database. Use these at `/login.html`:

| Role | Email | Password |
|---|---|---|
| System Admin | `admin@example.org` | `Admin1234567` |
| Employee | `employee.test@example.org` | `Employee123456` |
| Ticket Admin | `manager.test@example.org` | `TicketAdmin123` |
| Manager | `supervisor.test@example.org` | `Manager123456` |
| Director | `director.test@example.org` | `Director123456` |

These accounts are available in SQLite and PostgreSQL when started through the local launchers. The launcher updates their local password hashes on startup. Do not enable `SEED_LOCAL_TEST_ACCOUNTS` in a deployed environment.

For a new SQLite database, create the first administrator from a trusted terminal with `python -m app.bootstrap_admin`. For PostgreSQL, run `python run_local_postgres.py --bootstrap-admin`; it prompts for the database password, then prompts for the admin email and password. These credentials are not written to project files. Admins can then approve user access requests. Approved users can use **Forgot password?** to set their initial password once Google SMTP is configured.

For PostgreSQL and the separate worker, run:

```sh
docker compose up --build
```

To use PostgreSQL already installed on Windows, run `run-local-postgres.bat`. It prompts for the PostgreSQL login and hides the password. If that login can create databases, the launcher creates the empty `issuedesk` database automatically; otherwise, create it in pgAdmin and set its owner to the login you will use. Credentials stay in process memory and are not written to project files. The app creates its tables on startup. Keep the terminal open while using the app; press Ctrl+C there to stop it.

## Configuration

`.env.example` documents supported settings. The app reads only `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_SENDER` and `APP_URL` from a project `.env`; other settings must be set in the process environment. Docker Compose reads `.env` for its environment-variable substitutions. Never commit secrets. Important settings:

| Setting | Purpose |
|---|---|
| `DATABASE_URL` | SQLite locally or PostgreSQL in production. |
| `AUTH_MODE` | `password` for email/password sessions, `easyauth` for Azure-managed sign-in, or `dev` for legacy local preview. |
| `ALLOWED_EMAIL_DOMAIN` | Optional organization-domain restriction. |
| `ADMIN_EMAILS` | Explicit administrator allowlist. |
| `AUTH_SESSION_HOURS` | Lifetime of an application sign-in session (default 12 hours). |
| `RUN_BACKGROUND_WORKERS` | `0` on web instances; `1` only for dedicated worker process. |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | Per-process database connection limits. Set against PostgreSQL capacity and web/worker count. |
| `PORT` | HTTP listen port supplied by the container or hosting platform. |
| `CAPR_MODE` | Fallback mode (`active` or `observe`) until a System Admin saves the shared mode in System Administration. |
| `SLA_TARGETS_APPROVED` | `0` keeps SLA reminders disabled; set to `1` only after the service owner approves targets, calendar, pauses and reopening rules. |
| `AUTO_CLOSE_ENABLED` | `0` disables automatic ticket closure until closure policy is approved. |
| `SMTP_USER`, `SMTP_PASSWORD` | Google Workspace SMTP mailbox and app password for notices and password-reset links. |
| `APP_URL` | Public HTTPS app address used in ticket notices and password-reset links. |
| `GOOGLE_CHAT_WEBHOOK_URL` | Optional operational alerts. |
| `GOOGLE_SHEETS_*` | Optional report sync configuration. |
| `AI_API_URL`, `AI_MODEL`, `AI_API_KEY` | Optional OpenAI-compatible chat-completions service; leave unset to keep AI drafts disabled. |

The example SLA values are provisional calendar-hour figures and require service-owner approval before launch.

### Scaling and load balancing

Ticket assignment uses CAPR (Capacity-Aware Problem Routing). It skips unavailable and at-capacity Ticket Admins, then ranks the eligible category candidates using capacity headroom, skill match, active-ticket deadline pressure, urgency and rotation. The chosen admin and a readable scoring explanation are saved to the ticket. Configure multiple candidates for a category to enable balancing. Set `CAPR_MODE=observe` to record scores while retaining the configured candidate order, or `CAPR_MODE=active` to use the ranking.

Web request balancing is separate. The container and Azure startup command run two Gunicorn/Uvicorn workers per app instance. Azure App Service routes requests across instances after the App Service plan is scaled out; the checked-in deployment script creates a single-instance B1 plan and does not enable autoscale. Increase instance count only after measuring response times and database capacity. Each web worker uses its own bounded SQLAlchemy pool; budget PostgreSQL connections as `(web instances × web workers + background workers) × (DB_POOL_SIZE + DB_MAX_OVERFLOW)`, plus administrative headroom. Keep only one background worker process for scheduled notifications and report sync unless those jobs gain distributed locking.

For local email testing, copy the SMTP entries from `.env.example` into `.env`, then set `SMTP_USER` to the sender mailbox and `SMTP_PASSWORD` to that account's Google app password. Google requires 2-Step Verification for app passwords, and some work or school accounts restrict their use; contact the Workspace administrator if the option is unavailable. Restart the app after changing these values. The Forgot password page shows a warning while SMTP is not configured. Use an approved account's email address on that page; the reset email is sent only to that address.

## Deployment notes

`deploy/azure-deploy.sh` creates the Azure PostgreSQL and web app, disables App Service Easy Auth so the application login can run, sets bounded connection pools and keeps web background workers disabled. Provide `SMTP_USER` and `SMTP_PASSWORD` as environment variables when deploying to enable Google SMTP delivery; the script sets `APP_URL` to the Azure web app address. Deploy `python -m app.worker` separately as one continuous Azure WebJob (or equivalent) using the same package, database and integration settings. Keep worker count limited and watch job backlog, retries, exception queues and database connection waits. The deployment script does not create this worker process automatically.

The five organization departments (Admin, Finance, Procurement, HR and Facilities) are seeded and can be maintained from System Administration. Former programme rows are excluded from new ticket choices; historical tickets keep their stored department. After this update, System Admins should assign employees with an old programme-only account to their current organization department. Configure active Ticket Admins and optional category candidates before ticket intake; without explicit rules, skill and workload scoring still selects from all available Ticket Admins.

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
