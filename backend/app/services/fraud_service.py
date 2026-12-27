import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.fraud.engine import RiskAssessment, ScoringModel, assess
from app.fraud.features import Event, compute_features
from app.fraud.rules import DEFAULT_POLICY, FraudPolicy
from app.models.fraud import FraudAssessment
from app.repositories.fraud_repository import FraudRepository


class FraudService:
    def __init__(
        self, db: Session, model: ScoringModel | None, policy: FraudPolicy = DEFAULT_POLICY
    ) -> None:
        self.model = model
        self.policy = policy
        self.repo = FraudRepository(db)

    def assess_payment(
        self,
        user_id: uuid.UUID,
        destination_account_id: uuid.UUID,
        amount_minor: int,
        device_id: str | None,
        ip_country: str | None,
        exclude_transaction_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> RiskAssessment:
        """Build point-in-time features from the user's history and run the decision engine."""
        now = now or datetime.now(timezone.utc)
        history = self.repo.load_history(user_id, now, exclude_transaction_id)
        current = Event(
            timestamp=now.timestamp(),
            amount_minor=amount_minor,
            device_id=device_id,
            country=ip_country,
            destination_id=str(destination_account_id),
            failed=False,
        )
        features = compute_features(history, current)
        return assess(
            features,
            amount_minor,
            self.model,
            self.policy,
            device_known=device_id is not None,
            country_known=ip_country is not None,
        )

    def record(self, transaction_id: uuid.UUID, assessment: RiskAssessment) -> FraudAssessment:
        """Persist an assessment for a real transaction. The caller owns the commit."""
        return self.repo.add_assessment(
            FraudAssessment(
                transaction_id=transaction_id,
                risk_score=assessment.risk_score,
                risk_level=assessment.risk_level,
                decision=assessment.decision,
                model_version=assessment.model_version,
                features=assessment.features,
                reasons=assessment.reasons,
            )
        )
