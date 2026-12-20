import uuid
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Enum, ForeignKey, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.enums import AccountStatus, AccountType


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("available_balance_minor >= 0", name="available_nonneg"),
        CheckConstraint("held_balance_minor >= 0", name="held_nonneg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    account_type: Mapped[AccountType] = mapped_column(
        Enum(AccountType, native_enum=False, length=20), default=AccountType.CUSTOMER
    )
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    available_balance_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    held_balance_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    status: Mapped[AccountStatus] = mapped_column(
        Enum(AccountStatus, native_enum=False, length=20), default=AccountStatus.ACTIVE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
