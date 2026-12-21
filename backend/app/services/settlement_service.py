import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.enums import AccountStatus, EntryType, JournalStatus, PaymentStatus, UserRole
from app.models.ledger import JournalEntry, LedgerEntry
from app.models.transaction import Transaction
from app.models.user import User
from app.repositories.account_repository import AccountRepository
from app.repositories.payment_repository import PaymentRepository
from app.services.audit import write_audit
from app.services.ledger_service import LedgerInvariantViolation, LedgerService, Line
from app.services.payment_service import AccountNotUsable, PaymentNotFound
from app.services.payment_state import transition


class InsufficientFundsForRefund(Exception):
    pass


class SettlementService:
    """Capture and refund: the only places where authorized money actually changes owner."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.accounts = AccountRepository(db)
        self.payments = PaymentRepository(db)
        self.ledger = LedgerService(db)

    def capture(self, actor: User, payment_id: uuid.UUID) -> Transaction:
        actor_id = actor.id
        payment = self.payments.get_for_update(payment_id)  # lock order: payment, then accounts
        if payment is None or (actor.role != UserRole.ADMIN and payment.user_id != actor_id):
            raise PaymentNotFound()
        if payment.status == PaymentStatus.CAPTURED:
            return payment  # already done: a retry is a safe no-op, never a second journal

        previous = transition(payment, PaymentStatus.CAPTURED)  # raises unless AUTHORIZED
        source, destination = self._lock_accounts(payment)
        if source.status != AccountStatus.ACTIVE:
            raise AccountNotUsable("source")
        if destination.status != AccountStatus.ACTIVE:
            raise AccountNotUsable("destination")

        amount = payment.amount_minor
        if source.held_balance_minor < amount:
            raise LedgerInvariantViolation(f"payment {payment.id} has no matching hold")

        journal = self.ledger.post_journal(
            [
                Line(source.id, EntryType.DEBIT, amount),
                Line(destination.id, EntryType.CREDIT, amount),
            ],
            transaction_id=payment.id,
        )
        source.held_balance_minor -= amount
        destination.available_balance_minor += amount
        write_audit(
            self.db,
            actor_id,
            "PAYMENT_STATUS_CHANGED",
            payment.id,
            **{"from": previous.value, "to": PaymentStatus.CAPTURED.value},
            journal_id=str(journal.id),
        )
        self.db.flush()
        self.db.refresh(payment)
        self.db.commit()
        return payment

    def refund(self, actor: User, payment_id: uuid.UUID) -> Transaction:
        """Full refund via a reversal journal. The caller must already be authorized as admin."""
        actor_id = actor.id
        payment = self.payments.get_for_update(payment_id)
        if payment is None:
            raise PaymentNotFound()
        if payment.status == PaymentStatus.REFUNDED:
            return payment

        previous = transition(payment, PaymentStatus.REFUNDED)  # raises unless CAPTURED
        source, destination = self._lock_accounts(payment)
        if source.status == AccountStatus.CLOSED:
            raise AccountNotUsable("source")

        amount = payment.amount_minor
        original = self.db.scalar(
            select(JournalEntry).where(
                JournalEntry.transaction_id == payment.id, JournalEntry.status == JournalStatus.POSTED
            )
        )
        if original is None:
            raise LedgerInvariantViolation(f"payment {payment.id} has no posted journal")
        if destination.available_balance_minor < amount:
            raise InsufficientFundsForRefund()

        original_lines = self.db.scalars(
            select(LedgerEntry).where(LedgerEntry.journal_id == original.id)
        ).all()
        reversal_lines = [
            Line(
                line.account_id,
                EntryType.CREDIT if line.entry_type == EntryType.DEBIT else EntryType.DEBIT,
                line.amount_minor,
            )
            for line in original_lines
        ]
        reversal = self.ledger.post_journal(
            reversal_lines,
            transaction_id=payment.id,
            status=JournalStatus.REVERSAL,
            reverses_journal_id=original.id,
        )
        destination.available_balance_minor -= amount
        source.available_balance_minor += amount
        write_audit(
            self.db,
            actor_id,
            "PAYMENT_STATUS_CHANGED",
            payment.id,
            **{"from": previous.value, "to": PaymentStatus.REFUNDED.value},
            journal_id=str(reversal.id),
            reverses_journal_id=str(original.id),
        )
        self.db.flush()
        self.db.refresh(payment)
        self.db.commit()
        return payment

    def _lock_accounts(self, payment: Transaction) -> tuple[Account, Account]:
        locked: dict[uuid.UUID, Account] = {}
        for account_id in sorted({payment.source_account_id, payment.destination_account_id}):
            account = self.accounts.get_for_update(account_id)
            if account is None:
                raise LedgerInvariantViolation(f"account {account_id} is missing")
            locked[account_id] = account
        return locked[payment.source_account_id], locked[payment.destination_account_id]
