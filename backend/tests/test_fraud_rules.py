import pytest

from app.fraud.rules import FraudPolicy, evaluate_rules
from app.models.enums import FraudDecision
from tests.fraud_helpers import neutral_features


def codes(hits):
    return {hit.code for hit in hits}


def test_ordinary_payment_has_no_hits():
    assert evaluate_rules(neutral_features(), 20_000) == []


@pytest.mark.parametrize("amount,expected", [(4_999_999, set()), (5_000_000, {"HIGH_AMOUNT"})])
def test_high_amount(amount, expected):
    assert codes(evaluate_rules(neutral_features(), amount)) == expected


@pytest.mark.parametrize(
    "count,expected,action",
    [
        (4, set(), None),
        (5, {"VELOCITY"}, FraudDecision.REVIEW),
        (9, {"VELOCITY"}, FraudDecision.REVIEW),
        (10, {"VELOCITY_EXTREME"}, FraudDecision.DECLINE),
    ],
)
def test_velocity(count, expected, action):
    hits = evaluate_rules(neutral_features(txn_count_1h=float(count)), 20_000)
    assert codes(hits) == expected
    assert all(hit.action == action for hit in hits)


@pytest.mark.parametrize(
    "failures,expected,action",
    [
        (2, set(), None),
        (3, {"REPEATED_FAILURES"}, FraudDecision.REVIEW),
        (6, {"REPEATED_FAILURES_EXTREME"}, FraudDecision.DECLINE),
    ],
)
def test_repeated_failures(failures, expected, action):
    hits = evaluate_rules(neutral_features(failed_attempts_1h=float(failures)), 20_000)
    assert codes(hits) == expected
    assert all(hit.action == action for hit in hits)


@pytest.mark.parametrize(
    "feature,amount,expected",
    [
        ("device_is_new", 1_000_000, {"NEW_DEVICE_HIGH_AMOUNT"}),
        ("device_is_new", 999_999, set()),
        ("country_mismatch", 1_000_000, {"COUNTRY_MISMATCH_HIGH_AMOUNT"}),
        ("country_mismatch", 999_999, set()),
    ],
)
def test_new_device_and_country_rules_need_a_high_amount(feature, amount, expected):
    assert codes(evaluate_rules(neutral_features(**{feature: 1.0}), amount)) == expected


def test_flags_are_ignored_when_not_set():
    assert evaluate_rules(neutral_features(device_is_new=0.0, country_mismatch=0.0), 2_000_000) == []


@pytest.mark.parametrize(
    "history,amount,expected",
    [
        (2, 2_500_000, {"COLD_START_HIGH_AMOUNT"}),
        (3, 2_500_000, set()),
        (2, 2_499_999, set()),
    ],
)
def test_cold_start_rule(history, amount, expected):
    assert codes(evaluate_rules(neutral_features(history_count=float(history)), amount)) == expected


def test_missing_context_on_a_high_value_payment():
    features = neutral_features()
    assert codes(evaluate_rules(features, 1_000_000, device_known=False)) == {"MISSING_CONTEXT"}
    assert codes(evaluate_rules(features, 1_000_000, country_known=False)) == {"MISSING_CONTEXT"}
    assert evaluate_rules(features, 999_999, device_known=False) == []
    assert evaluate_rules(features, 1_000_000) == []


def test_custom_policy_changes_the_limit():
    policy = FraudPolicy(review_amount_minor=1_000)
    assert codes(evaluate_rules(neutral_features(), 1_000, policy)) == {"HIGH_AMOUNT"}
