# Local test guide

Use this guide to sign in and walk through the TNS Help Desk roles. The local test accounts are for development only. They have known passwords and must never be enabled on a client/production deployment.

## Start with password login

Open a new PowerShell terminal at the repository root:

```powershell
cd "C:\Users\Admin\Downloads\issue-desk-azure (1)\issue-desk-azure"
$env:DATABASE_URL = "sqlite:///./issuedesk-local-test.db"
.\run-local.bat
```

This uses the project's `.venv\Scripts\python.exe`, sets password authentication, seeds the test accounts and keeps the test data in `issuedesk-local-test.db`. It does not need the Windows `python` command, Google SMTP, or a cloud database. Keep the terminal open while using the app. Open <http://127.0.0.1:8000/login.html>. Press **Ctrl+C** in that terminal to stop it.

If the launcher says a server is already running with another auth mode, switch to that server's terminal and press **Ctrl+C**, then run the command above again. A server started with `AUTH_MODE=dev` will not accept the email/password login form. For local client-style review, use this guide's password launcher.

## Test logins

| Role | Email | Password | Start here |
|---|---|---|---|
| System Admin | `admin@example.org` | `Admin1234567` | Reports & overview; System administration |
| Employee — Finance | `employee.finance@example.org` | `FinanceEmployee123` | Finance requester workflow |
| Employee — Admin | `employee.admin@example.org` | `EmployeeAdmin123` | Admin requester workflow |
| Employee — Procurement | `employee.procurement@example.org` | `EmployeeProcure123` | Procurement requester workflow |
| Employee — HR | `employee.hr@example.org` | `EmployeeHR123456` | HR requester workflow |
| Employee — Facilities | `employee.facilities@example.org` | `EmployeeFacilities123` | Facilities requester workflow |
| Department Handler — Finance | `manager.test@example.org` | `TicketAdmin123` | Finance tickets |
| Department Handler — Admin | `ticket.admin.admin@example.org` | `AdminDept123456` | Admin department tickets |
| Department Handler — Procurement | `ticket.admin.procurement@example.org` | `Procurement123` | Procurement tickets |
| Department Handler — HR | `ticket.admin.hr@example.org` | `HRAdmin123456` | HR tickets |
| Department Handler — Facilities | `ticket.admin.facilities@example.org` | `Facilities123` | Facilities tickets |
| Department Head (Finance) | `supervisor.test@example.org` | `Manager123456` | Finance department queue; reassign with a reason |
| Director | `director.test@example.org` | `Director123456` | Organization ticket queue; oversight and reassignment |

The five Department Handler accounts are seeded with one handler per department, a default route, capacity and availability. The five Employee accounts let you test profile-bound department context across all five departments. In local test seeding, the email suffix (`.finance`, `.admin`, `.procurement`, `.hr` or `.facilities`) is looked up against the department table and saved to the employee profile; the seeded employee ID also includes that department. At sign-in, the app reads the saved profile department. In production, assign department from the approved employee profile/ID rather than inferring it from an email address. Passwords are installed when each account is first created and resets persist across app restarts. To restore initial credentials, create a fresh local test database. Department/category route, availability, workload and capacity guide assignment within the affected department; no eligible handler leaves a visible unassigned ticket for System Admin or Department Head reassignment.

## Local password reset email

Copy `.env.example` to `.env`, then start Mailpit in a separate terminal with `docker run --name issuedesk-mailpit --rm -p 1025:1025 -p 8025:8025 axllent/mailpit` and open <http://localhost:8025>. Request **Forgot password?** on the login page and open the reset message there. The link expires after 30 minutes and is single-use. Saving a new password writes its hash to the selected database and revokes that account's active sessions.

## Suggested feature walkthrough

1. **Employee:** submit both an Incident and a Service Request. The employee ID, name, designation, email and department come from the signed-in profile. Search Help articles first, then use Ticket queue to follow submissions.
2. **Department Handler:** open assigned work, change status/priority, add a public reply, an internal note and a supported attachment. Internal notes should not appear in the Employee view.
3. **Department Head:** sign in as the Finance head, raise a ticket as an employee, review Finance tickets and reassign only within Finance. **Director:** track all departments and reassign within the ticket department. Neither role edits ticket work or another requester's conversation.
4. **System Admin:** review queue, reports and access requests; inspect department/category routing and CAPR mode; enable/disable Department Handler availability to see the unassigned path.
5. **Public pages:** review product overview, help search, access request, forgot password, Terms and Privacy. Help and legal content remains marked as draft where client review is needed.
6. **Reports and exports:** use the report page to select weekly, monthly or custom periods and filter by department, category, priority, status, Department Handler, ownership state, deadline state and search. Compare reported raised-ticket totals with the filtered queue. Export the report CSVs and workbook; test formula-like text using a staging ticket. Integration status is visible only to System Admins.

For the detailed requirement-by-requirement procedure, expected outcomes and evidence fields, use [Acceptance test cases](ACCEPTANCE_TESTS.md). To run the automated API and role checks from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Google Chat, Sheets sync and optional AI require approved staging credentials/configuration. Local password reset email uses Mailpit as described above. Current SLA numbers are provisional and are not a client commitment. Items in the acceptance plan and client handoff require review before client approval.

## Schema rollout note

The app has no Alembic migration history. Startup creates the additive `user_notifications` table and `report_ticket_facts` SQL view. Back up PostgreSQL and validate startup/schema changes in staging before deployment. Rollback guidance is in [Routing and reporting release notes](ROUTING_REPORTS_RELEASE_NOTES.md).
