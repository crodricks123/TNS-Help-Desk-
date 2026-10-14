# Organization-wide Help Desk workflow

The app keeps an employee's department as ticket context. Problem categories, skills and workload decide ownership across the organization; the department does not constrain who can resolve a ticket.

```mermaid
flowchart TD
    E[Employee signs in] --> P{Approved account and department?}
    P -- No --> R[Request access; System Admin reviews]
    R --> P
    P -- Yes --> K[Search help articles]
    K -->|Needs support| T[Choose Incident or Service Request]
    T --> D[Choose problem category and describe impact]
    D --> V[Validate employee profile, department and ticket]
    V --> A[Score eligible Ticket Admins by skills, availability, capacity, workload and urgency]
    A -->|Eligible owner| S[Save ticket, owner, routing explanation and history in PostgreSQL]
    A -->|No eligible owner| Q[Visible unassigned queue; Manager, Director, or System Admin assigns]
    Q --> S
    S --> N[Notify employee, System Admin and assigned Ticket Admin]
    S --> SLA[Show response and resolution deadlines]
    N --> C[Conversation, public updates and internal support notes]
    C --> L[New → In progress → Waiting → Resolved → Closed]
    L --> H[Append audit/history and sync optional reports]
    SA[System Admin: people, departments, categories, routing, integrations] -. configuration .-> A
    M[Manager or Director: view organization queue; reassign with reason] -. audited ownership change .-> S
    TA[Ticket Admin: work assigned tickets and own submissions] -. ticket actions .-> C
```

## Roles

- **System Admin** (`admin`) provisions accounts, manages departments and categories, sets global routing candidates, assigns ownership, and reviews service operations and integrations.
- **Ticket Admin** (`manager`) is selected from available support staff. Ticket Admins see and work only tickets assigned to them, plus tickets they raised themselves.
- **Manager** (`supervisor`) sees the organization-wide queue and may reassign a ticket to an active, available Ticket Admin. A reason is required and recorded in history. Managers cannot change ticket status, priority, or comments.
- **Employee** raises and follows their own tickets. Employee ID, name, designation, email and department are snapshotted on the ticket.
- **Director** can track tickets across the organization and reassign to an active, available Ticket Admin. Reassignment is audited; ticket work remains with the assigned Ticket Admin.

## Assignment

System Admins can add multiple Ticket Admin candidates to a problem category. When there is no explicit category rule, the router matches Ticket Admin skills; if none match, it considers all available Ticket Admins. It ranks the eligible candidates using remaining capacity, category-skill fit, open workload, SLA deadline pressure, urgency and rotation fairness. The selected owner and score explanation are retained with the ticket. Candidates over capacity or marked unavailable are skipped. Managers, Directors, and System Admins can reassign tickets to available candidates. If no eligible owner remains, the ticket appears in the unassigned queue for an authorized person to assign.

The local launcher provisions separate test accounts for all roles. Use `supervisor.test@example.org` / `Manager123456` to test manager oversight and reassignment; `manager.test@example.org` / `TicketAdmin123` is the Ticket Admin account.

## Lifecycle and service cues

Tickets are incidents or service requests and move through New, In progress, Waiting for requester, Resolved and Closed. Status/priority changes, ownership, comments and attachments have a history. The employee conversation is visible to the requester and support staff; internal notes remain limited to the assigned Ticket Admin and System Admin. Response and resolution deadline cues are visible in the queue. Current hour targets are provisional until service hours, holidays and pause rules are approved.

## Self service and integration boundaries

Employees can search the built-in help articles before opening a ticket. PostgreSQL remains the source of truth. Google Sheets is optional reporting, and email/chat delivery uses separate retryable jobs. Ticket creation and updates do not depend on those integrations. The app stays focused on employee support; CMDB, autonomous AI decisions and vendor-specific workflow dependencies remain deferred.
