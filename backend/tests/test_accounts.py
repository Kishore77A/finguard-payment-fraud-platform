import uuid

from sqlalchemy import select

from app.core.config import get_settings
from app.models import AuditLog
from tests.helpers import headers, make_admin_token, register_and_login

BASE = "/api/v1/accounts"


def _create(client, token, **body):
    return client.post(BASE, json=body, headers=headers(token))


def _account_id(client, token, **body):
    response = _create(client, token, **body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _me(client, token):
    return client.get("/api/v1/auth/me", headers=headers(token)).json()


def _set_status(client, token, account_id, new_status):
    return client.patch(
        f"{BASE}/{account_id}/status", json={"status": new_status}, headers=headers(token)
    )


def _fund(client, token, account_id, amount):
    return client.post(
        f"/api/v1/admin/accounts/{account_id}/fund",
        json={"amount_minor": amount},
        headers=headers(token),
    )


def test_create_account_defaults(client):
    token = register_and_login(client, "a@example.com")
    response = _create(client, token)
    assert response.status_code == 201
    body = response.json()
    assert body["currency"] == "INR"
    assert body["account_type"] == "CUSTOMER"
    assert body["status"] == "ACTIVE"
    assert body["available_balance_minor"] == 0
    assert body["held_balance_minor"] == 0
    assert body["user_id"] == _me(client, token)["id"]


def test_create_account_requires_auth(client):
    assert client.post(BASE, json={}).status_code == 401


def test_create_account_rejects_unsupported_currency(client):
    token = register_and_login(client, "a@example.com")
    assert _create(client, token, currency="USD").status_code == 422


def test_customer_cannot_create_merchant_account(client):
    token = register_and_login(client, "a@example.com")
    assert _create(client, token, account_type="MERCHANT").status_code == 403


def test_customer_cannot_create_account_for_someone_else(client):
    token_a = register_and_login(client, "a@example.com")
    token_b = register_and_login(client, "b@example.com")
    other_id = _me(client, token_b)["id"]
    assert _create(client, token_a, user_id=other_id).status_code == 403


def test_admin_creates_merchant_account_for_user(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token_b = register_and_login(client, "b@example.com")
    other_id = _me(client, token_b)["id"]
    response = _create(client, admin, user_id=other_id, account_type="MERCHANT")
    assert response.status_code == 201
    assert response.json()["user_id"] == other_id
    assert response.json()["account_type"] == "MERCHANT"


def test_admin_create_for_unknown_user_is_404(client, session_factory):
    admin = make_admin_token(client, session_factory)
    assert _create(client, admin, user_id=str(uuid.uuid4())).status_code == 404


def test_list_returns_only_own_accounts(client):
    token_a = register_and_login(client, "a@example.com")
    token_b = register_and_login(client, "b@example.com")
    _account_id(client, token_a)
    _account_id(client, token_a)
    _account_id(client, token_b)
    response = client.get(BASE, headers=headers(token_a))
    assert response.status_code == 200
    accounts = response.json()
    assert len(accounts) == 2
    assert all(a["user_id"] == _me(client, token_a)["id"] for a in accounts)


def test_get_own_account(client):
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    response = client.get(f"{BASE}/{account_id}", headers=headers(token))
    assert response.status_code == 200
    assert response.json()["id"] == account_id


def test_get_other_users_account_is_404(client):
    token_a = register_and_login(client, "a@example.com")
    token_b = register_and_login(client, "b@example.com")
    account_id = _account_id(client, token_a)
    assert client.get(f"{BASE}/{account_id}", headers=headers(token_b)).status_code == 404


def test_admin_can_get_any_account(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    assert client.get(f"{BASE}/{account_id}", headers=headers(admin)).status_code == 200


def test_customer_cannot_change_status(client):
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    assert _set_status(client, token, account_id, "FROZEN").status_code == 403


def test_admin_freezes_and_unfreezes(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    response = _set_status(client, admin, account_id, "FROZEN")
    assert response.status_code == 200
    assert response.json()["status"] == "FROZEN"
    response = _set_status(client, admin, account_id, "ACTIVE")
    assert response.status_code == 200
    assert response.json()["status"] == "ACTIVE"


def test_closed_is_terminal(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    assert _set_status(client, admin, account_id, "CLOSED").status_code == 200
    assert _set_status(client, admin, account_id, "ACTIVE").status_code == 409


def test_cannot_close_account_with_balance(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    assert _fund(client, admin, account_id, 5000).status_code == 200
    assert _set_status(client, admin, account_id, "CLOSED").status_code == 409


def test_admin_fund_adds_balance(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    assert _fund(client, admin, account_id, 150000).json()["available_balance_minor"] == 150000
    assert _fund(client, admin, account_id, 50000).json()["available_balance_minor"] == 200000


def test_customer_cannot_fund(client):
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    assert _fund(client, token, account_id, 1000).status_code == 403


def test_fund_rejects_invalid_amounts(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    assert _fund(client, admin, account_id, 0).status_code == 422
    assert _fund(client, admin, account_id, -5).status_code == 422
    assert _fund(client, admin, account_id, 100_000_001).status_code == 422


def test_cannot_fund_frozen_account(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    _set_status(client, admin, account_id, "FROZEN")
    assert _fund(client, admin, account_id, 1000).status_code == 409


def test_fund_disabled_outside_development(client, session_factory, monkeypatch):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    monkeypatch.setattr(get_settings(), "environment", "production")
    assert _fund(client, admin, account_id, 1000).status_code == 404


def test_status_change_writes_audit_log(client, session_factory):
    admin = make_admin_token(client, session_factory)
    token = register_and_login(client, "a@example.com")
    account_id = _account_id(client, token)
    _set_status(client, admin, account_id, "FROZEN")
    with session_factory() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "ACCOUNT_STATUS_CHANGED")).all()
    assert len(logs) == 1
    assert logs[0].details["to"] == "FROZEN"
    assert logs[0].details["account_id"] == account_id
