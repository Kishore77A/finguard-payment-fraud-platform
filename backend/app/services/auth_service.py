from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.models.enums import UserRole
from app.models.user import User
from app.repositories.user_repository import UserRepository

# Used so that login for an unknown email costs the same time as a wrong password.
_DUMMY_HASH = hash_password("not-a-real-password")


class EmailAlreadyRegistered(Exception):
    pass


class InvalidCredentials(Exception):
    pass


class AuthService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.users = UserRepository(db)

    def register(self, full_name: str, email: str, password: str) -> User:
        email = email.strip().lower()
        if self.users.get_by_email(email) is not None:
            raise EmailAlreadyRegistered()

        user = User(
            full_name=full_name.strip(),
            email=email,
            password_hash=hash_password(password),
            role=UserRole.CUSTOMER,
        )
        try:
            self.users.add(user)
            self.db.commit()
        except IntegrityError:
            # Two simultaneous registrations: the unique index decides the winner.
            self.db.rollback()
            raise EmailAlreadyRegistered()
        return user

    def login(self, email: str, password: str) -> str:
        user = self.users.get_by_email(email.strip().lower())
        stored_hash = user.password_hash if user is not None else _DUMMY_HASH
        password_ok = verify_password(password, stored_hash)
        if user is None or not password_ok or not user.is_active:
            raise InvalidCredentials()
        return create_access_token(user.id, user.role.value)
