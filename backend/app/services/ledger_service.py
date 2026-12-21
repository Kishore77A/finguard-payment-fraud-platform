import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.enums import AccountType, EntryType, JournalStatus
from app.models.ledger import JournalEntry, LedgerEntry


class UnbalancedJournal(Exception):
    pass


class LedgerInvariantViolation(Exception):
    """The books and the cached balances disagree. Never swallow this."""


@dataclass(frozen=True)
class Line:
    account_id: uuid.UUID
    entry_type: EntryType
    amount_minor: int


@dataclass(frozen=True)
class LedgerEntryView:
    id: uuid.UUID
    journal_id: uuid.UUID
    transaction_id: uuid.UUID | None
    journal_status: JournalStatus
    entry_type: EntryType
    amount_minor: int
    effect_minor: int
    created_at: datetime


def normal_side(account_type: AccountType) -> EntryType:
    """Wallets are liabilities (credit-normal); the platform cash account is an asset (debit-normal)."""
    return EntryType.DEBIT if account_type == AccountType.SYSTEM else EntryType.CREDIT


RECONCILE_SQL = text(
    """
SELECT account_id, cached_minor, ledger_minor FROM (
    SELECT a.id AS account_id,
           a.available_balance_minor + a.held_balance_minor AS cached_minor,
           COALESCE(SUM(
               CASE WHEN le.entry_type = (CASE WHEN a.account_type = 'SYSTEM' THEN 'DEBIT' ELSE 'CREDIT' END)
                    THEN le.amount_minor ELSE -le.amount_minor END
           ), 0) AS ledger_minor
      FROM accounts a
      LEFT JOIN ledger_entries le ON le.account_id = a.id
     GROUP BY a.id, a.available_balance_minor, a.held_balance_minor, a.account_type
) t
WHERE cached_minor <> ledger_minor
ORDER BY account_id
"""
)


class LedgerService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def post_journal(
        self,
        lines: list[Line],
        transaction_id: uuid.UUID | None,
        status: JournalStatus = JournalStatus.POSTED,
        reverses_journal_id: uuid.UUID | None = None,
    ) -> JournalEntry:
        """Write a balanced journal. Callers must hold the account locks and adjust cached balances."""
        if len(lines) < 2:
            raise UnbalancedJournal("a journal needs at least two lines")
        if any(line.amount_minor <= 0 for line in lines):
            raise UnbalancedJournal("every line amount must be positive")
        debits = sum(line.amount_minor for line in lines if line.entry_type == EntryType.DEBIT)
        credits = sum(line.amount_minor for line in lines if line.entry_type == EntryType.CREDIT)
        if debits != credits:
            raise UnbalancedJournal(f"debits {debits} do not equal credits {credits}")

        journal = JournalEntry(
            transaction_id=transaction_id, status=status, reverses_journal_id=reverses_journal_id
        )
        self.db.add(journal)
        self.db.flush()
        for line in lines:
            self.db.add(
                LedgerEntry(
                    journal_id=journal.id,
                    account_id=line.account_id,
                    entry_type=line.entry_type,
                    amount_minor=line.amount_minor,
                )
            )
        self.db.flush()
        return journal

    def history(self, account: Account, limit: int, offset: int) -> list[LedgerEntryView]:
        stmt = (
            select(LedgerEntry, JournalEntry)
            .join(JournalEntry, JournalEntry.id == LedgerEntry.journal_id)
            .where(LedgerEntry.account_id == account.id)
            .order_by(LedgerEntry.created_at.desc(), LedgerEntry.id.desc())
            .limit(limit)
            .offset(offset)
        )
        side = normal_side(account.account_type)
        return [
            LedgerEntryView(
                id=entry.id,
                journal_id=entry.journal_id,
                transaction_id=journal.transaction_id,
                journal_status=journal.status,
                entry_type=entry.entry_type,
                amount_minor=entry.amount_minor,
                effect_minor=entry.amount_minor if entry.entry_type == side else -entry.amount_minor,
                created_at=entry.created_at,
            )
            for entry, journal in self.db.execute(stmt).all()
        ]

    def reconcile(self) -> list[dict[str, object]]:
        """Accounts whose cached balance (available + held) differs from their ledger balance."""
        return [
            {
                "account_id": row.account_id,
                "cached_minor": int(row.cached_minor),
                "ledger_minor": int(row.ledger_minor),
            }
            for row in self.db.execute(RECONCILE_SQL).all()
        ]
