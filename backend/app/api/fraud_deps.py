from fastapi import Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.fraud.model import FraudModel, get_fraud_model
from app.services.fraud_service import FraudService


def get_payment_fraud_service(
    db: Session = Depends(get_db), model: FraudModel | None = Depends(get_fraud_model)
) -> FraudService:
    """The fraud check used inside payment creation.

    Deliberately separate from the analyst endpoint's dependency, so tests can swap the
    payment path's fraud check without touching /fraud/assess.
    """
    return FraudService(db, model)
