import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_role
from app.database import get_db
from app.models.account import Account
from app.models.enums import UserRole
from app.models.user import User
from app.schemas.account import AccountCreate, AccountResponse, AccountStatusUpdate
from app.services.account_service import (
    AccountNotEmpty,
    AccountNotFound,
    AccountService,
    InvalidStatusTransition,
    NotAllowed,
    UserNotFound,
)

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.post("", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(
    body: AccountCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Account:
    try:
        return AccountService(db).create(current_user, body.currency, body.account_type, body.user_id)
    except NotAllowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed to create this account")
    except UserNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")


@router.get("", response_model=list[AccountResponse])
def list_my_accounts(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[Account]:
    return AccountService(db).list_mine(current_user)


@router.get("/{account_id}", response_model=AccountResponse)
def get_account(
    account_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Account:
    try:
        return AccountService(db).get(current_user, account_id)
    except AccountNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")


@router.patch("/{account_id}/status", response_model=AccountResponse)
def update_account_status(
    account_id: uuid.UUID,
    body: AccountStatusUpdate,
    admin: User = Depends(require_role(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> Account:
    try:
        return AccountService(db).set_status(admin, account_id, body.status)
    except AccountNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found")
    except InvalidStatusTransition:
        raise HTTPException(status.HTTP_409_CONFLICT, "Invalid status transition")
    except AccountNotEmpty:
        raise HTTPException(status.HTTP_409_CONFLICT, "Account must have a zero balance to be closed")
