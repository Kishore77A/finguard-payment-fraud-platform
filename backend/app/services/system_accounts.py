import uuid

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.enums import AccountStatus, AccountType, UserRole
from app.models.user import User

# Fixed ids so the platform's own accounts can be created idempotently and referenced from code.
SYSTEM_USER_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
SYSTEM_CASH_ACCOUNT_ID = uuid.UUID("00000000-0000-4000-8000-000000000002")


def ensure_system_accounts(db: Session) -> None:
    """Create the platform user and its cash account if missing. Safe to call concurrently."""
    db.execute(
        pg_insert(User)
        .values(
            id=SYSTEM_USER_ID,
            full_name="FinGuard System",
            email="system@finguard.internal",
            password_hash="!",  # not a valid hash: nobody can ever log in as this user
            role=UserRole.CUSTOMER,
            is_active=False,
        )
        .on_conflict_do_nothing()
    )
    db.execute(
        pg_insert(Account)
        .values(
            id=SYSTEM_CASH_ACCOUNT_ID,
            user_id=SYSTEM_USER_ID,
            account_type=AccountType.SYSTEM,
            currency="INR",
            available_balance_minor=0,
            held_balance_minor=0,
            status=AccountStatus.ACTIVE,
        )
        .on_conflict_do_nothing()
    )
