import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.enums import AccountStatus, AccountType, PaymentStatus, UserRole
from app.models.system import AuditLog, IdempotencyRecord
from app.models.transaction import Transaction
from app.models.user import User
from app.repositories.account_repository import AccountRepository
from app.repositories.payment_repository import PaymentRepository
from app.schemas.payment import PaymentCreate, PaymentResponse
from app.services.gateway import GatewayOutcome, PaymentGateway
from app.services.payment_state import transition


class IdempotencyKeyReused(Exception):
    pass


class PaymentInProgress(Exception):
    pass


class SourceAccountNotFound(Exception):
    pass


class DestinationAccountNotFound(Exception):
    pass


class AccountNotUsable(Exception):
    def __init__(self, which: str) -> None:
        super().__init__(which)
        self.which = which


class InvalidDestination(Exception):
    pass


class CurrencyMismatch(Exception):
    pass


class PaymentNotFound(Exception):
    pass


@dataclass
class PaymentResult:
    status_code: int
    body: dict[str, Any]
    replayed: bool


def _hash_request(data: PaymentCreate) -> str:
    canonical = json.dumps(data.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class PaymentService:
    def __init__(self, db: Session, gateway: PaymentGateway) -> None:
        self.db = db
        self.gateway = gateway
        self.accounts = AccountRepository(db)
        self.payments = PaymentRepository(db)

    # ---------------------------------------------------------------- create
    def create_payment(self, actor: User, data: PaymentCreate, idempotency_key: str) -> PaymentResult:
        actor_id = actor.id  # captured now: a rollback below expires ORM objects
        request_hash = _hash_request(data)

        # 1. Seen this key before? Replay the stored answer (or reject a changed request).
        existing = self.payments.get_idempotency_record(actor_id, idempotency_key)
        if existing is not None:
            return self._replay(existing, request_hash)

        # 2. Cheap validation. Failures here store nothing, so the client may retry the same key.
        source = self.accounts.get(data.source_account_id)
        if source is None or source.user_id != actor_id:
            raise SourceAccountNotFound()
        if self.accounts.get(data.destination_account_id) is None:
            raise DestinationAccountNotFound()

        # 3. Claim the key inside this transaction. A concurrent duplicate blocks here until we
        #    commit, then fails on the unique index and replays our stored response.
        record = IdempotencyRecord(
            user_id=actor_id, idempotency_key=idempotency_key, request_hash=request_hash
        )
        try:
            self.db.add(record)
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            existing = self.payments.get_idempotency_record(actor_id, idempotency_key)
            if existing is None:
                raise
            return self._replay(existing, request_hash)

        # 4. Lock both accounts in a fixed order (sorted by id) so opposite payments cannot deadlock.
        locked = {}
        for account_id in sorted({data.source_account_id, data.destination_account_id}):
            account = self.accounts.get_for_update(account_id)
            if account is None:
                raise DestinationAccountNotFound()
            locked[account_id] = account
        source = locked[data.source_account_id]
        destination = locked[data.destination_account_id]

        # 5. Re-check state now that we hold the locks.
        if source.status != AccountStatus.ACTIVE:
            raise AccountNotUsable("source")
        if destination.status != AccountStatus.ACTIVE:
            raise AccountNotUsable("destination")
        if destination.account_type == AccountType.SYSTEM:
            raise InvalidDestination()
        if source.currency != data.currency or destination.currency != data.currency:
            raise CurrencyMismatch()

        # 6. Create the payment and run it through the state machine.
        payment = self.payments.add(
            Transaction(
                user_id=actor_id,
                source_account_id=source.id,
                destination_account_id=destination.id,
                amount_minor=data.amount_minor,
                currency=data.currency,
                status=PaymentStatus.PENDING,
                idempotency_key=idempotency_key,
                device_id=data.device_id,
                ip_country=data.ip_country,
            )
        )
        self._audit(actor_id, "PAYMENT_CREATED", payment, amount_minor=payment.amount_minor)
        self._move(actor_id, payment, PaymentStatus.PROCESSING)

        # Fraud assessment will be inserted here (Day 8) and may move the payment to REQUIRES_REVIEW.

        amount = payment.amount_minor
        if source.available_balance_minor < amount:
            self._move(actor_id, payment, PaymentStatus.DECLINED, reason="INSUFFICIENT_FUNDS")
        else:
            outcome = self.gateway.authorize(amount, payment.currency).outcome
            if outcome == GatewayOutcome.APPROVED:
                source.available_balance_minor -= amount
                source.held_balance_minor += amount
                self._move(actor_id, payment, PaymentStatus.AUTHORIZED, hold_minor=amount)
            elif outcome == GatewayOutcome.DECLINED:
                self._move(actor_id, payment, PaymentStatus.DECLINED, reason="GATEWAY_DECLINED")
            else:
                self._move(actor_id, payment, PaymentStatus.FAILED, reason="GATEWAY_ERROR")

        # 7. Store the response with the idempotency record and commit everything together.
        self.db.flush()
        self.db.refresh(payment)
        body = PaymentResponse.model_validate(payment).model_dump(mode="json")
        record.response_status = 201
        record.response_body = body
        self.db.commit()
        return PaymentResult(status_code=201, body=body, replayed=False)

    # ----------------------------------------------------------------- reads
    def get(self, actor: User, payment_id: uuid.UUID) -> Transaction:
        payment = self.payments.get(payment_id)
        if payment is None or (actor.role != UserRole.ADMIN and payment.user_id != actor.id):
            raise PaymentNotFound()
        return payment

    def list_mine(
        self, actor: User, status: PaymentStatus | None, limit: int, offset: int
    ) -> list[Transaction]:
        return self.payments.list_for_user(actor.id, status, limit, offset)

    # --------------------------------------------------------------- helpers
    @staticmethod
    def _replay(record: IdempotencyRecord, request_hash: str) -> PaymentResult:
        if record.request_hash != request_hash:
            raise IdempotencyKeyReused()
        if record.response_status is None or record.response_body is None:
            raise PaymentInProgress()
        return PaymentResult(
            status_code=record.response_status, body=record.response_body, replayed=True
        )

    def _move(
        self,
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
        self._audit(
            actor_id,
            "PAYMENT_STATUS_CHANGED",
            payment,
            **{"from": previous.value, "to": target.value},
            **details,
        )

    def _audit(self, actor_id: uuid.UUID, action: str, payment: Transaction, **details: object) -> None:
        self.db.add(
            AuditLog(actor_id=actor_id, transaction_id=payment.id, action=action, details=details)
        )
