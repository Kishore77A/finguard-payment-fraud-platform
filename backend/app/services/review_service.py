import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.enums import AccountStatus, PaymentStatus
from app.models.fraud import FraudAssessment
from app.models.transaction import Transaction
from app.models.user import User
from app.repositories.account_repository import AccountRepository
from app.repositories.payment_repository import PaymentRepository
from app.services.audit import write_audit
from app.services.gateway import GatewayOutcome, PaymentGateway
from app.services.ledger_service import LedgerInvariantViolation
from app.services.payment_flow import move_payment
from app.services.payment_service import AccountNotUsable, PaymentNotFound


class NotAwaitingReview(Exception):
    def __init__(self, current: PaymentStatus) -> None:
        super().__init__(current.value)
        self.current = current


class GatewayUnavailable(Exception):
    pass


class ReviewService:
    """Admin decisions on payments that fraud screening held in REQUIRES_REVIEW."""

    def __init__(self, db: Session, gateway: PaymentGateway) -> None:
        self.db = db
        self.gateway = gateway
        self.accounts = AccountRepository(db)
        self.payments = PaymentRepository(db)

    def list_queue(self, limit: int, offset: int) -> list[tuple[Transaction, FraudAssessment | None]]:
        stmt = (
            select(Transaction)
            .where(Transaction.status == PaymentStatus.REQUIRES_REVIEW)
            .order_by(Transaction.created_at.asc(), Transaction.id.asc())
            .limit(limit)
            .offset(offset)
        )
        payments = list(self.db.scalars(stmt))
        latest: dict[uuid.UUID, FraudAssessment] = {}
        if payments:
            rows = self.db.scalars(
                select(FraudAssessment)
                .where(FraudAssessment.transaction_id.in_([p.id for p in payments]))
                .order_by(FraudAssessment.created_at.asc(), FraudAssessment.id.asc())
            )
            for row in rows:
                latest[row.transaction_id] = row  # later rows overwrite earlier ones
        return [(payment, latest.get(payment.id)) for payment in payments]

    def approve(self, admin: User, payment_id: uuid.UUID, note: str | None = None) -> Transaction:
        """A human override: re-check accounts and funds, then hold the money and authorize."""
        actor_id = admin.id
        payment = self._lock_in_review(payment_id)
        source, destination = self._lock_accounts(payment)
        if source.status != AccountStatus.ACTIVE:
            raise AccountNotUsable("source")
        if destination.status != AccountStatus.ACTIVE:
            raise AccountNotUsable("destination")

        amount = payment.amount_minor
        write_audit(self.db, actor_id, "PAYMENT_REVIEW_APPROVED", payment.id, note=note)
        if source.available_balance_minor < amount:
            move_payment(
                self.db, actor_id, payment, PaymentStatus.DECLINED,
                reason="INSUFFICIENT_FUNDS", after_review=True,
            )
        else:
            outcome = self.gateway.authorize(amount, payment.currency).outcome
            if outcome == GatewayOutcome.APPROVED:
                source.available_balance_minor -= amount
                source.held_balance_minor += amount
                move_payment(
                    self.db, actor_id, payment, PaymentStatus.AUTHORIZED,
                    hold_minor=amount, after_review=True,
                )
            elif outcome == GatewayOutcome.DECLINED:
                move_payment(
                    self.db, actor_id, payment, PaymentStatus.DECLINED,
                    reason="GATEWAY_DECLINED", after_review=True,
                )
            else:
                # The state machine has no REQUIRES_REVIEW -> FAILED move. Leave the payment
                # in review (nothing is committed) so the approval can be retried later.
                raise GatewayUnavailable()

        self.db.flush()
        self.db.refresh(payment)
        self.db.commit()
        return payment

    def reject(self, admin: User, payment_id: uuid.UUID, note: str | None = None) -> Transaction:
        actor_id = admin.id
        payment = self._lock_in_review(payment_id)
        write_audit(self.db, actor_id, "PAYMENT_REVIEW_REJECTED", payment.id, note=note)
        move_payment(
            self.db, actor_id, payment, PaymentStatus.DECLINED, reason="REJECTED_BY_REVIEWER"
        )
        self.db.flush()
        self.db.refresh(payment)
        self.db.commit()
        return payment

    def _lock_in_review(self, payment_id: uuid.UUID) -> Transaction:
        payment = self.payments.get_for_update(payment_id)  # lock order: payment, then accounts
        if payment is None:
            raise PaymentNotFound()
        if payment.status != PaymentStatus.REQUIRES_REVIEW:
            raise NotAwaitingReview(payment.status)
        return payment

    def _lock_accounts(self, payment: Transaction) -> tuple[Account, Account]:
        locked: dict[uuid.UUID, Account] = {}
        for account_id in sorted({payment.source_account_id, payment.destination_account_id}):
            account = self.accounts.get_for_update(account_id)
            if account is None:
                raise LedgerInvariantViolation(f"account {account_id} is missing")
            locked[account_id] = account
        return locked[payment.source_account_id], locked[payment.destination_account_id]
