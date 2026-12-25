# Routing and reporting release notes

## Department-first assignment

The affected department is both ticket context and the routing boundary. Automatic assignment checks exact department/category routes, then the department default, then available and eligible Ticket Admins in the same department. No automatic cross-department fallback occurs. Candidates are skipped when inactive, unavailable, or already at capacity. Managers can reassign within their department; Directors and System Admins can reassign across the organization while keeping the Ticket Admin in the ticket's department. Every manual ownership change needs a reason; bulk reassignment applies the same target and reason to each selected ticket.

For PostgreSQL, reassignment locks the destination Ticket Admin row before checking capacity. History, audit event, in-app notice, and external notification outbox record are committed with the ownership update. SQLite is supported for local development; SQLite does not provide equivalent row-level locking, so verify concurrent capacity behavior on the PostgreSQL staging database before production.

## Reports and exports

Reports are available to System Admin, Manager and Director roles. Manager results are scoped to their assigned department. The workbook is vendor research and does not add requirements. Week boundaries are Monday through Sunday, and report dates use Asia/Calcutta. Current SLA targets remain provisional.

CSV exports escape spreadsheet formula prefixes and encode data as text. PDF and CSV operational reports include the selected date/filter cohort, workload/capacity, reassignment history and deadline state. Reports are read-only and generated from PostgreSQL. The weekly dashboard wrap-up shows resolved ticket counts by Ticket Admin and appears on Monday after the previous reporting week.

## Database initialization and rollback

The application has no Alembic migration history. At startup it uses SQLAlchemy `create_all` for additive tables and `migrate_schema()` for compatibility updates. The reporting feature adds the `user_notifications` table and a `report_ticket_facts` SQL view. Back up PostgreSQL before upgrading and verify schema creation in staging first.

Rollback means reverting the application build and, only if the new features are being removed, dropping the dependent view before the notification table:

```sql
DROP VIEW IF EXISTS report_ticket_facts;
DROP TABLE IF EXISTS user_notifications;
```

Dropping `user_notifications` deletes outstanding in-app notices. Do not run those statements when reverting only the application version; the additive schema can remain safely in place. Retain audit events and ticket ownership history.

## Sponsor review

The BRD is a draft for stakeholder review. The dashboard integration area is System Admin-only even though BRD 6.1 names Operations alongside System Admin; the approved implementation request selected System Admin-only. Confirm that role interpretation, report retention, owner notification channel and report definitions with the client service owner.
