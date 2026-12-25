# Local test accounts and employee directory

The default local launcher uses `issuedesk-fresh.db` and does not add these optional accounts. To seed them, copy `.env.example` to `.env`, set a unique value for each listed `LOCAL_TEST_*_PASSWORD` variable, then set `SEED_LOCAL_TEST_ACCOUNTS=1` before launching. The seed requires explicit passwords when creating accounts and preserves existing passwords. Never enable local account seeding in production or commit `.env`.

The local seed creates 14 active accounts: 5 Employees, 3 Ticket Admins, 3 Managers, 2 Directors, and 1 System Admin. IDs are stable across local restarts. In a database seeded with the previous sample set, eight retired sample accounts are disabled (their records and ticket history remain intact).

## Employees

| Employee ID | Name | Department | Email | Password variable |
|---|---|---|---|---|
| TNS-E-001 | Finance Test Employee | Finance | employee.finance@example.org | `LOCAL_TEST_EMPLOYEE_PASSWORD` |
| TNS-E-002 | Admin Department Test Employee | Admin | employee.admin@example.org | `LOCAL_TEST_EMPLOYEE_2_PASSWORD` |
| TNS-E-003 | Procurement Test Employee | Procurement | employee.procurement@example.org | `LOCAL_TEST_EMPLOYEE_3_PASSWORD` |
| TNS-E-004 | HR Test Employee | HR | employee.hr@example.org | `LOCAL_TEST_EMPLOYEE_4_PASSWORD` |
| TNS-E-005 | Facilities Test Employee | Facilities | employee.facilities@example.org | `LOCAL_TEST_EMPLOYEE_5_PASSWORD` |

## Ticket Admins

Ticket Admins are the agents who investigate and resolve assigned tickets.

| Employee ID | Name | Department | Email | Password variable |
|---|---|---|---|---|
| TNS-TA-001 | Finance Ticket Admin | Finance | manager.test@example.org | `LOCAL_TEST_TICKET_ADMIN_PASSWORD` |
| TNS-TA-002 | Admin Department Ticket Admin | Admin | ticket.admin.admin@example.org | `LOCAL_TEST_TICKET_ADMIN_2_PASSWORD` |
| TNS-TA-003 | Procurement Ticket Admin | Procurement | ticket.admin.procurement@example.org | `LOCAL_TEST_TICKET_ADMIN_3_PASSWORD` |

## Managers

Managers oversee queues, can reassign tickets with a reason, and can resolve/close tickets in their department scope with a resolution note.

| Employee ID | Name | Department | Email | Password variable |
|---|---|---|---|---|
| TNS-MGR-001 | Finance Manager | Finance | supervisor.test@example.org | `LOCAL_TEST_MANAGER_PASSWORD` |
| TNS-MGR-002 | Admin Manager | Admin | supervisor.admin@example.org | `LOCAL_TEST_HEAD_ADMIN_PASSWORD` |
| TNS-MGR-003 | Procurement Manager | Procurement | supervisor.procurement@example.org | `LOCAL_TEST_HEAD_PROCUREMENT_PASSWORD` |

## Directors

| Employee ID | Name | Department | Email | Password variable |
|---|---|---|---|---|
| TNS-DIR-001 | Test Director 1 | Admin | director.test@example.org | `LOCAL_TEST_DIRECTOR_PASSWORD` |
| TNS-DIR-002 | Test Director 2 | Finance | director.2@example.org | `LOCAL_TEST_DIRECTOR_2_PASSWORD` |

## System Admin

| Employee ID | Name | Department | Email | Password variable |
|---|---|---|---|---|
| TNS-SA-001 | System Admin | Admin | admin@example.org | `LOCAL_TEST_ADMIN_PASSWORD` |

## Employee directory SQL view

After the launcher seeds the users, run [`employee_directory.sql`](employee_directory.sql) once against the same database. It creates a read-only `employee_directory` view backed by the application's `users` and `departments` tables, with employee ID, name, department and designation plus email and role. This keeps the directory in sync with profile updates. The application's `users` table remains the source of truth for login and role access.

For SQLite, open the project database in `sqlite3` and run `.read docs/employee_directory.sql`. For PostgreSQL, use `psql "$DATABASE_URL" -f docs/employee_directory.sql` or paste the script into pgAdmin Query Tool. Query it with:

```sql
SELECT employee_id, employee_name, employee_department, employee_designation, email, role
FROM employee_directory
ORDER BY employee_department, employee_name;
```
