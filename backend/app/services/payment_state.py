from typing import Protocol

from app.models.enums import PaymentStatus

S = PaymentStatus

ALLOWED_TRANSITIONS: dict[PaymentStatus, set[PaymentStatus]] = {
    S.PENDING: {S.PROCESSING},
    S.PROCESSING: {S.AUTHORIZED, S.REQUIRES_REVIEW, S.DECLINED, S.FAILED},
    S.REQUIRES_REVIEW: {S.AUTHORIZED, S.DECLINED},
    S.AUTHORIZED: {S.CAPTURED, S.FAILED},
    S.CAPTURED: {S.REFUNDED},
    S.DECLINED: set(),
    S.FAILED: set(),
    S.REFUNDED: set(),
}


class _HasStatus(Protocol):
    status: PaymentStatus


class InvalidPaymentTransition(Exception):
    def __init__(self, current: PaymentStatus, target: PaymentStatus) -> None:
        super().__init__(f"{current.value} -> {target.value} is not allowed")
        self.current = current
        self.target = target


def transition(payment: _HasStatus, target: PaymentStatus) -> PaymentStatus:
    """Move a payment to a new status. Returns the previous status. The only way status changes."""
    current = payment.status
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidPaymentTransition(current, target)
    payment.status = target
    return current
