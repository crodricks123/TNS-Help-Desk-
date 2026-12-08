# Department-routed help desk workflow

Every ticket is owned by the department responsible for the problem. System Admins remain informed on every ticket and handle routing exceptions. The Director can track tickets across departments. The Department Head is an employee with additional oversight and reassignment access for their department.

```mermaid
flowchart TD
    E[Employee, Department Head or Director signs in] --> A{Approved account?}
    A -- No --> R[Request access; System Admin approves role and department]
    R --> A
    A -- Yes --> K[Search help articles]
    K -->|Still needs help| T[Raise incident or service request]
    T --> V[Validate employee details, affected department, category and impact]
    V --> P[Assess priority from impact rules]
    P --> D{Department and category route}
    D -->|Available handler with capacity| S[Assign within affected department]
    D -->|No eligible handler| U[Keep unassigned; alert System Admin team]
    U --> M[System Admin or Department Head assigns an available handler in that department]
    M --> S
    S --> DB[Save ticket, owner, priority, SLA clocks and history in PostgreSQL]
    DB --> N[Notify requester, handler and System Admin team; copy Department Head]
    N --> Q[Work queue ordered Critical, High, Normal, Low; oldest first within priority]
    Q --> C[Comments, attachments, status changes and audit history]
    C --> L[New -> In progress -> Waiting -> Resolved -> Closed]
    L --> F[Requester tracks own ticket; Head tracks department; Director tracks organization]
    SA[System Admin configures departments, handlers, categories and backup routes] -.-> D
    H[Department Head reviews department queue and reassigns with reason] -. audited .-> M
    DI[Director monitors all departments and reassigns with reason] -. audited .-> M
```

## Roles and responsibility

- **Employee** (`employee`): raises tickets, searches help, follows their own tickets, and adds information to their conversation. Employee ID, name, designation, email and department are captured from the approved account.
- **Department Head** (`supervisor`): remains an employee with their own employee profile and ticket access. The head sees the department queue, receives ticket notifications, and can reassign an issue to another active, available handler in that same department when the current handler is unavailable. The head cannot change ticket status or edit the handler's conversation.
- **Director** (`director`): remains an employee and can raise a ticket for an organization department, monitor tickets across the organization, and reassign ownership with a recorded reason. Ticket work and conversation remain with the assigned handler.
- **System Admin** (`admin`): provisions accounts, configures departments, categories and routes, sees every ticket, receives notifications on every new ticket and ticket update, and handles unassigned routing exceptions.
- **Department handler** (existing `manager` account role): works the assigned departmental queue. Handler actions include status and priority updates, employee replies, internal notes, attachments and resolution. Handlers can also raise their own tickets.

New employee access requests for Department Head and Director roles collect employee ID and designation. A Department Head must be assigned a department. The System Admin approves access and confirms that department before the user can exercise department-level rights.

## Intake, routing and exception handling

1. The requester searches help, selects the affected department, incident or service-request type, problem category, and describes the impact.
2. The server validates the account, employee profile, department and category. It calculates a priority from impact phrases and keeps the requester-reported priority for comparison.
3. Routing first checks configured rules for the exact department and category, then that department's default route. If no route is configured, only available handlers assigned to that department are considered. Other departments are never used as an automatic fallback.
4. The router excludes inactive, unavailable and at-capacity handlers. In active mode it chooses by capacity headroom, category skill, deadline load and rotation fairness. The ticket stores the selected owner and a human-readable reason.
5. If no handler is eligible, the ticket remains visible in the unassigned queue. System Admins are notified and can assign an available handler. The Department Head can reassign within their own department. Every manual change requires a reason and is stored in ticket history and the audit log.
6. The system notifies the requester, assigned handler, System Admin team, and Department Head. The Department Head is copied on ticket email updates; internal notes are not sent to employees.

## Priority resolution order

Priority is assessed as **Critical**, **High**, **Normal**, or **Low**. Open queues sort by priority first, then oldest ticket first within each priority. The priority determines the response and resolution deadline cues shown on ticket cards. A handler can override the assessed priority with a mandatory explanation; the old value and reason remain in history. Priority rules and hour targets are operational defaults and need service-owner approval before they are treated as commitments.

## Tracking and lifecycle

Each ticket has a stable reference and is recorded in PostgreSQL with requester snapshot, affected department, category, priority, current owner, routing reason, dates, SLA cues, comments, attachments, status changes and audit history. Tickets move through **New -> In progress -> Waiting for Requester -> Resolved -> Closed**. Requesters track their own tickets, Department Heads see their department, Directors and System Admins see all departments, and handlers see tickets assigned to them plus their own requests. Email, optional chat and Google Sheets reporting use separate retryable jobs and do not gate ticket creation or updates.

## Operational configuration

System Admins configure one or more candidate handlers per department and category, plus a default (`*`) route per department. Mark a handler unavailable before leave or set capacity to zero only through the supported capacity controls; the router otherwise selects the next eligible departmental handler. Departments with no eligible handler create an explicit exception for System Admin review. Keep route ownership, assignment reasons and availability changes auditable.
