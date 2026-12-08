# Step 0: project and requirements review

**Sources:** TNS Help Desk BRD v1.6 (draft for stakeholder review) and Help Desk Platform Comparision.xlsx. The workbook is vendor research, not a source of TNS functional requirements.

> Historical baseline review. Its status table and initial build plan describe the repository before the later redesign; use [WORKFLOW.md](WORKFLOW.md), [BRD.md](BRD.md), and [ACCEPTANCE_TESTS.md](ACCEPTANCE_TESTS.md) for the current department-first workflow.

## Requirements audit

Status describes implementation in the repository before the changes proposed in the attached work request. “Partial” means some behavior exists, but an acceptance check or required control is absent. The baseline automated suite passed 35 tests; it does not establish live email, Chat, Sheets, browser, or PostgreSQL concurrency behavior.

| BRD requirement | Status | Evidence / gap |
|---|---|---|
| FR-01 login and approval | Implemented | Password login, access request and admin approval routes; automated auth coverage. |
| FR-02 recovery email | Partial | One-time reset and SMTP adapter exist; real SMTP delivery not configured/verified. |
| FR-03 employee department | Implemented | Profile-bound department validation and tests. |
| FR-04 organization configuration | Partial | Admin screens/routes exist; historical and full configuration audit needs acceptance verification. |
| FR-05 forms and requester snapshot | Implemented | Incident/service request form and requester fields are persisted. |
| FR-06 server validation and priority | Implemented | Pydantic/API validation and priority classifier exist. |
| FR-07 category routing | Partial | Global category routes exist, but department rules can take precedence, contrary to the BRD's category-first organization-wide rule. |
| FR-08 CAPR scoring | Partial | Active/observe scoring and readable reason exist; service-owner weights remain unapproved. |
| FR-09 unassigned workflow | Partial | Unassigned state exists; notification recipients and reassignment path need transactional end-to-end validation. |
| FR-10 lifecycle and conversation | Partial | Statuses, comments, notes and attachments exist; guarded transitions and resolution-note policy are absent. |
| FR-11 role visibility | Implemented | API query and direct-ticket access checks exist; automated role checks pass. |
| FR-12 oversight reassignment | Partial | Roles/reason are enforced; target capacity and target-row locking are absent. |
| FR-13 append-only history | Partial | History/audit rows are written; database-level update/delete prevention is absent. |
| FR-14 SLA cues and filters | Partial | Deadline cues and basic filters exist; requested combined filter set is absent. |
| FR-15 reports and exports | Partial | Admin summary and CSV/print queue exports exist; no role-scoped reports page, SQL report views, or XLSX export. |
| FR-16 integration isolation | Partial | Durable notification/Sheets workers exist; provider delivery has not been verified against real credentials. |
| FR-17 observe mode | Implemented | Database-backed CAPR mode exists. |
| FR-18 optional integrations | Partial | Settings and adapters exist; live optional-provider verification remains. |
| FR-19 saved views | Missing | No persisted personal/shared views. |
| FR-20 canned replies | Missing | No managed reply catalog. |
| FR-21 guarded transitions | Missing | Status enum validation exists, but transition graph/resolution-note checks do not. |
| FR-22 event/time rules | Missing | Reminder worker is not the configurable audited rule sets required. |
| FR-23 SLA calendar | Missing | Current provisional hour-based targets have no configurable calendar/holiday/pause policy. |
| FR-24 article governance | Partial | Searchable help exists; ownership, review workflow and persisted feedback do not. |
| FR-25 structured request catalog | Missing | No configurable catalog items. |
| FR-26 CSV import preview | Missing | No import preview workflow. |
| FR-27 configuration transfer | Missing | No preview/import/export workflow. |
| FR-28 fixed event order and firing log | Partial | Ticket flow has an order; no general rule firing log or once-per-event enforcement. |

| Acceptance criteria | Status | Gap |
|---|---|---|
| AC-01 approved login and recovery | Partial | SMTP delivery not exercised with real provider. |
| AC-02 no-department block | Implemented | Covered by automated test. |
| AC-03 routing eligibility | Partial | Department precedence conflicts with category-first routing; availability/capacity paths need broader validation. |
| AC-04 readable assignment reason | Partial | Automatic reasons exist; all manual and exception paths need verification. |
| AC-05 unassigned and notification | Partial | Queue exists; transactional notices and requester/support delivery need validation. |
| AC-06 role visibility | Implemented | API scope checks and tests exist. |
| AC-07 reassignment permissions | Partial | Reason/role restrictions exist; capacity and locking absent. |
| AC-08 API, notes, attachments | Implemented | Automated checks cover API authorization and private content. |
| AC-09 lifecycle/history | Partial | No server transition graph and no database-level immutable history. |
| AC-10 cues, filters, exports | Partial | Basic status/date/department/search and CSV/print exist; full report/filter coverage absent. |
| AC-11 integration isolation | Partial | Mock/failure handling exists; no real provider delivery validation. |
| AC-12 saved views/replies | Missing | Both features absent. |
| AC-13 guarded transitions | Missing | Invalid transitions are not rejected by a policy graph. |
| AC-14 audited event/time rules | Missing | Configurable rules and their audit lifecycle are absent. |
| AC-15 one-time event order | Partial | Fixed ticket flow is not a general once-per-event rule engine. |

## UI review from source

- Public workflow copy says the department sets ownership. The BRD says the employee department is context and the problem category determines organization-wide ownership.
- Queue filters cover status, department, search and created dates. There are no category, priority, assigned-agent, availability, or SLA-risk filters, URL-persisted combinations, or bulk reassignment.
- Reassignment uses a browser prompt and a basic active/available selector. It does not show capacity, skill match, current open workload, or a routing suggestion.
- Reports are an admin summary rather than the requested weekly/monthly report workspace; Manager and Director report access is absent.
- The public lifecycle preview is sample-like but is not labeled “Demo data” and has no working demo intake form/status tracker.
- Main pages include empty states and visible focus rules. Tables have local horizontal scrolling and responsive breakpoints, but 375px rendering, contrast, and keyboard flows need browser verification.
- Styles contain multiple token blocks and both brand and older workspace palettes. The resulting visual hierarchy and responsive behavior need a browser pass.

## Build plan

1. Replaced the original organization-wide routing plan with department-first routing. Current behavior and acceptance checks are documented in WORKFLOW.md and ACCEPTANCE_TESTS.md.
2. Add role-scoped queue filters that preserve current visibility boundaries and URL state, then build period-based SQL reports with matching list counts, CSV/print, and formula-safe XLSX exports.
3. Add a public “Demo data” ticket-form and status-tracker experience, clearly distinguish samples, and align all landing copy with BRD facts.
4. Add automated checks for authorization, routing, contention, report reconciliation, exports, formula injection, and existing Must criteria. Then run the app and exercise desktop/mobile browser flows.
5. Document BRD extensions, sponsor approval needs, unresolved policy choices, migrations/rollback, and live integration limitations. Do not implement FR-19 to FR-28 without approval; preserve existing partial work and list its disposition.

## Scope decisions and assumptions

- Per the work request, Integration Status remains System Admin-only. This is narrower than BRD 6.1, which also names Operations; no separate Operations role will be added.
- XLSX export is a requested BRD extension and must be called out for sponsor approval.
- SLA dates and report week boundaries use Asia/Calcutta; week starts Monday. Existing SLA targets stay marked provisional.
- No business calendar, holiday, retention, reopen, escalation, or production SLA policy will be invented.
