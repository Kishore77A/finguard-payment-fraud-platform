from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import require_role
from app.database import get_db
from app.fraud.model import FraudModel, get_fraud_model
from app.models.enums import FraudDecision, UserRole
from app.models.fraud import FraudAssessment
from app.models.user import User
from app.repositories.account_repository import AccountRepository
from app.repositories.fraud_repository import FraudRepository
from app.schemas.fraud import AlertResponse, AssessmentResponse, AssessRequest
from app.services.fraud_service import FraudService

router = APIRouter(prefix="/fraud", tags=["fraud"])


def get_fraud_service(
    db: Session = Depends(get_db), model: FraudModel | None = Depends(get_fraud_model)
) -> FraudService:
    return FraudService(db, model)


@router.post("/assess", response_model=AssessmentResponse)
def assess_payment(
    body: AssessRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
    service: FraudService = Depends(get_fraud_service),
) -> AssessmentResponse:
    """Dry run for analysts: score a hypothetical payment. Nothing is stored and no money moves."""
    accounts = AccountRepository(db)
    source = accounts.get(body.source_account_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source account not found")
    if accounts.get(body.destination_account_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Destination account not found")

    result = service.assess_payment(
        user_id=source.user_id,
        destination_account_id=body.destination_account_id,
        amount_minor=body.amount_minor,
        device_id=body.device_id,
        ip_country=body.ip_country,
    )
    return AssessmentResponse(
        risk_score=result.risk_score,
        risk_level=result.risk_level,
        decision=result.decision,
        model_version=result.model_version,
        model_status=result.model_status,
        reasons=result.reasons,
        features=result.features,
    )


@router.get("/alerts", response_model=list[AlertResponse])
def list_alerts(
    decision: FraudDecision | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> list[FraudAssessment]:
    """Stored assessments that ended in REVIEW or DECLINE, newest first."""
    if decision == FraudDecision.APPROVE:
        raise HTTPException(422, "Alerts only contain REVIEW and DECLINE decisions")
    return FraudRepository(db).list_alerts(decision, limit, offset)
