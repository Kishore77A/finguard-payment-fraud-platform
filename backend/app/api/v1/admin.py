import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import require_role
from app.core.config import get_settings
from app.database import get_db
from app.models.account import Account
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.account import AccountResponse, FundRequest
from app.schemas.ledger import ReconciliationResponse
from app.services.account_service import AccountNotActive, AccountNotFound
from app.services.funding_service import FundingService, InvalidFundingTarget
from app.services.ledger_service import LedgerService

router = APIRouter(prefix="/admin", tags=["admin"])


@router.get("/ping")
def admin_ping(admin: User = Depends(require_role(UserRole.ADMIN))) -> dict[str, str]:
    """Placeholder that proves role-based access works; replaced by real admin endpoints later."""
    return {"message": f"hello admin {admin.full_name}"}


@router.post("/accounts/{account_id}/fund", response_model=AccountResponse)
def fund_account_dev(
    account_id: uuid.UUID,
    body: FundRequest,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> Account:
    """DEV ONLY: deposit test money via a real ledger journal. Disabled outside development."""
    if get_settings().environment != "development":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    try:
        return FundingService(db).fund(admin, account_id, body.amount_minor)
    except AccountNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    except AccountNotActive:
        raise HTTPException(status.HTTP_409_CONFLICT, "Account is not active")
    except InvalidFundingTarget:
        raise HTTPException(422, "This account cannot be funded")


@router.get("/reconciliation", response_model=ReconciliationResponse)
def reconciliation(
    admin: User = Depends(require_role(UserRole.ADMIN)), db: Session = Depends(get_db)
) -> ReconciliationResponse:
    """Compare every account's cached balance with its ledger balance. Empty mismatches = healthy."""
    mismatches = LedgerService(db).reconcile()
    return ReconciliationResponse(consistent=not mismatches, mismatches=mismatches)
