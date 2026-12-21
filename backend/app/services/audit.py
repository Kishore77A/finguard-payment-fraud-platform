import uuid

from sqlalchemy.orm import Session

from app.models.system import AuditLog


def write_audit(
    db: Session,
    actor_id: uuid.UUID | None,
    action: str,
    transaction_id: uuid.UUID | None = None,
    **details: object,
) -> None:
    """Append an audit row inside the caller's transaction."""
    db.add(AuditLog(actor_id=actor_id, transaction_id=transaction_id, action=action, details=details))
