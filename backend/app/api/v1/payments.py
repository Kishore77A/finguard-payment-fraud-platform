import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.fraud_deps import get_payment_fraud_service
from app.database import get_db
from app.models.enums import PaymentStatus
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.payment import PaymentCreate, PaymentResponse
from app.services.fraud_service import FraudService
from app.services.gateway import PaymentGateway, get_gateway
from app.services.payment_service import (
    AccountNotUsable,
    CurrencyMismatch,
    DestinationAccountNotFound,
    IdempotencyKeyReused,
    InvalidDestination,
    PaymentInProgress,
    PaymentNotFound,
    PaymentService,
    SourceAccountNotFound,
)

router = APIRouter(prefix="/payments", tags=["payments"])


def get_payment_service(
    db: Session = Depends(get_db),
    gateway: PaymentGateway = Depends(get_gateway),
    fraud: FraudService = Depends(get_payment_fraud_service),
) -> PaymentService:
    return PaymentService(db, gateway, fraud)


@router.post("", response_model=PaymentResponse, status_code=status.HTTP_201_CREATED)
def create_payment(
    body: PaymentCreate,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    current_user: User = Depends(get_current_user),
    service: PaymentService = Depends(get_payment_service),
) -> JSONResponse:
    try:
        result = service.create_payment(current_user, body, idempotency_key)
    except IdempotencyKeyReused:
        raise HTTPException(
            422, "Idempotency-Key was already used with a different request"
        )
    except PaymentInProgress:
        raise HTTPException(status.HTTP_409_CONFLICT, "A request with this Idempotency-Key is in progress")
    except SourceAccountNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Source account not found")
    except DestinationAccountNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Destination account not found")
    except AccountNotUsable as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"The {exc.which} account is not active")
    except InvalidDestination:
        raise HTTPException(422, "Destination account type is not allowed")
    except CurrencyMismatch:
        raise HTTPException(422, "Account currency does not match the payment")

    headers = {"Idempotent-Replayed": "true"} if result.replayed else None
    return JSONResponse(status_code=result.status_code, content=result.body, headers=headers)


@router.get("", response_model=list[PaymentResponse])
def list_payments(
    status_filter: PaymentStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    service: PaymentService = Depends(get_payment_service),
) -> list[Transaction]:
    return service.list_mine(current_user, status_filter, limit, offset)


@router.get("/{payment_id}", response_model=PaymentResponse)
def get_payment(
    payment_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    service: PaymentService = Depends(get_payment_service),
) -> Transaction:
    try:
        return service.get(current_user, payment_id)
    except PaymentNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
