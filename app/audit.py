"""Small append-only audit helper for access and routing configuration changes."""
import json

from sqlalchemy.orm import Session

from .models import AuditEvent, User


def record_audit(
    db: Session,
    actor: User | None,
    action: str,
    object_type: str,
    object_id: int | str,
    details: dict,
) -> None:
    """Add a non-secret audit record to the current transaction."""
    db.add(AuditEvent(
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else "",
        action=action,
        object_type=object_type,
        object_id=str(object_id),
        details=json.dumps(details, sort_keys=True, separators=(",", ":")),
    ))
