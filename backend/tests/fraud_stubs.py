from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.fraud_deps import get_payment_fraud_service
from app.database import get_db
from app.fraud.rules import DEFAULT_POLICY, FraudPolicy
from app.main import app
from app.services.fraud_service import FraudService

BIG = 10**12

# A policy under which no rule ever fires, so payment-engine tests stay about payments.
PERMISSIVE_POLICY = FraudPolicy(
    review_amount_minor=BIG,
    new_device_amount_minor=BIG,
    country_mismatch_amount_minor=BIG,
    cold_start_amount_minor=BIG,
    cold_start_history=0,
    velocity_review_1h=10**6,
    velocity_decline_1h=10**6,
    failures_review_1h=10**6,
    failures_decline_1h=10**6,
)


class ApproveAllModel:
    version = "test-approve-all"
    review_threshold = 2.0
    decline_threshold = 3.0

    def score(self, features):
        return 0.0

    def explain(self, features, top_n=3):
        return []


def use_payment_fraud(model, policy: FraudPolicy = DEFAULT_POLICY) -> None:
    """Swap the fraud check used inside POST /payments for the rest of the test."""

    def factory(db: Session = Depends(get_db)) -> FraudService:
        return FraudService(db, model, policy)

    app.dependency_overrides[get_payment_fraud_service] = factory
