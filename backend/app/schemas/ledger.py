import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.enums import EntryType, JournalStatus


class LedgerEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    journal_id: uuid.UUID
    transaction_id: uuid.UUID | None
    journal_status: JournalStatus
    entry_type: EntryType
    amount_minor: int
    effect_minor: int
    created_at: datetime


class ReconciliationMismatch(BaseModel):
    account_id: uuid.UUID
    cached_minor: int
    ledger_minor: int


class ReconciliationResponse(BaseModel):
    consistent: bool
    mismatches: list[ReconciliationMismatch]
