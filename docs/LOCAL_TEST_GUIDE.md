# Local test guide

Use this guide to sign in and walk through the TNS Help Desk roles. The default local setup uses generated credentials in `issuedesk-fresh.db`; save the credentials printed by the provisioning command. The canned sample accounts below are optional and must not be enabled in production.

## Start the app

Open PowerShell at the repository root:

```powershell
$env:DATABASE_URL = "sqlite:///./issuedesk-fresh.db"
.\.venv\Scripts\python.exe scripts\provision_fresh_local_accounts.py
.\run-local.bat
```

This provisions a fresh account for each role, enables password authentication, and stores app data in `issuedesk-fresh.db`. The provisioning command refuses to overwrite an existing database or users. Keep the terminal open and visit <http://127.0.0.1:8000/login.html>. Press **Ctrl+C** in that terminal to stop the app. If another server already owns port 8000, stop it in its terminal before restarting.

## Test accounts

| Role | Employee ID | Email | Password variable |
|---|---|---|---|
| Employee | TNS-E-001 | `employee.finance@example.org` | `LOCAL_TEST_EMPLOYEE_PASSWORD` |
| Employee | TNS-E-002 | `employee.admin@example.org` | `LOCAL_TEST_EMPLOYEE_2_PASSWORD` |
| Employee | TNS-E-003 | `employee.procurement@example.org` | `LOCAL_TEST_EMPLOYEE_3_PASSWORD` |
| Employee | TNS-E-004 | `employee.hr@example.org` | `LOCAL_TEST_EMPLOYEE_4_PASSWORD` |
| Employee | TNS-E-005 | `employee.facilities@example.org` | `LOCAL_TEST_EMPLOYEE_5_PASSWORD` |
| Ticket Admin | TNS-TA-001 | `manager.test@example.org` | `LOCAL_TEST_TICKET_ADMIN_PASSWORD` |
| Ticket Admin | TNS-TA-002 | `ticket.admin.admin@example.org` | `LOCAL_TEST_TICKET_ADMIN_2_PASSWORD` |
| Ticket Admin | TNS-TA-003 | `ticket.admin.procurement@example.org` | `LOCAL_TEST_TICKET_ADMIN_3_PASSWORD` |
| Manager | TNS-MGR-001 | `supervisor.test@example.org` | `LOCAL_TEST_MANAGER_PASSWORD` |
| Manager | TNS-MGR-002 | `supervisor.admin@example.org` | `LOCAL_TEST_HEAD_ADMIN_PASSWORD` |
| Manager | TNS-MGR-003 | `supervisor.procurement@example.org` | `LOCAL_TEST_HEAD_PROCUREMENT_PASSWORD` |
| Director | TNS-DIR-001 | `director.test@example.org` | `LOCAL_TEST_DIRECTOR_PASSWORD` |
| Director | TNS-DIR-002 | `director.2@example.org` | `LOCAL_TEST_DIRECTOR_2_PASSWORD` |
| System Admin | TNS-SA-001 | `admin@example.org` | `LOCAL_TEST_ADMIN_PASSWORD` |

These optional accounts are created only when `SEED_LOCAL_TEST_ACCOUNTS=1` is set before launching. Copy `.env.example` to `.env` and set your own values for the listed password variables; the seed requires them to create accounts and preserves existing passwords. Never commit `.env` or enable this seed in production. Details and department mapping are in [Local test accounts](LOCAL_TEST_ACCOUNTS.md).

## Walkthrough

1. **Employee:** sign in with Employee ID or email, create an incident and a service request, search Help, and follow ticket updates. Employee ID identifies the requester. The approved department is retained internally for routing and is not shown in the employee workspace.
2. **Ticket Admin:** view the organization queue; investigate assigned work, review priority and SLA cues, add a public reply or internal note, attach supported files, and record resolution before marking the ticket Resolved.
3. **Manager:** view the organization queue, manage lifecycle and attachment access for tickets they raised or tickets in their department, and reassign within their department with a reason. **Director:** monitor organization tickets, manage lifecycle and attachments across departments, and perform oversight reassignment.
4. **System Admin:** review the overall queue and reports, manage account requests and configure routing/availability. Test the unassigned-queue flow when no eligible Ticket Admin exists. Every role has a profile-scoped dashboard: Employee (own tickets), Ticket Admin (assigned tickets), Manager (department tickets), and Director/System Admin (organization tickets). Every role can start and reopen eligible tickets. A successful resolution requires a note and immediately marks the ticket Resolved and Closed; reopening is allowed only within three days of that resolution/closure. Attachment access remains limited to workflow participants, and requester details remain filtered according to role.
5. **Reports:** filter by dates and ticket properties, export CSV/PDF, and review the weekly resolved-ticket totals by Ticket Admin shown to management roles.

For requirement-by-requirement procedures and expected outcomes, use [Acceptance test cases](ACCEPTANCE_TESTS.md). To run the automated checks from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Local password reset email can be tested with Mailpit. See [`.env.example`](../.env.example) for configuration. Google Chat and optional AI require approved staging configuration. SLA timings remain provisional.

## Schema rollout note

The app has no Alembic migration history. Startup creates the additive `user_notifications` table and `report_ticket_facts` SQL view. Back up PostgreSQL and validate startup/schema changes in staging before deployment. Rollback guidance is in [Routing and reporting release notes](ROUTING_REPORTS_RELEASE_NOTES.md).
