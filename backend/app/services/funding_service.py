import uuid

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.enums import AccountStatus, AccountType, EntryType
from app.models.user import User
from app.repositories.account_repository import AccountRepository
from app.services.account_service import AccountNotActive, AccountNotFound
from app.services.audit import write_audit
from app.services.ledger_service import LedgerService, Line
from app.services.system_accounts import SYSTEM_CASH_ACCOUNT_ID, ensure_system_accounts


class InvalidFundingTarget(Exception):
    pass


class FundingService:
    """DEV ONLY deposits. Posts a real journal: DEBIT platform cash, CREDIT the customer wallet."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.accounts = AccountRepository(db)
        self.ledger = LedgerService(db)

    def fund(self, actor: User, account_id: uuid.UUID, amount_minor: int) -> Account:
        actor_id = actor.id
        ensure_system_accounts(self.db)

        locked: dict[uuid.UUID, Account | None] = {}
        for lock_id in sorted({SYSTEM_CASH_ACCOUNT_ID, account_id}):
            locked[lock_id] = self.accounts.get_for_update(lock_id)
        target = locked[account_id]
        cash = locked[SYSTEM_CASH_ACCOUNT_ID]

        if target is None or cash is None:
            raise AccountNotFound()
        if target.account_type == AccountType.SYSTEM:
            raise InvalidFundingTarget()
        if target.status != AccountStatus.ACTIVE:
            raise AccountNotActive()

        journal = self.ledger.post_journal(
            [
                Line(cash.id, EntryType.DEBIT, amount_minor),
                Line(target.id, EntryType.CREDIT, amount_minor),
            ],
            transaction_id=None,
        )
        cash.available_balance_minor += amount_minor
        target.available_balance_minor += amount_minor
        write_audit(
            self.db,
            actor_id,
            "ACCOUNT_FUNDED_DEV",
            account_id=str(target.id),
            amount_minor=amount_minor,
            journal_id=str(journal.id),
        )
        self.db.commit()
        return target
