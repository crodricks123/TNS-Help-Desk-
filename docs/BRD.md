# TNS Help Desk — Organization Workflow Requirements

## Purpose and boundaries

One employee-support service desk serves the whole organization. Every ticket is routed to an available handler in the department responsible for the problem. System Admins stay informed and own routing exceptions. PostgreSQL is authoritative; Google Sheets is optional reporting.

The first release focuses on employee incidents and service requests. It includes a clear lifecycle, searchable help, controlled escalation, workload-aware assignment, visible SLAs, reporting and clear integration boundaries. Enterprise CMDB, autonomous AI decisions, and vendor-specific dependencies are deferred.

## Public product and self-service pages

- The public product page explains employee support, role responsibilities, routing and the ticket lifecycle. Its interactive lifecycle preview is marked **Simulated example** and does not claim to show a live ticket or approved target hours.
- Public help search provides a no-query empty state, topic shortcuts, matching results and a no-results state. Current help articles are labeled **Draft content** until reviewed by the service owner.
- Login, forgot-password and access-request flows remain available. Accounts require System Admin approval, and successful sign-in opens the workspace associated with the account role.
- Terms of Service and Privacy Policy pages describe only the currently documented data practices. Missing controller/contact details, retention and recovery periods, and governing terms are marked **Draft for review**.
- The public page uses the existing TNS India Foundation logo asset and a restrained blue/neutral visual system. Official brand colors or a separate web brand guide were not supplied.

## Roles and permissions

- **Employee**: raises and follows their tickets, searches help and provides information in the ticket conversation. Employee ID, name, designation, email and department are recorded on each ticket.
- **Department Head** (`supervisor`): an employee with a department assignment. Sees and tracks that department's tickets, is copied on notifications, and may reassign tickets within their department with a required reason. Cannot edit ticket status or conversations.
- **Director** (`director`): an employee who can track tickets across departments and reassign handlers with a required reason. Cannot edit ticket status or conversations.
- **System Admin** (`admin`): approves accounts, manages departments and categories, configures routes, monitors all tickets and receives ticket notifications. Handles unassigned routing exceptions.
- **Department Handler** (`manager`, existing application role): works tickets assigned to them in their department; updates status and priority, replies, adds internal notes/files and resolves tickets. Can raise and follow their own tickets.

The System Admin approves all access. Department Head access requires an assigned department; Head and Director access requests capture employee ID and designation. A Department Head can only see its department tickets and route assignments. The Director and System Admin can see all departments.

## Organization and ticket information

The initial organization departments are Admin, Finance, Procurement, HR and Facilities. System Admins may maintain the department list. Programme names from the earlier model are no longer active routing choices; existing historical tickets retain their recorded department text. Employees must be assigned an active organization department before raising a ticket.

Each ticket records:

- Type: Incident or Service Request.
- Problem category, title, details and employee-reported urgency.
- Requester employee ID, name, designation, work email and organization department.
- Assignee, automatic routing explanation, status, priority and SLA timestamps.
- Public conversation, support-only internal notes, files and append-only history.

## Routing and lifecycle

1. The requester searches help and submits an incident or service request with an affected department, category and impact description.
2. The server validates account access, employee details, department and category, then assesses priority from the issue impact.
3. Routing checks a matching department/category rule, then the department's default handler route. If routes are not configured, it considers available handlers belonging only to that department. It never routes a ticket to another department automatically.
4. Inactive, unavailable or at-capacity handlers are excluded. Among eligible handlers, active routing weighs capacity headroom, category skill, existing SLA load and rotation fairness. The assignment and explanation are recorded.
5. If no eligible departmental handler exists, the ticket stays unassigned, System Admins are notified, and System Admin or the Department Head can assign an available handler in that department. Manual reassignment requires a reason and is retained in history and audit records.
6. The requester, assigned handler and System Admin team are notified; the Department Head is copied on ticket notifications. Ticket comments and status updates keep participants informed.
7. Tickets move through New, In Progress, Waiting for Requester, Resolved and Closed. Each change, conversation entry and attachment is tracked. SLA cues, reporting and optional integrations remain visible to authorized users.

## Functional requirements

- One email/password login; password recovery by configured Google Workspace SMTP.
- Admin-approved account access; employees and Department Heads are assigned to a department, while Directors and System Admins have organization-wide oversight.
- Department/category routing with availability, capacity and skill settings; no automatic cross-department assignment; assignments record a human-readable reason.
- CAPR active/observe mode is selectable by a System Admin and stored centrally so all web workers use the same assignment behavior.
- System Admins and Directors see the organization queue; Department Heads see their department; handlers see assigned tickets; employees see tickets they raised.
- Department Handlers and System Admins can work ticket status, priority, replies and internal notes. Department Heads can reassign within their department; Directors and System Admins can reassign organization-wide, each with a required reason.
- Searchable employee knowledge, incident/service-request forms, ticket comments, internal notes, supported file attachments and full history.
- Visible SLA states and deadline cues, department/category/priority workload reporting, and CSV/print export.
- Optional asynchronous email, Google Chat and Google Sheets reporting with clear configuration boundaries.

Open queues resolve in priority order (Critical, High, Normal, Low), oldest first within each priority. The ticket reference, ownership, status, priority, SLA clocks, comments, attachments and changes remain in the database-backed history.

## Security and outstanding service-policy decisions

Authorization is enforced by the API, not by hidden UI controls. Keep sessions, CSRF protection, audit history, PostgreSQL constraints and bounded database pools enabled. Attachment downloads and internal notes require role checks. Reassignment is recorded in history with the actor and reason. CAPR assignment is ticket workload balancing; web-server instance scaling is a separate deployment concern.

Current hour targets are provisional. A service owner must approve business hours, holidays, waiting-time pauses, reopen behavior, retention, backup/recovery, escalation thresholds and production service targets before treating the displayed SLA as a commitment. Autonomous AI and enterprise CMDB behavior are outside this release.
