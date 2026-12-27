import os

# Set before the app is imported. Real environment variables beat the .env file.
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://finguard:finguard_dev_pw@localhost:5432/finguard")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-pytest-only-0123456789abcdef"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database import get_db
from app.main import app
from app.models import Base
from tests.fraud_stubs import PERMISSIVE_POLICY, ApproveAllModel, use_payment_fraud


def _test_database_url() -> str:
    url = make_url(get_settings().database_url)
    return url.set(database=f"{url.database}_test").render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def test_engine():
    url = _test_database_url()
    assert make_url(url).database.endswith("_test"), "refusing to touch a non-test database"
    engine = create_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(test_engine):
    factory = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    yield factory
    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with test_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def client(session_factory):
    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    # Payment-engine tests run with a fraud check that approves everything. Tests about
    # fraud screening replace it with use_payment_fraud(...).
    use_payment_fraud(ApproveAllModel(), PERMISSIVE_POLICY)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture(scope="session", autouse=True)
def fast_password_hashing():
    """Tests only: use a cheap Argon2 setting so setup is fast. Production keeps the defaults."""
    from argon2 import PasswordHasher

    from app.core import security

    original = security._hasher
    security._hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    yield
    security._hasher = original
