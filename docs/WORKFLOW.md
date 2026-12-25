# TNS Help Desk ticket workflow

This flow follows the approved ticket workflow diagram. The help desk serves the whole organization. A ticket is routed to an eligible Ticket Admin in its affected department; department membership is a hard routing boundary. System Admins stay informed and handle routing exceptions.

```mermaid
flowchart TD
    A[Employee requests account access] --> B[System Admin approves account and assigns role and department]
    B --> C[User signs in with Employee ID or email and password]
    C --> D[Search knowledge base and FAQs]
    D --> E{Self-help solved it?}
    E -- Yes --> END1([End])
    E -- No --> F[Submit incident or service request: category, title, details, urgency, optional attachment]
    F --> G[Validate account and employee details; create ticket]
    G --> H[CAPR evaluates eligible Ticket Admins in the affected department]
    H --> I{Eligible Ticket Admin available and under capacity?}
    I -- Yes --> J[Assign ticket; save score and reason]
    I -- No --> K[Keep ticket in unassigned queue; notify support and System Admin]
    K --> L[System Admin manually assigns an available Ticket Admin in that department]
    L --> J
    J --> M[Ticket Admin reviews priority and SLA cues]
    M --> N[Ticket Admin investigates and updates ticket; employee can add information]
    N --> O[Manager or Director monitors queue; may reassign with a reason]
    O --> P{Issue resolved?}
    P -- No --> N
    P -- Yes --> Q[Ticket Admin records resolution note and marks Resolved]
    Q -->     R[Any role in the ticket workflow may close the resolved ticket]
    R --> S[Notify employee; update audit history and reports]
    S --> END2([End])
    T[Email and Google Chat jobs run asynchronously] -.-> G
    T -.-> S
```

## Roles and permissions

Every account has an Employee identity and employee profile. The single assigned access role controls additional capabilities; Employee is the standard-access role, while Ticket Admin, Manager, Director and System Admin add only their documented support or administration permissions. Existing role identifiers remain stable in the application and database:

| Access role | Application role | Access |
|---|---|---|
| Employee | `employee` | Request access; search help; raise tickets; view tickets organization-wide; add information to own ticket conversations; manage lifecycle and attachments for tickets they raised. Employee-facing ticket identity uses Employee ID; department names are hidden from employees. |
| Ticket Admin | `manager` | View tickets organization-wide; work tickets assigned to them; review priority and SLA cues; comment, add support-only notes/files, update status and priority, and record resolution notes. Can manage the lifecycle and attachments of assigned tickets and tickets they raised. |
| Manager | `supervisor` | Employee with a department assignment. View tickets organization-wide; manage lifecycle and attachments for tickets they raised or tickets in their department; reassign within their department with a reason. Does not take over Ticket Admin work. |
| Director | `director` | View tickets organization-wide; manage ticket lifecycles and attachments across departments; monitor all queues and reassign to an eligible Ticket Admin with a reason. |
| System Admin | `admin` | Approve accounts and assign roles/departments; manage categories, handlers, routes and runtime routing mode; view all tickets; handle unassigned exceptions; manage ticket lifecycles and attachments organization-wide. |

Authorization is enforced by the API as well as the role-aware interface. Every authenticated workspace role can view tickets across departments, while requester details and internal notes remain subject to role-based privacy rules. Every role can start and reopen eligible tickets. A requester can resolve their own ticket; other workflow participants—the assigned Ticket Admin, same-department Manager, Director, or System Admin—can resolve tickets they handle, all with a required resolution note. Resolution immediately marks the ticket Resolved and Closed. Unrelated employees, unassigned Ticket Admins, and out-of-department Managers cannot resolve someone else's ticket. A resolved-and-closed ticket may be reopened for up to three days after its recorded resolution/closure time; after that, reopening is rejected. Attachment metadata/downloads remain limited to ticket workflow participants. A Manager's department boundary also applies to reassignment. Resolution permission does not grant permission to edit other ticket work.

The employee baseline for every access role is ticket creation and organization-wide ticket visibility. Lifecycle permissions are scoped to each role's ticket workflow participation as described above; every role can manage lifecycle actions on tickets it raised. Elevated controls are shown by capability and enforced again by the API; hiding an interface control is not treated as authorization.

Access requests capture the user's employee ID, name, designation and work email. A System Admin assigns the department when approving access. The department remains an internal routing attribute; employees are identified by Employee ID in their workspace.

## Intake, routing and assignment

1. An employee requests access. A System Admin reviews the request, approves or rejects it, and assigns the role and department. The user signs in with the approved Employee ID or email and password.
2. The employee searches the knowledge base and FAQs. If self-help does not resolve the issue, they submit an incident or service request with a category, title, description, urgency, and optional attachment.
3. The server validates the session, employee profile, department and category; assesses priority; and creates the ticket with a requester snapshot.
4. Routing checks candidate routes for the exact department/category, department category specialists, the department default, then eligible Ticket Admins in that department. It excludes inactive, unavailable and at-capacity accounts. It never selects a Ticket Admin from another department.
5. Sequential routing is the default and assigns the first eligible Ticket Admin in configured order, automatically trying the next candidate when one is unavailable or full. Active mode opts into workload ranking; Observe mode keeps configured candidate order.
6. If there is no eligible Ticket Admin, the ticket remains visible as unassigned. The support/System Admin team is notified. A System Admin manually assigns an active, available Ticket Admin with remaining capacity in the same department. Manager and Director reassignment requires an explanation and is recorded in the ticket history and audit log.

## Work, resolution and closure

- System notifications are queued for the employee, assigned Ticket Admin, System Admin team and the affected department's Manager. Email and Google Chat delivery run asynchronously and retry independently of ticket creation.
- The Ticket Admin reviews the assessed priority and response/resolution deadline cues, investigates, updates status and communicates in the ticket conversation. Employees can add information. Internal notes are restricted to support roles and are not sent to employees.
- Open queues sort by priority (Critical, High, Normal, Low), then oldest ticket first within each priority. SLA targets remain provisional until approved by the service owner.
- A requester may resolve their own ticket, while a workflow participant may resolve tickets they handle; every resolution requires a note. Resolving marks the ticket Resolved and Closed immediately, sets both timestamps, records both states and the resolution note in history, and notifies the employee.
- Every role may reopen a resolved-and-closed ticket within three days of its resolution/closure time. Reopening returns it to In Progress, clears its resolution and closure timestamps, and records the status change in history. At or after the three-day deadline, the API rejects reopening, including attempts made through other triage fields.
- Unrelated employees, unassigned Ticket Admins, and out-of-department Managers cannot resolve someone else's ticket. Resolution permission does not grant permission to edit other ticket work.
- Each role has a profile dashboard scoped to its responsibility: Employees see tickets they raised, Ticket Admins see assigned tickets, Managers see their department, and Directors/System Admins see organization-wide totals.
- If a Manager or Director decides work still needs to continue, they may reassign it to an active, available, in-capacity Ticket Admin. Managers stay within their department; Directors may choose across departments only if the Ticket Admin belongs to the ticket's affected department.

## Tracking and reporting

Every ticket stores its reference, requester snapshot, affected department, problem category, priority, assignment score and reason, status, SLA timestamps, comments, attachment metadata, resolution note and status/reassignment history in PostgreSQL. All authenticated roles can view organization-wide queues; requester details and internal notes are filtered by role, while attachment metadata and downloads are limited to workflow participants. Reports reflect ticket intake, assignment, SLA and resolution events and are generated directly from PostgreSQL.
