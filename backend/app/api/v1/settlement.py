import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_role
from app.database import get_db
from app.models.enums import UserRole
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.payment import PaymentResponse
from app.services.payment_service import AccountNotUsable, PaymentNotFound
from app.services.payment_state import InvalidPaymentTransition
from app.services.settlement_service import InsufficientFundsForRefund, SettlementService

router = APIRouter(prefix="/payments", tags=["payments"])


def get_settlement_service(db: Session = Depends(get_db)) -> SettlementService:
    return SettlementService(db)


@router.post("/{payment_id}/capture", response_model=PaymentResponse)
def capture_payment(
    payment_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: SettlementService = Depends(get_settlement_service),
) -> Transaction:
    try:
        return service.capture(current_user, payment_id)
    except PaymentNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    except InvalidPaymentTransition as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Payment cannot be captured from status {exc.current.value}"
        )
    except AccountNotUsable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The {exc.which} account is not active")


@router.post("/{payment_id}/refund", response_model=PaymentResponse)
def refund_payment(
    payment_id: uuid.UUID,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    service: SettlementService = Depends(get_settlement_service),
) -> Transaction:
    try:
        return service.refund(admin, payment_id)
    except PaymentNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    except InvalidPaymentTransition as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Payment cannot be refunded from status {exc.current.value}"
        )
    except AccountNotUsable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The {exc.which} account is closed")
    except InsufficientFundsForRefund:
        raise HTTPException(status.HTTP_409_CONFLICT, "Destination balance is too low to refund")
