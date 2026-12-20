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
from app.services.account_service import AccountNotActive, AccountNotFound, AccountService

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
    """DEV ONLY: add test money to an account. Disabled outside the development environment."""
    if get_settings().environment != "development":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    try:
        return AccountService(db).fund_dev(admin, account_id, body.amount_minor)
    except AccountNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    except AccountNotActive:
        raise HTTPException(status.HTTP_409_CONFLICT, "Account is not active")
