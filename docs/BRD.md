# TNS Help Desk — Organization Workflow Requirements

## Purpose and boundaries

One employee-support service desk serves the whole organization. Each ticket records the employee's organization department for reporting and context, but ownership routes across the organization by problem category. PostgreSQL is authoritative; Google Sheets is optional reporting.

The first release focuses on employee incidents and service requests. It includes a clear lifecycle, searchable help, controlled escalation, workload-aware assignment, visible SLAs, reporting and clear integration boundaries. Enterprise CMDB, autonomous AI decisions, and vendor-specific dependencies are deferred.

## Public product and self-service pages

- The public product page explains employee support, role responsibilities, routing and the ticket lifecycle. Its interactive lifecycle preview is marked **Simulated example** and does not claim to show a live ticket or approved target hours.
- Public help search provides a no-query empty state, topic shortcuts, matching results and a no-results state. Current help articles are labeled **Draft content** until reviewed by the service owner.
- Login, forgot-password and access-request flows remain available. Accounts require System Admin approval, and successful sign-in opens the workspace associated with the account role.
- Terms of Service and Privacy Policy pages describe only the currently documented data practices. Missing controller/contact details, retention and recovery periods, and governing terms are marked **Draft for review**.
- The public page uses the existing TNS India Foundation logo asset and a restrained blue/neutral visual system. Official brand colors or a separate web brand guide were not supplied.

## Roles and permissions

- **System Admin**: approves accounts, sets roles, maintains departments/categories/routing rules, assigns or reassigns ticket ownership, and reviews audit, SLA, workload and integration reports.
- **Agent / Ticket Admin**: department specialists available for problem-category routing. They can view tickets assigned to them and tickets they raised. They can work assigned tickets by changing status and priority, replying publicly, adding internal notes and attachments.
- **Manager**: can view the organization-wide ticket queue, monitor progress and reassign tickets to an active, available Ticket Admin. Managers cannot change ticket status or edit ticket conversations.
- **Employee**: submits and follows tickets raised under their account; can search help and add information to their own ticket conversation.
- **Director**: can view the organization-wide ticket queue, monitor progress and reassign tickets to an active, available Ticket Admin. Directors cannot change ticket status or edit ticket conversations.

The database/API role values are `admin` (System Admin), `manager` (Agent / Ticket Admin), `supervisor` (Manager), `director`, and `employee`. The UI presents the role names above. Managers and Directors are distinct from Agents / Ticket Admins: they review the full queue and can reassign work, while Agents / Ticket Admins work their assigned queue.

## Organization and ticket information

The initial organization departments are Admin, Finance, Procurement, HR and Facilities. System Admins may maintain the department list. Programme names from the earlier model are no longer active routing choices; existing historical tickets retain their recorded department text. Employees must be assigned an active organization department before raising a ticket.

Each ticket records:

- Type: Incident or Service Request.
- Problem category, title, details and employee-reported urgency.
- Requester employee ID, name, designation, work email and organization department.
- Assignee, automatic routing explanation, status, priority and SLA timestamps.
- Public conversation, support-only internal notes, files and append-only history.

## Routing and lifecycle

1. The employee searches self-service articles and submits an incident or service request with a category and impact details.
2. The server validates the employee account, department, ticket fields and category, then estimates priority from the ticket details.
3. For the problem category, the server considers explicit System Admin configured Agent / Ticket Admin candidates. If no category candidates are set, it matches Ticket Admin category skills; if no skills match, all available Ticket Admins are considered.
4. Ineligible or unavailable agents and agents at capacity are skipped. In active CAPR mode, the assignment score considers open workload and capacity headroom, category skills, urgency, SLA deadline pressure and rotation fairness. The stored explanation makes each assignment understandable. In observe mode, scores are recorded while the configured candidate order is retained.
5. If no eligible agent exists, the ticket remains visible as unassigned and a System Admin can assign it. The employee and the relevant support administrators receive notifications.
6. The assigned Ticket Admin works the issue through New, In Progress, Waiting for Requester, Resolved and Closed. Employees can provide additional information in the ticket conversation. Meaningful changes and comments are retained in ticket history.
7. The app shows response/resolution deadline cues, status filters and operational reports. Email, optional chat and optional Sheets reporting are handled outside the ticket transaction and do not block ticket handling.

## Functional requirements

- One email/password login; password recovery by configured Google Workspace SMTP.
- Admin-approved account access; employees get a department, support staff are organization-wide.
- Global category routing with availability, capacity and skill settings; assignments record a human-readable reason.
- CAPR active/observe mode is selectable by a System Admin and stored centrally so all web workers use the same assignment behavior.
- Cross-organization ticket visibility for System Admins, Managers and Directors. Ticket Admins see tickets assigned to them and tickets they raised; employees see tickets they raised.
- Ticket Admins and System Admins can work ticket status, priority, replies and internal notes. Managers and Directors can reassign to active, available Ticket Admins, with a required reason, but cannot edit ticket work or conversations.
- Searchable employee knowledge, incident/service-request forms, ticket comments, internal notes, supported file attachments and full history.
- Visible SLA states and deadline cues, department/category/priority workload reporting, and CSV/print export.
- Optional asynchronous email, Google Chat and Google Sheets reporting with clear configuration boundaries.

## Security and outstanding service-policy decisions

Authorization is enforced by the API, not by hidden UI controls. Keep sessions, CSRF protection, audit history, PostgreSQL constraints and bounded database pools enabled. Attachment downloads and internal notes require role checks. Reassignment is recorded in history with the actor and reason. CAPR assignment is ticket workload balancing; web-server instance scaling is a separate deployment concern.

Current hour targets are provisional. A service owner must approve business hours, holidays, waiting-time pauses, reopen behavior, retention, backup/recovery, escalation thresholds and production service targets before treating the displayed SLA as a commitment. Autonomous AI and enterprise CMDB behavior are outside this release.
