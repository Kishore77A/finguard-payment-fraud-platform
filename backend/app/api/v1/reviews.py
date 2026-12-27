import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import require_role
from app.database import get_db
from app.models.enums import UserRole
from app.models.fraud import FraudAssessment
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.payment import PaymentResponse
from app.schemas.review import ReviewAction, ReviewItemResponse
from app.services.gateway import PaymentGateway, get_gateway
from app.services.payment_service import AccountNotUsable, PaymentNotFound
from app.services.review_service import GatewayUnavailable, NotAwaitingReview, ReviewService

router = APIRouter(prefix="/admin/reviews", tags=["admin"])


def get_review_service(
    db: Session = Depends(get_db), gateway: PaymentGateway = Depends(get_gateway)
) -> ReviewService:
    return ReviewService(db, gateway)


def _item(payment: Transaction, assessment: FraudAssessment | None) -> ReviewItemResponse:
    return ReviewItemResponse(
        payment=PaymentResponse.model_validate(payment),
        risk_score=assessment.risk_score if assessment else None,
        risk_level=assessment.risk_level if assessment else None,
        model_version=assessment.model_version if assessment else None,
        reasons=assessment.reasons if assessment else [],
    )


@router.get("", response_model=list[ReviewItemResponse])
def list_reviews(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    admin: User = Depends(require_role(UserRole.ADMIN)),
    service: ReviewService = Depends(get_review_service),
) -> list[ReviewItemResponse]:
    """Payments waiting for a human decision, oldest first, with the fraud reasons."""
    return [_item(payment, assessment) for payment, assessment in service.list_queue(limit, offset)]


@router.post("/{payment_id}/approve", response_model=PaymentResponse)
def approve_review(
    payment_id: uuid.UUID,
    body: ReviewAction | None = None,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    service: ReviewService = Depends(get_review_service),
) -> Transaction:
    try:
        return service.approve(admin, payment_id, body.note if body else None)
    except PaymentNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    except NotAwaitingReview as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Payment is {exc.current.value}, not awaiting review")
    except AccountNotUsable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The {exc.which} account is not active")
    except GatewayUnavailable:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Payment gateway unavailable; the payment is still awaiting review, so retry later",
        )


@router.post("/{payment_id}/reject", response_model=PaymentResponse)
def reject_review(
    payment_id: uuid.UUID,
    body: ReviewAction | None = None,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    service: ReviewService = Depends(get_review_service),
) -> Transaction:
    try:
        return service.reject(admin, payment_id, body.note if body else None)
    except PaymentNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    except NotAwaitingReview as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Payment is {exc.current.value}, not awaiting review")
