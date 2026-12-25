"""Access-role labels and capabilities layered on each user's employee identity."""

ROLE_LABELS = {
    "employee": "Employee",
    "manager": "Ticket Admin",
    "supervisor": "Manager",
    "director": "Director",
    "admin": "System Admin",
}

EMPLOYEE_CAPABILITIES = frozenset({
    "tickets.create",
    "tickets.view_organization",
    "tickets.comment_own",
    "tickets.attach_own",
    "tickets.resolve_pipeline",
    "tickets.start_visible",
    "tickets.close_resolved",
    "tickets.reopen_visible",
})

ROLE_CAPABILITIES = {
    "employee": EMPLOYEE_CAPABILITIES,
    "manager": EMPLOYEE_CAPABILITIES | frozenset({
        "tickets.work_assigned",
        "tickets.resolve_assigned",
        "tickets.comment_assigned",
        "tickets.attach_assigned",
        "tickets.internal_notes",
        "tickets.ai_draft",
        "tickets.assignment_notifications",
    }),
    "supervisor": EMPLOYEE_CAPABILITIES | frozenset({
        "tickets.reassign",
        "tickets.view_ticket_admins",
        "tickets.view_unassigned",
        "reports.view",
    }),
    "director": EMPLOYEE_CAPABILITIES | frozenset({
        "tickets.reassign",
        "tickets.view_ticket_admins",
        "tickets.view_unassigned",
        "reports.view",
        "reports.view_organization",
    }),
    "admin": EMPLOYEE_CAPABILITIES | frozenset({
        "tickets.work_assigned",
        "tickets.work_any",
        "tickets.resolve_assigned",
        "tickets.resolve_any",
        "tickets.comment_assigned",
        "tickets.attach_assigned",
        "tickets.internal_notes",
        "tickets.ai_draft",
        "tickets.reassign",
        "tickets.view_ticket_admins",
        "tickets.view_unassigned",
        "reports.view",
        "reports.view_organization",
        "system.manage",
    }),
}


def has_capability(role: str, capability: str) -> bool:
    return capability in ROLE_CAPABILITIES.get(role, frozenset())


def capabilities_for_role(role: str) -> list[str]:
    return sorted(ROLE_CAPABILITIES.get(role, frozenset()))
