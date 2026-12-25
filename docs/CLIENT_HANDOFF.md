# TNS Help Desk — Client Handoff

**Prepared:** 28 October 2026  
**Reference:** TNS Help Desk BRD v1.6 (draft for stakeholder review) and Help Desk Platform Comparison workbook  
**Delivery status:** Demonstration and stakeholder review; production approval is pending

## What this project delivers

TNS Help Desk is a single employee-support workspace for incidents and service requests across Admin, Finance, Procurement, HR and Facilities. Every ticket is routed to an available handler in its affected department. System Admins stay informed; Managers oversee their own department, and Directors track the whole organization.

The project includes:

- Email and password sign-in, approved access requests, password recovery, role-specific permissions and employee profiles.
- Employee self-service help search and ticket submission with incident or service-request type, category, details and urgency.
- Department/category handler routing, availability, capacity and skills, CAPR active/observe modes, priority-first queues, explainable assignment and a System Admin unassigned-ticket path.
- The New, In Progress, Waiting, Resolved and Closed ticket lifecycle; ticket conversations, support-only notes, attachments and activity history.
- Queue filters for category, priority, assignee, ownership and deadline; single and bulk reassignment with reason, audit/history and owner notices.
- Weekly, monthly and custom operational reports, filters, downloadable CSV/PDF output, and a previous-week resolution summary by Ticket Admin.
- PostgreSQL as the production record and asynchronous email/chat notification workers.
- Public product, help, login, access-request, password-recovery, privacy and terms pages. Help articles and legal copy are visibly marked as drafts where owner review is outstanding.

## Scope and decisions

The BRD is version 1.6 and marked **draft for stakeholder review**. Its Should and Could items (FR-19 through FR-27) require sponsor approval before they enter delivery scope. This handoff does not imply that those items have been approved.

| Area | Current project position | Client action |
|---|---|---|
| Must requirements (FR-01–16) | The project implements the main account, ticket, routing, access-control, reporting and integration workflows described in the BRD. Verify against the acceptance checklist below in the client environment. | Confirm role definitions, candidate/skill data and operational configuration. |
| CAPR observe mode (FR-17) | Available as an administrator setting; active/observe choice is shared in the database. | Review observe results and approve scoring/weights before relying on active assignment. |
| Optional integrations (FR-18) | Email and Google Chat are configuration-dependent. | Supply approved credentials and endpoints through the deployment secret store; nominate owners for failure review. |
| Saved views and canned replies (FR-19–20) | Not represented as approved first-release scope. | Sponsor to approve, defer or reject each feature. |
| Resolution and closure gates (FR-21) | The API requires a resolution note; resolving immediately records both Resolved and Closed. Requesters may resolve their own tickets, and the assigned Ticket Admin, same-department Manager, Director, or System Admin can resolve tickets they handle. Unrelated users cannot resolve another user's ticket. Every role can manage lifecycle status for visible tickets. Reopening is allowed only within three days of resolution/closure; attachment access remains limited to workflow participants. | Confirm the reopen policy and automatic closure grace period; accept the implemented role and status gates in staging. |
| Event/time rules and SLA calendar (FR-22–23) | Current workflow reminders and provisional SLA cues do not constitute the BRD's configurable rule engine or business calendar. | Service owner to define calendar, pauses, thresholds and escalation policy; sponsor to approve rule-engine scope. |
| Help article management (FR-24) | Public help search is present; article owner/review workflow and feedback are not yet implemented. Content remains draft. | Service owner to review articles and approve editorial ownership and review cadence. |
| Request catalog and CSV/config migration (FR-25–27) | Not represented as approved first-release scope. | Sponsor to approve, defer or reject each feature. |
| Fixed event processing and rule firing log (FR-28) | Ticket handling and asynchronous outbox work exist, but a general configurable rule inventory/firing log is not present. | Confirm whether this requirement is in the release; define audit and rule behavior before build. |

The BRD's comparison workbook is market research and rationale. Vendor descriptions are not TNS requirements or guarantees about private vendor architecture. PostgreSQL remains the proposed authoritative data store; vendor-specific dependencies, enterprise CMDB and autonomous AI decisions remain outside the initial release.

## Production approval items

The following decisions are still open in BRD section 7.2. Until the service owner approves them, displayed SLA targets are provisional and must not be communicated as service commitments.

- Business hours, timezone and holiday calendar.
- Which statuses pause or resume response and resolution clocks.
- Reopen eligibility, role and time window; behavior after closure.
- Retention and deletion periods for tickets, attachments and history.
- Backup frequency/retention and recovery objectives.
- Escalation thresholds, recipients and operating ownership.
- Production response and resolution targets.
- Expected ticket volume and concurrent-user estimates for capacity planning.

Before production, also confirm the recommended technology stack in BRD section 5.8, name the service and operations owners, review privacy/terms copy and access policies, configure Managers, Ticket Admins and department/category routes, and exercise the approved acceptance criteria in the target environment. Configure PostgreSQL, TLS/host settings, SMTP, optional integrations, secret storage, monitoring and backups for the selected hosting environment. Keep background workers on the dedicated worker process as documented in the project README.

## Client acceptance walkthrough

Run these checks with client-approved test accounts and representative categories in a staging environment. Record the build, environment, tester, result and evidence for each item.

1. Request access, approve it as System Admin, set the role and employee department, and confirm sign-in and password recovery behavior.
2. Confirm an employee without an active department cannot submit a ticket; submit both an incident and a service request with valid data.
3. Configure department/category routes and handler availability/capacity. Confirm tickets never route outside their affected department; an unavailable department leaves a visible exception and notifies System Admins.
4. Sign in as Employee, Manager, Ticket Admin, Director and System Admin. Confirm every role can view organization tickets, while requester details and internal notes follow their privacy rules.
5. Work a ticket through the supported lifecycle; verify every role can start and reopen visible tickets, resolution immediately marks the ticket both Resolved and Closed, and reopening is rejected at or after three days from resolution/closure. Verify requesters self-resolve their own tickets and workflow handlers resolve only tickets they handle, all with resolution notes. Check that attachments and attachment history are hidden from unrelated users and download returns 404.
6. Open each role's dashboard and confirm its counts are scoped to the requester, assigned Ticket Admin, Manager's department, or organization according to that profile.
6. Reassign as Manager within their department, then as Director or System Admin to a Ticket Admin in the affected department with a reason; confirm oversight roles cannot change Ticket Admin work or edit the conversation and the reason appears in history.
7. Review queue filters and single/bulk reassignment. Compare weekly, monthly and custom reports with the same filtered ticket cohort; download CSV/PDF reports and review the Monday weekly wrap-up counts by Ticket Admin.
8. Disable or misconfigure an optional integration in staging; confirm ticket handling continues and the failure is visible to an administrator.
9. Verify help, privacy and terms pages show draft labels until their owners approve the content.

Do not mark the Should/Could acceptance criteria (AC-12–15) accepted until their corresponding scope and implementation have been approved and delivered.

## Project entry points

- `README.md` — local run, configuration, deployment shape and operational notes.
- `docs/BRD.md` — repository copy of the functional workflow and product boundaries.
- `docs/WORKFLOW.md` — ticket lifecycle and integration boundaries.
- `docs/ARCHITECTURE.md` and `docs/PROJECT_GUIDE.md` — implementation structure and contribution conventions.
- `app/static/` — public pages and signed-in workspace.
- `app/api/` — authentication, ticket, routing, reporting and administration APIs.

## Sign-off record

| Approver | Name | Decision / conditions | Date |
|---|---|---|---|
| Sponsor / service owner |  |  |  |
| Department leaders |  |  |  |
| System Admin lead |  |  |  |
| Ticket Admin lead |  |  |  |
| IT and security lead |  |  |  |
| Development lead |  |  |  |
| QA lead |  |  |  |
| Operations owner |  |  |  |
