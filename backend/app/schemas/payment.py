import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import PaymentStatus


class PaymentCreate(BaseModel):
    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    # 100_000_000 paise = 10 lakh INR per payment
    amount_minor: int = Field(gt=0, le=100_000_000)
    currency: Literal["INR"] = "INR"
    device_id: str | None = Field(default=None, max_length=128)
    ip_country: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")

    @field_validator("ip_country")
    @classmethod
    def normalise_country(cls, value: str | None) -> str | None:
        return value.upper() if value else value

    @model_validator(mode="after")
    def accounts_must_differ(self) -> "PaymentCreate":
        if self.source_account_id == self.destination_account_id:
            raise ValueError("source and destination accounts must differ")
        return self


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    amount_minor: int
    currency: str
    status: PaymentStatus
    failure_reason: str | None
    created_at: datetime
    updated_at: datetime
