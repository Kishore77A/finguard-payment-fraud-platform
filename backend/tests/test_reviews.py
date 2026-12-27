import uuid

from sqlalchemy import select

from app.models import AuditLog
from tests.fraud_helpers import StubModel
from tests.fraud_stubs import use_payment_fraud
from tests.helpers import headers
from tests.ledger_helpers import assert_consistent, capture
from tests.parallel import run_parallel
from tests.payment_helpers import balances, pay, setup_payment_parties

REVIEWS = "/api/v1/admin/reviews"


def approve(client, token, payment_id, note=None):
    return client.post(
        f"{REVIEWS}/{payment_id}/approve", json={"note": note} if note else None, headers=headers(token)
    )


def reject(client, token, payment_id, note=None):
    return client.post(
        f"{REVIEWS}/{payment_id}/reject", json={"note": note} if note else None, headers=headers(token)
    )


def held_payment(client, session_factory, amount=20_000, balance=500_000, key="held-1"):
    """A payment that fraud screening sent to REQUIRES_REVIEW."""
    use_payment_fraud(StubModel(0.6))
    p = setup_payment_parties(client, session_factory, balance_minor=balance)
    response = pay(client, p.payer, p, amount, key=key, device_id="dev-1", ip_country="IN")
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "REQUIRES_REVIEW", response.text
    return p, response.json()["id"]


def _logs(session_factory, payment_id):
    with session_factory() as db:
        return db.scalars(select(AuditLog).where(AuditLog.transaction_id == uuid.UUID(payment_id))).all()


def test_queue_lists_only_held_payments_oldest_first(client, session_factory):
    p, first = held_payment(client, session_factory)
    second = pay(client, p.payer, p, 30_000, key="held-2", device_id="dev-1", ip_country="IN").json()["id"]
    use_payment_fraud(StubModel(0.1))
    clean = pay(client, p.payer, p, 40_000, key="clean-1", device_id="dev-1", ip_country="IN").json()
    assert clean["status"] == "AUTHORIZED"

    response = client.get(REVIEWS, headers=headers(p.admin))
    assert response.status_code == 200
    items = response.json()
    assert [item["payment"]["id"] for item in items] == [first, second]
    assert items[0]["payment"]["status"] == "REQUIRES_REVIEW"
    assert items[0]["risk_level"] == "MEDIUM"
    assert items[0]["model_version"] == "stub-1"
    assert "MODEL_ELEVATED_RISK" in {reason["code"] for reason in items[0]["reasons"]}

    page = client.get(f"{REVIEWS}?limit=1&offset=1", headers=headers(p.admin)).json()
    assert [item["payment"]["id"] for item in page] == [second]
    assert client.get(f"{REVIEWS}?limit=0", headers=headers(p.admin)).status_code == 422


def test_review_endpoints_require_an_admin(client, session_factory):
    p, payment_id = held_payment(client, session_factory)
    assert client.get(REVIEWS).status_code == 401
    assert client.get(REVIEWS, headers=headers(p.payer)).status_code == 403
    assert client.post(f"{REVIEWS}/{payment_id}/approve").status_code == 401
    assert approve(client, p.payer, payment_id).status_code == 403
    assert reject(client, p.payer, payment_id).status_code == 403
    assert approve(client, p.admin, str(uuid.uuid4())).status_code == 404
    assert reject(client, p.admin, str(uuid.uuid4())).status_code == 404


def test_approve_authorizes_and_the_payment_can_be_captured(client, session_factory):
    p, payment_id = held_payment(client, session_factory)
    response = approve(client, p.admin, payment_id, note="verified by phone")
    assert response.status_code == 200
    assert response.json()["status"] == "AUTHORIZED"
    assert balances(client, p.admin, p.source_id) == (480_000, 20_000)

    logs = _logs(session_factory, payment_id)
    approvals = [log for log in logs if log.action == "PAYMENT_REVIEW_APPROVED"]
    assert len(approvals) == 1
    assert approvals[0].details["note"] == "verified by phone"
    moves = {(log.details["from"], log.details["to"]) for log in logs if log.action == "PAYMENT_STATUS_CHANGED"}
    assert ("REQUIRES_REVIEW", "AUTHORIZED") in moves

    captured = capture(client, p.payer, payment_id)
    assert captured.status_code == 200
    assert captured.json()["status"] == "CAPTURED"
    assert balances(client, p.admin, p.dest_id) == (20_000, 0)
    assert_consistent(client, p.admin)


def test_approving_twice_or_approving_a_normal_payment_is_a_conflict(client, session_factory):
    p, payment_id = held_payment(client, session_factory)
    assert approve(client, p.admin, payment_id).status_code == 200
    assert approve(client, p.admin, payment_id).status_code == 409
    assert balances(client, p.admin, p.source_id) == (480_000, 20_000)

    use_payment_fraud(StubModel(0.1))
    normal = pay(client, p.payer, p, 30_000, key="normal-1", device_id="dev-1", ip_country="IN").json()["id"]
    assert approve(client, p.admin, normal).status_code == 409


def test_approve_declines_when_the_funds_are_gone(client, session_factory):
    p, held = held_payment(client, session_factory, amount=20_000, balance=30_000)
    use_payment_fraud(StubModel(0.1))
    other = pay(client, p.payer, p, 20_000, key="other-1", device_id="dev-1", ip_country="IN").json()
    assert other["status"] == "AUTHORIZED"
    assert balances(client, p.admin, p.source_id) == (10_000, 20_000)

    response = approve(client, p.admin, held)
    assert response.status_code == 200
    assert response.json()["status"] == "DECLINED"
    assert response.json()["failure_reason"] == "INSUFFICIENT_FUNDS"
    assert balances(client, p.admin, p.source_id) == (10_000, 20_000)


def test_approve_during_a_gateway_outage_keeps_the_payment_in_review(client, session_factory):
    p, held = held_payment(client, session_factory, amount=100_500)  # amounts ending in 500 fail the gateway
    assert approve(client, p.admin, held).status_code == 503
    current = client.get(f"/api/v1/payments/{held}", headers=headers(p.admin)).json()
    assert current["status"] == "REQUIRES_REVIEW"
    assert balances(client, p.admin, p.source_id) == (500_000, 0)


def test_approve_is_blocked_by_a_frozen_account(client, session_factory):
    p, held = held_payment(client, session_factory)
    frozen = client.patch(
        f"/api/v1/accounts/{p.dest_id}/status", json={"status": "FROZEN"}, headers=headers(p.admin)
    )
    assert frozen.status_code == 200
    assert approve(client, p.admin, held).status_code == 409
    current = client.get(f"/api/v1/payments/{held}", headers=headers(p.admin)).json()
    assert current["status"] == "REQUIRES_REVIEW"


def test_reject_declines_without_touching_funds(client, session_factory):
    p, held = held_payment(client, session_factory)
    response = reject(client, p.admin, held, note="customer denied this payment")
    assert response.status_code == 200
    assert response.json()["status"] == "DECLINED"
    assert response.json()["failure_reason"] == "REJECTED_BY_REVIEWER"
    assert balances(client, p.admin, p.source_id) == (500_000, 0)

    rejections = [log for log in _logs(session_factory, held) if log.action == "PAYMENT_REVIEW_REJECTED"]
    assert len(rejections) == 1
    assert rejections[0].details["note"] == "customer denied this payment"
    assert reject(client, p.admin, held).status_code == 409
    assert approve(client, p.admin, held).status_code == 409
    assert client.get(REVIEWS, headers=headers(p.admin)).json() == []


def test_parallel_approvals_hold_funds_once(client, session_factory):
    p, held = held_payment(client, session_factory)
    responses = run_parallel(lambda c, i: approve(c, p.admin, held), 4)
    assert sorted(r.status_code for r in responses) == [200, 409, 409, 409]
    assert balances(client, p.admin, p.source_id) == (480_000, 20_000)
    with session_factory() as db:
        approvals = db.scalars(select(AuditLog).where(AuditLog.action == "PAYMENT_REVIEW_APPROVED")).all()
    assert len(approvals) == 1
