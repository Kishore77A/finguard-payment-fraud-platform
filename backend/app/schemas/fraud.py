import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import FraudDecision, RiskLevel


class AssessRequest(BaseModel):
    source_account_id: uuid.UUID
    destination_account_id: uuid.UUID
    amount_minor: int = Field(gt=0, le=100_000_000)
    device_id: str | None = Field(default=None, max_length=128)
    ip_country: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")

    @field_validator("ip_country")
    @classmethod
    def normalise_country(cls, value: str | None) -> str | None:
        return value.upper() if value else value


class ReasonResponse(BaseModel):
    source: str
    code: str
    message: str
    impact: float | None = None


class AssessmentResponse(BaseModel):
    risk_score: float | None
    risk_level: RiskLevel
    decision: FraudDecision
    model_version: str | None
    model_status: str
    reasons: list[ReasonResponse]
    features: dict[str, float]


class AlertResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    transaction_id: uuid.UUID
    risk_score: float | None
    risk_level: RiskLevel
    decision: FraudDecision
    model_version: str | None
    reasons: list[dict[str, Any]]
    features: dict[str, Any]
    created_at: datetime
