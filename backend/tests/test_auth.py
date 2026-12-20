from app.core.security import hash_password
from app.models import User
from app.models.enums import UserRole

REGISTER = {"full_name": "Asha Rao", "email": "asha@example.com", "password": "S3cure-pass!"}
ADMIN = {"email": "admin@example.com", "password": "Adm1n-pass!"}


def _register(client, **overrides):
    return client.post("/api/v1/auth/register", json={**REGISTER, **overrides})


def _token(client, email=REGISTER["email"], password=REGISTER["password"]):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _create_admin(session_factory):
    with session_factory() as db:
        db.add(
            User(
                full_name="Admin",
                email=ADMIN["email"],
                password_hash=hash_password(ADMIN["password"]),
                role=UserRole.ADMIN,
            )
        )
        db.commit()


def test_register_success(client):
    response = _register(client)
    assert response.status_code == 201
    body = response.json()
    assert body["email"] == "asha@example.com"
    assert body["role"] == "CUSTOMER"
    assert "password" not in body and "password_hash" not in body


def test_register_duplicate_email_is_conflict(client):
    assert _register(client).status_code == 201
    assert _register(client, email="ASHA@Example.com").status_code == 409


def test_register_rejects_short_password(client):
    assert _register(client, password="short").status_code == 422


def test_register_ignores_role_field(client):
    response = _register(client, role="ADMIN")
    assert response.status_code == 201
    assert response.json()["role"] == "CUSTOMER"


def test_login_success(client):
    _register(client)
    assert _token(client)


def test_login_wrong_password(client):
    _register(client)
    response = client.post(
        "/api/v1/auth/login", json={"email": REGISTER["email"], "password": "wrong-password"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_login_unknown_email_gives_same_error(client):
    response = client.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever123"}
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid email or password"


def test_me_requires_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401


def test_me_returns_current_user(client):
    _register(client)
    response = client.get("/api/v1/auth/me", headers=_headers(_token(client)))
    assert response.status_code == 200
    assert response.json()["email"] == "asha@example.com"


def test_me_rejects_garbage_token(client):
    assert client.get("/api/v1/auth/me", headers=_headers("not-a-token")).status_code == 401


def test_admin_ping_requires_token(client):
    assert client.get("/api/v1/admin/ping").status_code == 401


def test_admin_ping_forbidden_for_customer(client):
    _register(client)
    response = client.get("/api/v1/admin/ping", headers=_headers(_token(client)))
    assert response.status_code == 403


def test_admin_ping_allowed_for_admin(client, session_factory):
    _create_admin(session_factory)
    token = _token(client, ADMIN["email"], ADMIN["password"])
    response = client.get("/api/v1/admin/ping", headers=_headers(token))
    assert response.status_code == 200
    assert "Admin" in response.json()["message"]
