import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.fraud.engine import assess
from app.models import FraudAssessment, ModelVersion
from app.models.enums import FraudDecision, RiskLevel
from app.repositories.fraud_repository import FraudRepository
from app.services.fraud_service import FraudService
from tests.fraud_helpers import StubModel, neutral_features
from tests.helpers import headers
from tests.payment_helpers import pay, setup_payment_parties


def _user_id(client, token):
    return uuid.UUID(client.get("/api/v1/auth/me", headers=headers(token)).json()["id"])


def _three_payments(client, p):
    pay(client, p.payer, p, 20_000, key="k1", device_id="dev-1", ip_country="in")
    pay(client, p.payer, p, 30_000, key="k2", device_id="dev-1", ip_country="IN")
    pay(client, p.payer, p, 100_666, key="k3", device_id="dev-2", ip_country="IN")  # gateway declines this


def test_history_is_ordered_and_mapped(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _three_payments(client, p)
    uid = _user_id(client, p.payer)
    with session_factory() as db:
        events = FraudRepository(db).load_history(uid, datetime.now(timezone.utc) + timedelta(minutes=1))
    assert [e.amount_minor for e in events] == [20_000, 30_000, 100_666]
    assert [e.device_id for e in events] == ["dev-1", "dev-1", "dev-2"]
    assert [e.failed for e in events] == [False, False, True]
    assert all(e.country == "IN" for e in events)
    assert all(e.destination_id == p.dest_id for e in events)
    assert [e.timestamp for e in events] == sorted(e.timestamp for e in events)


def test_history_excludes_the_scored_transaction_and_future_rows(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _three_payments(client, p)
    uid = _user_id(client, p.payer)
    far_future = datetime.now(timezone.utc) + timedelta(minutes=1)
    with session_factory() as db:
        repo = FraudRepository(db)
        events = repo.load_history(uid, far_future)
        assert len(events) == 3
        from app.models import Transaction

        second = db.scalars(select(Transaction).where(Transaction.amount_minor == 30_000)).one()
        assert len(repo.load_history(uid, far_future, exclude_id=second.id)) == 2
        assert repo.load_history(uid, datetime(2000, 1, 1, tzinfo=timezone.utc)) == []


def test_history_belongs_to_the_paying_user_only(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _three_payments(client, p)
    shop_id = _user_id(client, p.shop)
    with session_factory() as db:
        events = FraudRepository(db).load_history(shop_id, datetime.now(timezone.utc) + timedelta(minutes=1))
    assert events == []


def test_assess_payment_uses_real_history(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    _three_payments(client, p)
    uid = _user_id(client, p.payer)
    with session_factory() as db:
        service = FraudService(db, StubModel(0.1))
        result = service.assess_payment(
            uid, uuid.UUID(p.dest_id), 20_000, device_id="dev-new", ip_country="IN"
        )
    assert result.features["history_count"] == 3.0
    assert result.features["txn_count_1h"] == 3.0
    assert result.features["failed_attempts_1h"] == 1.0
    assert result.features["device_is_new"] == 1.0
    assert result.features["new_destination"] == 0.0
    assert result.features["country_mismatch"] == 0.0
    assert result.decision == FraudDecision.APPROVE


def test_record_persists_an_assessment(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = uuid.UUID(pay(client, p.payer, p, 20_000).json()["id"])
    assessment = assess(neutral_features(), 20_000, StubModel(0.1))
    with session_factory() as db:
        FraudService(db, StubModel(0.1)).record(payment_id, assessment)
        db.commit()
    with session_factory() as db:
        row = db.scalars(select(FraudAssessment).where(FraudAssessment.model_version == "stub-1")).one()
    assert row.transaction_id == payment_id
    assert row.risk_score == 0.1
    assert row.decision == FraudDecision.APPROVE
    assert row.risk_level == RiskLevel.LOW
    assert row.model_version == "stub-1"
    assert row.features["history_count"] == 20.0


def test_an_assessment_without_a_score_can_be_stored(client, session_factory):
    p = setup_payment_parties(client, session_factory)
    payment_id = uuid.UUID(pay(client, p.payer, p, 20_000).json()["id"])
    assessment = assess(neutral_features(), 20_000, None)
    with session_factory() as db:
        FraudService(db, None).record(payment_id, assessment)
        db.commit()
    with session_factory() as db:
        row = db.scalars(select(FraudAssessment).where(FraudAssessment.risk_score.is_(None))).one()
    assert row.risk_score is None
    assert row.decision == FraudDecision.REVIEW
    assert any(reason["code"] == "MODEL_UNAVAILABLE" for reason in row.reasons)


def _active_versions(session_factory):
    with session_factory() as db:
        return {m.version: m.is_active for m in db.scalars(select(ModelVersion))}


def test_register_model_keeps_exactly_one_active(session_factory):
    for version in ("v1", "v2", "v1"):
        with session_factory() as db:
            FraudRepository(db).register_model(version, {"pr_auc": 0.9}, f"path/{version}")
            db.commit()
    assert _active_versions(session_factory) == {"v1": True, "v2": False}
