import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.enums import AccountStatus, AccountType, FraudDecision, PaymentStatus, UserRole
from app.models.system import IdempotencyRecord
from app.models.transaction import Transaction
from app.models.user import User
from app.repositories.account_repository import AccountRepository
from app.repositories.payment_repository import PaymentRepository
from app.schemas.payment import PaymentCreate, PaymentResponse
from app.services.audit import write_audit
from app.services.fraud_service import FraudService
from app.services.gateway import GatewayOutcome, PaymentGateway
from app.services.payment_flow import move_payment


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
    def __init__(self, db: Session, gateway: PaymentGateway, fraud: FraudService) -> None:
        self.db = db
        self.gateway = gateway
        self.fraud = fraud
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
        write_audit(self.db, actor_id, "PAYMENT_CREATED", payment.id, amount_minor=payment.amount_minor)
        move_payment(self.db, actor_id, payment, PaymentStatus.PROCESSING)

        # 7. Fraud assessment. The payment's own database timestamp is "now", so feature history
        #    never depends on clock differences between this process and the database.
        assessment = self.fraud.assess_payment(
            user_id=actor_id,
            destination_account_id=destination.id,
            amount_minor=payment.amount_minor,
            device_id=payment.device_id,
            ip_country=payment.ip_country,
            exclude_transaction_id=payment.id,
            now=payment.created_at,
        )
        self.fraud.record(payment.id, assessment)
        write_audit(
            self.db,
            actor_id,
            "FRAUD_ASSESSED",
            payment.id,
            decision=assessment.decision.value,
            risk_level=assessment.risk_level.value,
            risk_score=None if assessment.risk_score is None else round(assessment.risk_score, 4),
            model_status=assessment.model_status,
            model_version=assessment.model_version,
        )

        # 8. Policy decides. The model only ranked the risk.
        amount = payment.amount_minor
        if assessment.decision == FraudDecision.DECLINE:
            move_payment(self.db, actor_id, payment, PaymentStatus.DECLINED, reason="FRAUD_DECLINED")
        elif assessment.decision == FraudDecision.REVIEW:
            move_payment(self.db, actor_id, payment, PaymentStatus.REQUIRES_REVIEW, fraud_review=True)
        elif source.available_balance_minor < amount:
            move_payment(self.db, actor_id, payment, PaymentStatus.DECLINED, reason="INSUFFICIENT_FUNDS")
        else:
            outcome = self.gateway.authorize(amount, payment.currency).outcome
            if outcome == GatewayOutcome.APPROVED:
                source.available_balance_minor -= amount
                source.held_balance_minor += amount
                move_payment(self.db, actor_id, payment, PaymentStatus.AUTHORIZED, hold_minor=amount)
            elif outcome == GatewayOutcome.DECLINED:
                move_payment(self.db, actor_id, payment, PaymentStatus.DECLINED, reason="GATEWAY_DECLINED")
            else:
                move_payment(self.db, actor_id, payment, PaymentStatus.FAILED, reason="GATEWAY_ERROR")

        # 9. Store the response with the idempotency record and commit everything together.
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
