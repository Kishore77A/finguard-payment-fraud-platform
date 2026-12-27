import uuid

from sqlalchemy import select

from app.models import AuditLog, FraudAssessment
from app.models.enums import FraudDecision
from tests.fraud_helpers import StubModel
from tests.fraud_stubs import use_payment_fraud
from tests.helpers import headers
from tests.payment_helpers import balances, pay, setup_payment_parties

ALERTS = "/api/v1/fraud/alerts"


def _assessments(session_factory, payment_id=None):
    with session_factory() as db:
        stmt = select(FraudAssessment)
        if payment_id is not None:
            stmt = stmt.where(FraudAssessment.transaction_id == uuid.UUID(payment_id))
        return db.scalars(stmt).all()


def _codes(row):
    return {reason["code"] for reason in row.reasons}


def test_clean_payment_is_authorized_and_assessed(client, session_factory):
    use_payment_fraud(StubModel(0.1))
    p = setup_payment_parties(client, session_factory)
    response = pay(client, p.payer, p, 20_000, device_id="dev-1", ip_country="IN")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "AUTHORIZED"

    rows = _assessments(session_factory, body["id"])
    assert len(rows) == 1
    assert rows[0].decision == FraudDecision.APPROVE
    assert rows[0].model_version == "stub-1"
    assert rows[0].risk_score == 0.1
    assert rows[0].features["history_count"] == 0.0
    with session_factory() as db:
        logs = db.scalars(select(AuditLog).where(AuditLog.transaction_id == uuid.UUID(body["id"]))).all()
    assert "FRAUD_ASSESSED" in [log.action for log in logs]


def test_model_review_holds_the_payment_without_moving_funds(client, session_factory):
    use_payment_fraud(StubModel(0.6))
    p = setup_payment_parties(client, session_factory)
    response = pay(client, p.payer, p, 20_000, device_id="dev-1", ip_country="IN")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "REQUIRES_REVIEW"
    assert body["failure_reason"] is None
    assert balances(client, p.admin, p.source_id) == (500_000, 0)

    row = _assessments(session_factory, body["id"])[0]
    assert row.decision == FraudDecision.REVIEW
    assert "MODEL_ELEVATED_RISK" in _codes(row)
    alerts = client.get(ALERTS, headers=headers(p.admin)).json()
    assert [a["transaction_id"] for a in alerts] == [body["id"]]
    assert alerts[0]["decision"] == "REVIEW"


def test_model_decline_ends_the_payment(client, session_factory):
    use_payment_fraud(StubModel(0.9))
    p = setup_payment_parties(client, session_factory)
    body = pay(client, p.payer, p, 20_000, device_id="dev-1", ip_country="IN").json()
    assert body["status"] == "DECLINED"
    assert body["failure_reason"] == "FRAUD_DECLINED"
    assert balances(client, p.admin, p.source_id) == (500_000, 0)

    row = _assessments(session_factory, body["id"])[0]
    assert row.decision == FraudDecision.DECLINE
    assert "MODEL_HIGH_RISK" in _codes(row)
    alerts = client.get(ALERTS, headers=headers(p.admin)).json()
    assert [a["decision"] for a in alerts] == ["DECLINE"]


def test_missing_model_fails_safe_to_review(client, session_factory):
    use_payment_fraud(None)
    p = setup_payment_parties(client, session_factory)
    body = pay(client, p.payer, p, 20_000, device_id="dev-1", ip_country="IN").json()
    assert body["status"] == "REQUIRES_REVIEW"
    assert balances(client, p.admin, p.source_id) == (500_000, 0)

    row = _assessments(session_factory, body["id"])[0]
    assert row.risk_score is None
    assert row.model_version is None
    assert row.decision == FraudDecision.REVIEW
    assert "MODEL_UNAVAILABLE" in _codes(row)


def test_hard_rule_beats_a_low_score(client, session_factory):
    use_payment_fraud(StubModel(0.01))
    p = setup_payment_parties(client, session_factory, balance_minor=6_000_000)
    body = pay(client, p.payer, p, 5_000_000, device_id="dev-1", ip_country="IN").json()
    assert body["status"] == "REQUIRES_REVIEW"
    assert balances(client, p.admin, p.source_id) == (6_000_000, 0)
    assert "HIGH_AMOUNT" in _codes(_assessments(session_factory, body["id"])[0])


def test_velocity_rule_uses_real_history(client, session_factory):
    use_payment_fraud(StubModel(0.0))
    p = setup_payment_parties(client, session_factory)
    results = [
        pay(client, p.payer, p, 20_000, key=f"k{i}", device_id="dev-1", ip_country="IN").json()
        for i in range(6)
    ]
    assert [r["status"] for r in results] == ["AUTHORIZED"] * 5 + ["REQUIRES_REVIEW"]

    row = _assessments(session_factory, results[5]["id"])[0]
    assert row.features["txn_count_1h"] == 5.0
    assert "VELOCITY" in _codes(row)


def test_replayed_review_payment_is_assessed_once(client, session_factory):
    use_payment_fraud(StubModel(0.6))
    p = setup_payment_parties(client, session_factory)
    first = pay(client, p.payer, p, 20_000, key="r1", device_id="dev-1", ip_country="IN")
    second = pay(client, p.payer, p, 20_000, key="r1", device_id="dev-1", ip_country="IN")
    assert first.json() == second.json()
    assert second.json()["status"] == "REQUIRES_REVIEW"
    assert second.headers["idempotent-replayed"] == "true"
    assert len(_assessments(session_factory)) == 1


def test_new_device_is_detected_from_history(client, session_factory):
    use_payment_fraud(StubModel(0.0))
    p = setup_payment_parties(client, session_factory)
    first = pay(client, p.payer, p, 20_000, key="d1", device_id="dev-1", ip_country="IN").json()
    second = pay(client, p.payer, p, 20_000, key="d2", device_id="dev-2", ip_country="IN").json()
    assert second["status"] == "AUTHORIZED"
    assert _assessments(session_factory, first["id"])[0].features["device_is_new"] == 0.0
    row = _assessments(session_factory, second["id"])[0]
    assert row.features["device_is_new"] == 1.0
    assert row.features["history_count"] == 1.0
