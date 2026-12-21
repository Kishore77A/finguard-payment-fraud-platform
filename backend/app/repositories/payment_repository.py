import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.enums import PaymentStatus
from app.models.system import IdempotencyRecord
from app.models.transaction import Transaction


class PaymentRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, payment: Transaction) -> Transaction:
        self.db.add(payment)
        self.db.flush()
        return payment

    def get(self, payment_id: uuid.UUID) -> Transaction | None:
        return self.db.get(Transaction, payment_id)

    def list_for_user(
        self, user_id: uuid.UUID, status: PaymentStatus | None, limit: int, offset: int
    ) -> list[Transaction]:
        stmt = select(Transaction).where(Transaction.user_id == user_id)
        if status is not None:
            stmt = stmt.where(Transaction.status == status)
        stmt = stmt.order_by(Transaction.created_at.desc(), Transaction.id.desc()).limit(limit).offset(offset)
        return list(self.db.scalars(stmt))

    def get_idempotency_record(self, user_id: uuid.UUID, key: str) -> IdempotencyRecord | None:
        stmt = select(IdempotencyRecord).where(
            IdempotencyRecord.user_id == user_id, IdempotencyRecord.idempotency_key == key
        )
        return self.db.scalar(stmt)

    def get_for_update(self, payment_id: uuid.UUID) -> Transaction | None:
        """Row-lock the payment until the transaction ends (SELECT ... FOR UPDATE)."""
        stmt = (
            select(Transaction)
            .where(Transaction.id == payment_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalar(stmt)
