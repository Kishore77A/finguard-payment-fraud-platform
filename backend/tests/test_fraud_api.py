import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.fraud.model import get_fraud_model
from app.main import app
from app.models import FraudAssessment, Transaction
from app.models.enums import FraudDecision, RiskLevel
from tests.fraud_helpers import StubModel
from tests.helpers import headers
from tests.payment_helpers import pay, setup_payment_parties

ASSESS = "/api/v1/fraud/assess"
ALERTS = "/api/v1/fraud/alerts"


def _body(p, amount=20_000, **extra):
    return {
        "source_account_id": p.source_id,
        "destination_account_id": p.dest_id,
        "amount_minor": amount,
        **extra,
    }


def _use_model(model):
    app.dependency_overrides[get_fraud_model] = lambda: model  # cleared by the client fixture


def test_assess_requires_an_admin(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    assert client.post(ASSESS, json=_body(p)).status_code == 401
    assert client.post(ASSESS, json=_body(p), headers=headers(p.payer)).status_code == 403


def test_assess_approves_an_ordinary_payment(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _use_model(StubModel(0.1))
    response = client.post(ASSESS, json=_body(p), headers=headers(p.admin))
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "APPROVE"
    assert body["risk_level"] == "LOW"
    assert body["risk_score"] == 0.1
    assert body["model_version"] == "stub-1"
    assert body["model_status"] == "OK"
    assert body["reasons"] == []
    assert body["features"]["history_count"] == 0.0


def test_assess_routes_a_large_cold_start_payment_to_review(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _use_model(StubModel(0.1))
    body = client.post(ASSESS, json=_body(p, 6_000_000, device_id="d1", ip_country="in"), headers=headers(p.admin)).json()
    codes = {reason["code"] for reason in body["reasons"]}
    assert body["decision"] == "REVIEW"
    assert body["risk_level"] == "MEDIUM"
    assert {"HIGH_AMOUNT", "COLD_START_HIGH_AMOUNT"} <= codes


def test_assess_without_a_model_fails_safe(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _use_model(None)
    body = client.post(ASSESS, json=_body(p), headers=headers(p.admin)).json()
    assert body["decision"] == "REVIEW"
    assert body["risk_score"] is None
    assert body["model_status"] == "UNAVAILABLE"
    assert body["reasons"][-1]["code"] == "MODEL_UNAVAILABLE"


def test_assess_validates_accounts_and_input(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _use_model(StubModel())
    admin = headers(p.admin)
    assert client.post(ASSESS, json=_body(p, source_account_id=str(uuid.uuid4())), headers=admin).status_code == 404
    assert client.post(ASSESS, json=_body(p, destination_account_id=str(uuid.uuid4())), headers=admin).status_code == 404
    assert client.post(ASSESS, json=_body(p, 0), headers=admin).status_code == 422
    assert client.post(ASSESS, json=_body(p, ip_country="India"), headers=admin).status_code == 422


def test_assess_is_a_dry_run(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _use_model(StubModel(0.9))
    assert client.post(ASSESS, json=_body(p), headers=headers(p.admin)).json()["decision"] == "DECLINE"
    with session_factory() as db:
        assert db.scalars(select(FraudAssessment)).all() == []
        assert db.scalars(select(Transaction)).all() == []


def _insert(session_factory, transaction_id, decision, level, score, created_at):
    with session_factory() as db:
        db.add(
            FraudAssessment(
                transaction_id=uuid.UUID(transaction_id),
                risk_score=score,
                risk_level=level,
                decision=decision,
                model_version="stub-1",
                features={"x": 1.0},
                reasons=[{"source": "rule", "code": "HIGH_AMOUNT", "message": "m"}],
                created_at=created_at,
            )
        )
        db.commit()


def _alert_fixture(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    ids = [pay(client, p.payer, p, 20_000, key=f"k{i}").json()["id"] for i in range(4)]
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    plan = [
        (FraudDecision.APPROVE, RiskLevel.LOW, 0.05),
        (FraudDecision.REVIEW, RiskLevel.MEDIUM, 0.6),
        (FraudDecision.DECLINE, RiskLevel.HIGH, 0.95),
        (FraudDecision.REVIEW, RiskLevel.MEDIUM, None),
    ]
    for index, (decision, level, score) in enumerate(plan):
        _insert(session_factory, ids[index], decision, level, score, base + timedelta(hours=index))
    return p, ids


def test_alerts_list_only_review_and_decline_newest_first(client, session_factory):
    p, ids = _alert_fixture(client, session_factory)
    response = client.get(ALERTS, headers=headers(p.admin))
    assert response.status_code == 200
    alerts = response.json()
    assert [a["transaction_id"] for a in alerts] == [ids[3], ids[2], ids[1]]
    assert [a["decision"] for a in alerts] == ["REVIEW", "DECLINE", "REVIEW"]
    assert alerts[0]["risk_score"] is None
    assert alerts[1]["reasons"][0]["code"] == "HIGH_AMOUNT"


def test_alerts_filters_and_paging(client, session_factory):
    p, ids = _alert_fixture(client, session_factory)
    admin = headers(p.admin)
    declined = client.get(f"{ALERTS}?decision=DECLINE", headers=admin).json()
    assert [a["transaction_id"] for a in declined] == [ids[2]]
    assert [a["transaction_id"] for a in client.get(f"{ALERTS}?limit=1", headers=admin).json()] == [ids[3]]
    assert [a["transaction_id"] for a in client.get(f"{ALERTS}?limit=1&offset=1", headers=admin).json()] == [ids[2]]
    assert client.get(f"{ALERTS}?decision=APPROVE", headers=admin).status_code == 422
    assert client.get(f"{ALERTS}?limit=0", headers=admin).status_code == 422


def test_alerts_require_an_admin(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    assert client.get(ALERTS).status_code == 401
    assert client.get(ALERTS, headers=headers(p.payer)).status_code == 403
