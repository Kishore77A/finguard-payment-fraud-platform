import uuid

from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.enums import AccountStatus, AccountType, UserRole
from app.models.system import AuditLog
from app.models.user import User
from app.repositories.account_repository import AccountRepository
from app.repositories.user_repository import UserRepository

ALLOWED_TRANSITIONS: dict[AccountStatus, set[AccountStatus]] = {
    AccountStatus.ACTIVE: {AccountStatus.FROZEN, AccountStatus.CLOSED},
    AccountStatus.FROZEN: {AccountStatus.ACTIVE, AccountStatus.CLOSED},
    AccountStatus.CLOSED: set(),
}


class AccountNotFound(Exception):
    pass


class NotAllowed(Exception):
    pass


class UserNotFound(Exception):
    pass


class InvalidStatusTransition(Exception):
    pass


class AccountNotEmpty(Exception):
    pass


class AccountNotActive(Exception):
    pass


class AccountService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.accounts = AccountRepository(db)
        self.users = UserRepository(db)

    def create(
        self, actor: User, currency: str, account_type: AccountType, user_id: uuid.UUID | None
    ) -> Account:
        owner_id = user_id or actor.id
        is_admin = actor.role == UserRole.ADMIN
        if not is_admin and (owner_id != actor.id or account_type != AccountType.CUSTOMER):
            raise NotAllowed()
        if owner_id != actor.id and self.users.get_by_id(owner_id) is None:
            raise UserNotFound()

        account = self.accounts.add(
            Account(user_id=owner_id, account_type=account_type, currency=currency)
        )
        self._audit(
            actor,
            "ACCOUNT_CREATED",
            account,
            owner_id=str(owner_id),
            account_type=account_type.value,
        )
        self.db.commit()
        return account

    def get(self, actor: User, account_id: uuid.UUID) -> Account:
        account = self.accounts.get(account_id)
        if account is None or (actor.role != UserRole.ADMIN and account.user_id != actor.id):
            # Same answer for "missing" and "not yours": never confirm an ID exists.
            raise AccountNotFound()
        return account

    def list_mine(self, actor: User) -> list[Account]:
        return self.accounts.list_for_user(actor.id)

    def set_status(self, actor: User, account_id: uuid.UUID, new_status: AccountStatus) -> Account:
        account = self.accounts.get_for_update(account_id)
        if account is None:
            raise AccountNotFound()
        old_status = account.status
        if new_status not in ALLOWED_TRANSITIONS[old_status]:
            raise InvalidStatusTransition()
        if new_status == AccountStatus.CLOSED and (
            account.available_balance_minor != 0 or account.held_balance_minor != 0
        ):
            raise AccountNotEmpty()

        account.status = new_status
        self._audit(actor, "ACCOUNT_STATUS_CHANGED", account, **{"from": old_status.value, "to": new_status.value})
        self.db.commit()
        return account

    def fund_dev(self, actor: User, account_id: uuid.UUID, amount_minor: int) -> Account:
        """DEV ONLY. Edits the cached balance directly; replaced by a ledger journal on Day 4."""
        account = self.accounts.get_for_update(account_id)
        if account is None:
            raise AccountNotFound()
        if account.status != AccountStatus.ACTIVE:
            raise AccountNotActive()

        account.available_balance_minor += amount_minor
        self._audit(
            actor,
            "ACCOUNT_FUNDED_DEV",
            account,
            amount_minor=amount_minor,
            new_balance_minor=account.available_balance_minor,
        )
        self.db.commit()
        return account

    def _audit(self, actor: User, action: str, account: Account, **details: object) -> None:
        self.db.add(
            AuditLog(
                actor_id=actor.id,
                action=action,
                details={"account_id": str(account.id), **details},
            )
        )
