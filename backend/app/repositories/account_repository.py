import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.account import Account


class AccountRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, account: Account) -> Account:
        self.db.add(account)
        self.db.flush()
        return account

    def get(self, account_id: uuid.UUID) -> Account | None:
        return self.db.get(Account, account_id)

    def get_for_update(self, account_id: uuid.UUID) -> Account | None:
        """Row-lock the account until the transaction ends (SELECT ... FOR UPDATE)."""
        stmt = (
            select(Account)
            .where(Account.id == account_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return self.db.scalar(stmt)

    def list_for_user(self, user_id: uuid.UUID) -> list[Account]:
        stmt = select(Account).where(Account.user_id == user_id).order_by(Account.created_at, Account.id)
        return list(self.db.scalars(stmt))
