import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.fraud.features import MAX_LOOKBACK_EVENTS, Event
from app.models.enums import FraudDecision, PaymentStatus
from app.models.fraud import FraudAssessment
from app.models.system import ModelVersion
from app.models.transaction import Transaction

FAILED_STATUSES = {PaymentStatus.DECLINED, PaymentStatus.FAILED}


class FraudRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def load_history(
        self,
        user_id: uuid.UUID,
        before: datetime,
        exclude_id: uuid.UUID | None = None,
        limit: int = MAX_LOOKBACK_EVENTS,
    ) -> list[Event]:
        """The user's earlier payment attempts as Events, oldest first, strictly before `before`."""
        stmt = select(Transaction).where(Transaction.user_id == user_id, Transaction.created_at < before)
        if exclude_id is not None:
            stmt = stmt.where(Transaction.id != exclude_id)
        stmt = stmt.order_by(Transaction.created_at.desc(), Transaction.id.desc()).limit(limit)
        rows = list(self.db.scalars(stmt))
        rows.reverse()
        return [
            Event(
                timestamp=row.created_at.timestamp(),
                amount_minor=row.amount_minor,
                device_id=row.device_id,
                country=row.ip_country,
                destination_id=str(row.destination_account_id),
                failed=row.status in FAILED_STATUSES,
            )
            for row in rows
        ]

    def add_assessment(self, assessment: FraudAssessment) -> FraudAssessment:
        self.db.add(assessment)
        self.db.flush()
        return assessment

    def list_alerts(self, decision: FraudDecision | None, limit: int, offset: int) -> list[FraudAssessment]:
        decisions = [decision] if decision is not None else [FraudDecision.REVIEW, FraudDecision.DECLINE]
        stmt = (
            select(FraudAssessment)
            .where(FraudAssessment.decision.in_(decisions))
            .order_by(FraudAssessment.created_at.desc(), FraudAssessment.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.db.scalars(stmt))

    def register_model(self, version: str, metrics: dict, artifact_path: str) -> None:
        """Record a model version and make it the only active one. Safe to run repeatedly."""
        self.db.execute(
            pg_insert(ModelVersion)
            .values(
                id=uuid.uuid4(),
                version=version,
                metrics=metrics,
                artifact_path=artifact_path,
                is_active=False,
            )
            .on_conflict_do_nothing(index_elements=["version"])
        )
        self.db.execute(update(ModelVersion).values(is_active=(ModelVersion.version == version)))
