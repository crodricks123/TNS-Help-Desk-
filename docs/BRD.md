# TNS Help Desk — Organization Workflow Requirements

## Purpose and boundaries

One employee-support service desk serves the whole organization. Every ticket is routed to an available handler in the department responsible for the problem. System Admins stay informed and own routing exceptions. PostgreSQL stores authoritative ticket and reporting data.

The first release focuses on employee incidents and service requests. It includes a clear lifecycle, searchable help, controlled escalation, workload-aware assignment, visible SLAs, reporting and clear integration boundaries. Enterprise CMDB, autonomous AI decisions, and vendor-specific dependencies are deferred.

## Public product and self-service pages

- The public product page explains employee support, role responsibilities, routing and the ticket lifecycle. Its interactive lifecycle preview is marked **Simulated example** and does not claim to show a live ticket or approved target hours.
- Public help search provides a no-query empty state, topic shortcuts, matching results and a no-results state. Current help articles are labeled **Draft content** until reviewed by the service owner.
- Login, forgot-password and access-request flows remain available. Accounts require System Admin approval, and successful sign-in opens the workspace associated with the account role.
- Terms of Service and Privacy Policy pages describe only the currently documented data practices. Missing controller/contact details, retention and recovery periods, and governing terms are marked **Draft for review**.
- The public and authenticated pages use the existing TNS India Foundation logo asset and the organization-selected `#8B008B` magenta/plum design system. Device and browser targets are recorded in [Web design and device compatibility](WEB_DESIGN.md).

## Roles and permissions

Every account has an Employee identity and employee profile. Its single assigned access role controls additional capabilities. The standard Employee access role provides common self-service; Ticket Admin, Manager, Director and System Admin provide the specific support and administration capabilities below.

- **Employee** (`employee`): requests access, searches help, raises tickets, views tickets organization-wide and manages lifecycle actions and attachments for tickets they raised. Employee ID is the employee-facing ticket identity; department names are hidden from employee views.
- **Ticket Admin** (`manager`): the assigned support agent. Views tickets organization-wide; works assigned tickets in their department, reviews priority and SLA cues, updates status and priority, replies, adds internal notes/files, and records a resolution note before marking a ticket Resolved. Cannot manually assign tickets.
- **Manager** (`supervisor`): an employee with department oversight. Views tickets organization-wide and manages lifecycle actions and attachments for tickets they raised or tickets in their department. May reassign tickets within their department with a required reason. The Manager does not take over Ticket Admin work.
- **Director** (`director`): employee with organization-wide ticket visibility. Monitors queues, manages ticket lifecycle and attachment access organization-wide, and reassigns to an eligible Ticket Admin with a required reason.
- **System Admin** (`admin`): approves access and assigns roles/departments; manages categories, Ticket Admin availability/capacity and routing; monitors all tickets; handles unassigned routing exceptions; and manages lifecycle and attachment access organization-wide.

The System Admin approves all access. Employee, Ticket Admin and Manager accounts require an assigned department. Manager requests require employee ID and designation. Every authenticated role can view tickets across departments; requester details and internal notes remain subject to role-based privacy rules. Lifecycle actions and attachment metadata/downloads are restricted to workflow participants: requester, assigned Ticket Admin, same-department Manager, Director or System Admin. A Manager's department boundary applies to both pipeline access and reassignment. Existing role keys remain unchanged for compatibility.

The Employee baseline applies to every access role: create tickets and view organization tickets. Lifecycle actions and attachment access are limited to tickets in each user's workflow as listed above. API authorization is authoritative; role-specific interface controls are only a convenience.

Access requests capture employee ID, name, designation and work email. A System Admin assigns the department during approval. Department data remains available internally for ticket routing and administration.

## Organization and ticket information

The initial organization departments are Admin, Finance, Procurement, HR and Facilities. System Admins may maintain the department list. Programme names from the earlier model are no longer active routing choices; existing historical tickets retain their recorded department text. Employees must be assigned an active organization department before raising a ticket.

Each ticket records:

- Type: Incident or Service Request.
- Problem category, title, details and employee-reported urgency.
- Requester employee ID, name, designation, work email and organization department.
- Assignee, automatic routing explanation, status, priority and SLA timestamps.
- Public conversation, support-only internal notes, files and append-only history.

## Routing and lifecycle

1. The Employee requests account access. A System Admin approves and assigns the role and department. The user signs in with Employee ID or email and searches the knowledge base/FAQs.
2. If self-help does not resolve the issue, the Employee submits an incident or service request with category, title, description, urgency and optional attachment. The service validates employee details and creates a tracked ticket.
3. Category-based routing selects an active, available Ticket Admin with capacity from the ticket's affected department. Sequential mode (the default) tries candidates in configured order and skips unavailable or full admins; active mode optionally ranks by skills, workload, urgency and deadline pressure. It records the assignment reason. No automatic cross-department assignment is allowed.
4. If no eligible Ticket Admin is available, the ticket stays visible in the unassigned queue and alerts the support/System Admin team. A System Admin manually assigns an available Ticket Admin in that same department. Manager/Director reassignment requires a reason and is recorded in the ticket history and audit log.
5. The Ticket Admin reviews priority and SLA deadline cues, investigates and updates the ticket. The Employee can add information. System Admins remain informed; the affected Manager is copied on notifications. Email/Google Chat delivery is asynchronous.
6. Before marking the ticket Resolved, the assigned Ticket Admin or a System Admin must record a resolution note in the ticket history. A workflow participant (requester, assigned Ticket Admin, same-department Manager, Director or System Admin) may close the ticket after resolution. Closure notifies the Employee and updates audit history and reports.

## Functional requirements

- Password login accepts Employee ID or email; password recovery uses configured Google Workspace SMTP.
- Admin-approved account access; employees and Managers are assigned to a department, while Directors and System Admins have organization-wide oversight.
- Department/category routing with availability, capacity and skill settings; no automatic cross-department assignment; assignments record a human-readable reason.
- Sequential/active/observe assignment mode is selectable by a System Admin and stored centrally so all web workers use the same assignment behavior. Sequential fallback is the default.
- Every authenticated role can view the organization queue; role-based requester-detail and internal-note privacy remains enforced.
- Assigned Ticket Admins and System Admins can work ticket status, priority, replies and internal notes. A requester may resolve their own ticket, and other workflow participants—the assigned Ticket Admin, same-department Manager, Director, or System Admin—may resolve tickets they handle, all with a required resolution note. Unrelated employees, unassigned Ticket Admins, and out-of-department Managers cannot resolve another user's ticket. Every role can manage lifecycle status for visible tickets, while attachment access remains limited to workflow participants. Managers can reassign within their department; Directors can reassign organization-wide, while all reassignment targets must remain in the affected ticket department. Manual reassignment requires a reason.
- A resolution note is required to resolve a ticket. Successful resolution marks it both Resolved and Closed immediately and records resolution and closure timestamps. Reopening is permitted for three days from resolution/closure.
- Searchable employee knowledge, incident/service-request forms, ticket comments, internal notes, supported file attachments and full history.
- Visible SLA states and deadline cues, department/category/priority workload reporting, and downloadable CSV/PDF exports.
- A weekly wrap-up that shows resolved ticket counts by Ticket Admin, with a Monday pop-up summarizing the previous week.
- Optional asynchronous email and Google Chat notifications with clear configuration boundaries.

Open queues resolve in priority order (Critical, High, Normal, Low), oldest first within each priority. The ticket reference, ownership, status, priority, SLA clocks, comments, attachments and changes remain in the database-backed history.

## Security and outstanding service-policy decisions

Authorization is enforced by the API, not by hidden UI controls. Keep sessions, CSRF protection, audit history, PostgreSQL constraints and bounded database pools enabled. Attachment downloads and internal notes require role checks. Reassignment is recorded in history with the actor and reason. CAPR assignment is ticket workload balancing; web-server instance scaling is a separate deployment concern.

Current hour targets are provisional. A service owner must approve business hours, holidays, waiting-time pauses, reopen behavior, retention, backup/recovery, escalation thresholds and production service targets before treating the displayed SLA as a commitment. Autonomous AI and enterprise CMDB behavior are outside this release.
