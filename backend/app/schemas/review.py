from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import RiskLevel
from app.schemas.payment import PaymentResponse


class ReviewAction(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class ReviewItemResponse(BaseModel):
    payment: PaymentResponse
    risk_score: float | None
    risk_level: RiskLevel | None
    model_version: str | None
    reasons: list[dict[str, Any]]
