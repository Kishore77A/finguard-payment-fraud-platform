from dataclasses import dataclass

from tests.helpers import headers, make_admin_token, register_and_login


@dataclass
class Parties:
    admin: str
    payer: str
    shop: str
    source_id: str
    dest_id: str


def setup_payment_parties(client, session_factory, balance_minor: int = 500_000) -> Parties:
    admin = make_admin_token(client, session_factory)
    payer = register_and_login(client, "payer@example.com", "Payer")
    shop = register_and_login(client, "shop@example.com", "Shop")

    source = client.post("/api/v1/accounts", json={}, headers=headers(payer))
    assert source.status_code == 201, source.text
    shop_user_id = client.get("/api/v1/auth/me", headers=headers(shop)).json()["id"]
    dest = client.post(
        "/api/v1/accounts",
        json={"user_id": shop_user_id, "account_type": "MERCHANT"},
        headers=headers(admin),
    )
    assert dest.status_code == 201, dest.text

    source_id = source.json()["id"]
    if balance_minor:
        funded = client.post(
            f"/api/v1/admin/accounts/{source_id}/fund",
            json={"amount_minor": balance_minor},
            headers=headers(admin),
        )
        assert funded.status_code == 200, funded.text
    return Parties(admin, payer, shop, source_id, dest.json()["id"])


def pay(client, token: str, parties: Parties, amount: int, key: str = "key-1", **overrides):
    body = {
        "source_account_id": parties.source_id,
        "destination_account_id": parties.dest_id,
        "amount_minor": amount,
        **overrides,
    }
    return client.post(
        "/api/v1/payments", json=body, headers={**headers(token), "Idempotency-Key": key}
    )


def balances(client, token: str, account_id: str) -> tuple[int, int]:
    response = client.get(f"/api/v1/accounts/{account_id}", headers=headers(token))
    assert response.status_code == 200, response.text
    body = response.json()
    return body["available_balance_minor"], body["held_balance_minor"]
