# Codebase architecture

## Folder layout

```text
app/
  api/                  HTTP route groups and API serialization
    __init__.py         /api router composition
    system.py           health, auth config, profile and department endpoints
    routing.py          department/category handler routes
    tickets.py          ticket intake, queues, comments and triage endpoints
    admin.py            dashboard, access administration and Sheets operations
    common.py           API response serialization and shared query helpers
  static/
    *.html              browser pages
    css/styles.css      application styles
    js/
      api-client.js     shared fetch, response parsing and API errors
      state.js          shared browser application state
      app.js            main page orchestration and event handling
      login.js          email/password sign-in
      forgot-password.js, reset-password.js  password recovery flow
      request-access.js account request page (admin approval required)
      components/       reusable presentation fragments
  auth.py               trusted identity resolution and API access checks
  config.py             environment-backed runtime configuration
  db.py                 SQLAlchemy engine, sessions and compatibility migration
  models.py             relational persistence models
  notifier.py           SMTP and Google Chat adapters
  priority.py           local priority assessment rules
  schemas.py            API request validation models
  sheets_sync.py        Google Sheets outbox worker and adapter
  sla.py, workflow.py   SLA calculations and automated ticket lifecycle
docs/                   requirements, workflow, project and architecture guides
integrations/           optional external integration code
tests/                  isolated automated test suite
```

## Request boundaries

The browser talks to `/api/*` through `IssueDeskApi` in `static/js/api-client.js`. The client normalizes API paths, adds the local development identity only when present, parses JSON errors consistently, and converts network failures into actionable messages. It never decides which tickets a user is authorized to see; the API and `auth.py` enforce those rules.

`app/api/__init__.py` composes independent FastAPI routers. Add a new endpoint to the closest domain router (or add a new router module for a new domain) and include that router in the composition. Keep URL schemas and HTTP-specific request/response concerns in `schemas.py` and route modules. Put reusable workflows or calculations in a service module rather than calling one route handler from another.

## Browser state and presentation

`static/js/state.js` owns the shared in-memory app state and the small compatibility aliases used by the current page controller. Browser storage is accessed through `IssueDeskStorage`; do not read local storage directly elsewhere. Keep pure repeated display fragments in `static/js/components/`, and keep network calls in the shared API client. HTML remains the page shell; JavaScript owns interactions and CSS owns presentation.

For larger UI changes, prefer adding a focused feature module and passing state/data into its render or action functions. Avoid adding new globals to `app.js` or calling `fetch` directly from a page script.

## Configuration and secrets

Runtime values are read in `config.py` from environment variables. `.env.example` documents local configuration; it contains placeholders only. Do not commit `.env`, credentials, connection strings, webhook URLs, or real user data. Deployment injects secrets through protected App Service settings or a secret store. Invalid numeric settings fail at startup with the setting name and expected shape.

Organization departments, categories, statuses and provisional priority targets are code-owned defaults in `config.py`; environment values configure deployments and integrations. Do not use environment variables to supply arbitrary executable behavior. CAPR has two modes: `active` ranks and assigns eligible handlers in the affected department (the current default), while `observe` records scores and retains configured candidate order. A System Admin can save the mode in the shared `runtime_settings` table; `CAPR_MODE` is the fallback until an override exists. Assignment capacity controls ticket workload; Gunicorn workers and Azure App Service instances handle HTTP concurrency separately.

## Persistence and background work

The relational database is authoritative. `db.get_db` creates request-scoped sessions and rolls back on handler failures. Employee, Department Head, Director, System Admin and handler access are enforced separately; ticket routing is constrained to the affected department; exact category routes and a department default are considered before the available same-department fallback. Tickets retain department and category snapshots for reporting. Ticket files are stored as database binary data with per-file and per-ticket limits. A ticket and its Sheets outbox entry are committed together. Email, Chat and Sheets are adapters outside the request's source-of-truth transaction. Optional AI drafts use an explicitly configured OpenAI-compatible HTTPS endpoint and require an assigned Department Handler action; internal notes are excluded from prompts. Web instances set `RUN_BACKGROUND_WORKERS=0`; a limited `python -m app.worker` process handles durable jobs. PostgreSQL pool size and overflow are explicitly bounded per process. Do not put external network calls inside a database transaction.

## Error handling

- Raise `HTTPException` for expected API conditions with an appropriate status code and a safe user-facing message.
- Pydantic schemas validate input before domain work starts.
- The API returns a consistent validation envelope; unexpected failures are logged server-side and return a generic 500 message without tracebacks or credentials.
- The browser API client handles network errors, non-JSON responses, validation errors, and server errors in one place. UI actions should surface the returned message and restore disabled controls in `finally` blocks.
- Background integrations must catch/log operational failures so an email or spreadsheet outage cannot roll back a committed ticket.

## Naming and import rules

- Python modules/functions/variables use `snake_case`; classes use `PascalCase`; constants use `UPPER_SNAKE_CASE`.
- JavaScript modules/functions/variables use `camelCase`; constructors/classes use `PascalCase`; constants use `UPPER_SNAKE_CASE` only for fixed policy maps.
- Import dependencies from lower-level modules into higher-level modules: models/config/services → API → application entrypoint. Do not import API route modules from services or UI code.
- Use explicit module names and avoid aliases that obscure a domain term.
