"""Shared helper for moving a payment through its state machine with an audit trail."""
import uuid

from sqlalchemy.orm import Session

from app.models.enums import PaymentStatus
from app.models.transaction import Transaction
from app.services.audit import write_audit
from app.services.payment_state import transition


def move_payment(
    db: Session,
    actor_id: uuid.UUID,
    payment: Transaction,
    target: PaymentStatus,
    reason: str | None = None,
    **details: object,
) -> None:
    previous = transition(payment, target)
    if reason is not None:
        payment.failure_reason = reason
        details["reason"] = reason
    write_audit(
        db,
        actor_id,
        "PAYMENT_STATUS_CHANGED",
        payment.id,
        **{"from": previous.value, "to": target.value},
        **details,
    )
