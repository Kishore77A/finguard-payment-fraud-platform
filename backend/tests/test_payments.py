import uuid

import pytest
from sqlalchemy import select

from app.models import AuditLog, IdempotencyRecord, Transaction
from tests.helpers import headers, register_and_login
from tests.payment_helpers import balances, pay, setup_payment_parties

PAYMENTS = "/api/v1/payments"


def _body(parties, amount=20_000):
    return {
        "source_account_id": parties.source_id,
        "destination_account_id": parties.dest_id,
        "amount_minor": amount,
    }


def test_authorized_payment_holds_funds(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    response = pay(client, p.payer, p, 150_000)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "AUTHORIZED"
    assert body["amount_minor"] == 150_000
    assert body["failure_reason"] is None
    assert balances(client, p.admin, p.source_id) == (350_000, 150_000)
    assert balances(client, p.admin, p.dest_id) == (0, 0)


def test_payment_requires_auth(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    response = client.post(PAYMENTS, json=_body(p), headers={"Idempotency-Key": "k1"})
    assert response.status_code == 401


def test_payment_requires_idempotency_key(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    response = client.post(PAYMENTS, json=_body(p), headers=headers(p.payer))
    assert response.status_code == 422


def test_replayed_request_returns_same_payment(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    first = pay(client, p.payer, p, 150_000, key="order-1")
    second = pay(client, p.payer, p, 150_000, key="order-1")
    assert first.status_code == second.status_code == 201
    assert second.json() == first.json()
    assert "idempotent-replayed" not in first.headers
    assert second.headers["idempotent-replayed"] == "true"
    assert balances(client, p.admin, p.source_id) == (350_000, 150_000)
    with session_factory() as db:
        assert len(db.scalars(select(Transaction)).all()) == 1
        records = db.scalars(select(IdempotencyRecord)).all()
        assert len(records) == 1
        assert records[0].response_status == 201


def test_same_key_with_different_body_is_rejected(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    assert pay(client, p.payer, p, 150_000, key="order-1").status_code == 201
    response = pay(client, p.payer, p, 160_000, key="order-1")
    assert response.status_code == 422
    assert balances(client, p.admin, p.source_id) == (350_000, 150_000)


def test_insufficient_funds_is_declined_and_replayable(client, session_factory):
    p = setup_payment_parties(client, session_factory, balance_minor=100_000)
    response = pay(client, p.payer, p, 150_000, key="big-1")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "DECLINED"
    assert body["failure_reason"] == "INSUFFICIENT_FUNDS"
    assert balances(client, p.admin, p.source_id) == (100_000, 0)
    again = pay(client, p.payer, p, 150_000, key="big-1")
    assert again.json()["id"] == body["id"]


@pytest.mark.parametrize(
    "amount,expected_status,expected_reason",
    [(100_666, "DECLINED", "GATEWAY_DECLINED"), (100_500, "FAILED", "GATEWAY_ERROR")],
)
def test_gateway_outcomes(client, session_factory, amount, expected_status, expected_reason):
    p = setup_payment_parties(client, session_factory)
    response = pay(client, p.payer, p, amount)
    assert response.status_code == 201
    assert response.json()["status"] == expected_status
    assert response.json()["failure_reason"] == expected_reason
    assert balances(client, p.admin, p.source_id) == (500_000, 0)


def test_cannot_pay_from_someone_elses_account(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    other = register_and_login(client, "other@example.com")
    assert pay(client, other, p, 20_000).status_code == 404
    assert balances(client, p.admin, p.source_id) == (500_000, 0)


def test_source_and_destination_must_differ(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    response = pay(client, p.payer, p, 20_000, destination_account_id=p.source_id)
    assert response.status_code == 422


@pytest.mark.parametrize("amount", [0, -1])
def test_invalid_amounts_are_rejected(client, session_factory, amount):
    p = setup_payment_parties(client, session_factory)
    assert pay(client, p.payer, p, amount).status_code == 422


def test_unknown_destination_is_404(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    response = pay(client, p.payer, p, 20_000, destination_account_id=str(uuid.uuid4()))
    assert response.status_code == 404


@pytest.mark.parametrize("which", ["source", "dest"])
def test_frozen_account_blocks_payment(client, session_factory, which):
    p = setup_payment_parties(client, session_factory)
    account_id = getattr(p, f"{which}_id")
    frozen = client.patch(
        f"/api/v1/accounts/{account_id}/status", json={"status": "FROZEN"}, headers=headers(p.admin)
    )
    assert frozen.status_code == 200
    assert pay(client, p.payer, p, 20_000).status_code == 409
    assert balances(client, p.admin, p.source_id) == (500_000, 0)


def test_get_payment_visibility(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = pay(client, p.payer, p, 20_000).json()["id"]
    url = f"{PAYMENTS}/{payment_id}"
    assert client.get(url, headers=headers(p.payer)).status_code == 200
    assert client.get(url, headers=headers(p.admin)).status_code == 200
    other = register_and_login(client, "other@example.com")
    assert client.get(url, headers=headers(other)).status_code == 404
    assert client.get(f"{PAYMENTS}/{uuid.uuid4()}", headers=headers(p.payer)).status_code == 404


def test_history_newest_first_with_filters(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    first = pay(client, p.payer, p, 150_000, key="k1").json()["id"]
    second = pay(client, p.payer, p, 100_666, key="k2").json()["id"]
    third = pay(client, p.payer, p, 20_000, key="k3").json()["id"]

    listing = client.get(PAYMENTS, headers=headers(p.payer))
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()] == [third, second, first]

    declined = client.get(f"{PAYMENTS}?status=DECLINED", headers=headers(p.payer)).json()
    assert [item["id"] for item in declined] == [second]

    page = client.get(f"{PAYMENTS}?limit=1&offset=1", headers=headers(p.payer)).json()
    assert [item["id"] for item in page] == [second]

    assert client.get(f"{PAYMENTS}?limit=0", headers=headers(p.payer)).status_code == 422


def test_history_only_shows_own_payments(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    pay(client, p.payer, p, 20_000)
    other = register_and_login(client, "other@example.com")
    assert client.get(PAYMENTS, headers=headers(other)).json() == []


def test_payment_writes_audit_trail(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = uuid.UUID(pay(client, p.payer, p, 20_000).json()["id"])
    with session_factory() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.transaction_id == payment_id)).all()
    actions = [log.action for log in logs]
    assert actions.count("PAYMENT_CREATED") == 1
    assert actions.count("PAYMENT_STATUS_CHANGED") == 2
    moves = {
        (log.details["from"], log.details["to"])
        for log in logs
        if log.action == "PAYMENT_STATUS_CHANGED"
    }
    assert moves == {("PENDING", "PROCESSING"), ("PROCESSING", "AUTHORIZED")}
