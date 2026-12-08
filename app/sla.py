"""Calendar-hour SLA calculations shared by API and reporting integrations."""
from .config import SLA_TARGETS_HOURS
from .models import Issue, utcnow

_SEVERITY = {"Within SLA": 0, "At Risk": 1, "Breached": 2}


def _hours_between(start, end) -> float | None:
    if not start or not end:
        return None
    return round(max(0.0, (end - start).total_seconds() / 3600), 2)


def _deadline_status(elapsed: float | None, target: int, completed: bool) -> str:
    if elapsed is None:
        return "Within SLA"
    if elapsed >= target:
        return "Breached"
    if not completed and elapsed >= target * 0.8:
        return "At Risk"
    return "Within SLA"


def sla_summary(issue: Issue, now=None) -> dict:
    now = now or utcnow()
    targets = SLA_TARGETS_HOURS[issue.priority]
    response_hours = _hours_between(issue.created_at, issue.first_response_at)
    resolution_hours = _hours_between(issue.created_at, issue.resolved_at)
    response_elapsed = response_hours if response_hours is not None else _hours_between(issue.created_at, now)
    resolution_elapsed = resolution_hours if resolution_hours is not None else _hours_between(issue.created_at, now)

    response_state = _deadline_status(
        response_elapsed, targets["response"], issue.first_response_at is not None
    )
    resolution_state = _deadline_status(
        resolution_elapsed, targets["resolution"], issue.resolved_at is not None
    )
    overall = max((response_state, resolution_state), key=_SEVERITY.__getitem__)
    return {
        "response_target_hours": targets["response"],
        "resolution_target_hours": targets["resolution"],
        "response_sla_status": response_state,
        "resolution_sla_status": resolution_state,
        "sla_status": overall,
        "response_time_hours": response_hours,
        "resolution_time_hours": resolution_hours,
        "sla_compliant": (
            issue.status in {"resolved", "closed"}
            and response_state == "Within SLA"
            and resolution_state == "Within SLA"
        ),
    }
