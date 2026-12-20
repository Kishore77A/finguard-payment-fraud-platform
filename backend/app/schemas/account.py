import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import AccountStatus, AccountType


class AccountCreate(BaseModel):
    currency: Literal["INR"] = "INR"
    account_type: AccountType = AccountType.CUSTOMER
    user_id: uuid.UUID | None = None


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    account_type: AccountType
    currency: str
    available_balance_minor: int
    held_balance_minor: int
    status: AccountStatus
    created_at: datetime


class AccountStatusUpdate(BaseModel):
    status: AccountStatus


class FundRequest(BaseModel):
    # 100_000_000 paise = 10 lakh INR per call
    amount_minor: int = Field(gt=0, le=100_000_000)
