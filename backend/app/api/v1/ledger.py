import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database import get_db
from app.models.user import User
from app.schemas.ledger import LedgerEntryResponse
from app.services.account_service import AccountNotFound, AccountService
from app.services.ledger_service import LedgerEntryView, LedgerService

router = APIRouter(prefix="/ledger", tags=["ledger"])


@router.get("/{account_id}", response_model=list[LedgerEntryResponse])
def ledger_history(
    account_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[LedgerEntryView]:
    try:
        account = AccountService(db).get(current_user, account_id)
    except AccountNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    return LedgerService(db).history(account, limit, offset)
