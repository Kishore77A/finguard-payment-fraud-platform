import pytest

from app.fraud.engine import assess, combine
from app.fraud.rules import FraudPolicy, evaluate_rules
from app.models.enums import FraudDecision, RiskLevel
from tests.fraud_helpers import StubModel, neutral_features

APPROVE, REVIEW, DECLINE = FraudDecision.APPROVE, FraudDecision.REVIEW, FraudDecision.DECLINE


def reason_codes(result):
    return [reason["code"] for reason in result.reasons]


def test_low_score_and_no_rules_is_approved():
    result = assess(neutral_features(), 20_000, StubModel(0.1))
    assert result.decision == APPROVE
    assert result.risk_level == RiskLevel.LOW
    assert result.reasons == []
    assert result.model_version == "stub-1"
    assert result.model_status == "OK"
    assert result.risk_score == 0.1


def test_elevated_score_goes_to_review_with_explanations():
    result = assess(neutral_features(), 20_000, StubModel(0.6))
    assert result.decision == REVIEW
    assert result.risk_level == RiskLevel.MEDIUM
    assert "MODEL_ELEVATED_RISK" in reason_codes(result)
    factor = next(reason for reason in result.reasons if reason["source"] == "model_factor")
    assert factor["code"] == "DEVICE_IS_NEW"
    assert factor["impact"] == 0.3


def test_high_score_is_declined_unless_policy_forbids_it():
    assert assess(neutral_features(), 20_000, StubModel(0.9)).decision == DECLINE
    result = assess(neutral_features(), 20_000, StubModel(0.9), FraudPolicy(model_can_decline=False))
    assert result.decision == REVIEW


def test_a_hard_rule_beats_a_low_score():
    result = assess(neutral_features(txn_count_1h=10.0), 20_000, StubModel(0.01))
    assert result.decision == DECLINE
    assert result.risk_level == RiskLevel.HIGH
    assert "VELOCITY_EXTREME" in reason_codes(result)


def test_review_rule_with_low_score_is_review():
    result = assess(neutral_features(), 5_000_000, StubModel(0.01))
    assert result.decision == REVIEW
    assert "HIGH_AMOUNT" in reason_codes(result)


def test_rules_can_escalate_a_review_score_to_decline():
    result = assess(neutral_features(failed_attempts_1h=6.0), 20_000, StubModel(0.6))
    assert result.decision == DECLINE


def test_missing_model_fails_safe_to_review():
    result = assess(neutral_features(), 20_000, None)
    assert result.decision == REVIEW
    assert result.risk_score is None
    assert result.model_version is None
    assert result.model_status == "UNAVAILABLE"
    assert "MODEL_UNAVAILABLE" in reason_codes(result)


def test_model_exception_fails_safe_to_review():
    result = assess(neutral_features(), 20_000, StubModel(fail=True))
    assert result.decision == REVIEW
    assert result.model_status == "ERROR"
    assert result.risk_score is None


def test_missing_model_never_downgrades_a_rule_decline():
    result = assess(neutral_features(txn_count_1h=10.0), 20_000, None)
    assert result.decision == DECLINE


def test_failing_explanation_does_not_break_the_assessment():
    result = assess(neutral_features(), 20_000, StubModel(0.6, explain_fails=True))
    assert result.decision == REVIEW
    assert not [reason for reason in result.reasons if reason["source"] == "model_factor"]


def test_context_flags_reach_the_rules():
    result = assess(neutral_features(), 1_000_000, StubModel(0.1), device_known=False)
    assert result.decision == REVIEW
    assert "MISSING_CONTEXT" in reason_codes(result)


@pytest.mark.parametrize(
    "score,expected",
    [(None, APPROVE), (0.49, APPROVE), (0.5, REVIEW), (0.79, REVIEW), (0.8, DECLINE)],
)
def test_combine_thresholds(score, expected):
    assert combine([], score, 0.5, 0.8) == expected


def test_combine_never_lowers_a_rule_decision():
    hits = evaluate_rules(neutral_features(txn_count_1h=10.0), 20_000)
    assert combine(hits, 0.0, 0.5, 0.8) == DECLINE
