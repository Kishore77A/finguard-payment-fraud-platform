import os

# Provide defaults so tests run even without a .env file.
os.environ.setdefault("DATABASE_URL", "postgresql+psycopg://finguard:finguard_dev_pw@localhost:5432/finguard")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET_KEY", "test-secret")

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)
