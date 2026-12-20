from app.core.security import hash_password
from app.models import User
from app.models.enums import UserRole

PASSWORD = "S3cure-pass!"


def headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def register_and_login(client, email: str, full_name: str = "Test User") -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": full_name, "email": email, "password": PASSWORD},
    )
    assert response.status_code == 201, response.text
    return login(client, email)


def login(client, email: str) -> str:
    response = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def make_admin_token(client, session_factory, email: str = "admin@example.com") -> str:
    with session_factory() as db:
        db.add(
            User(
                full_name="Admin",
                email=email,
                password_hash=hash_password(PASSWORD),
                role=UserRole.ADMIN,
            )
        )
        db.commit()
    return login(client, email)
