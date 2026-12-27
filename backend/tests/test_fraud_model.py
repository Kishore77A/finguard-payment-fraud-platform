import pytest

from app.fraud.features import FEATURE_NAMES
from app.fraud.model import FraudModel, default_model_dir

pytestmark = pytest.mark.skipif(
    not (default_model_dir() / "fraud_model.joblib").exists(),
    reason="deployed model artifact not found",
)

NORMAL = {
    "log_amount": 6.8,
    "amount_to_avg_ratio": 1.0,
    "txn_count_1h": 0.0,
    "txn_count_24h": 1.0,
    "log_seconds_since_last": 11.3,
    "failed_attempts_1h": 0.0,
    "device_is_new": 0.0,
    "country_mismatch": 0.0,
    "new_destination": 0.0,
    "is_night": 0.0,
    "history_count": 50.0,
}
RISKY = {
    "log_amount": 10.8,
    "amount_to_avg_ratio": 6.0,
    "txn_count_1h": 4.0,
    "txn_count_24h": 4.0,
    "log_seconds_since_last": 5.0,
    "failed_attempts_1h": 1.0,
    "device_is_new": 1.0,
    "country_mismatch": 1.0,
    "new_destination": 1.0,
    "is_night": 1.0,
    "history_count": 50.0,
}


@pytest.fixture(scope="module")
def model():
    return FraudModel.load()


def test_metadata_matches_the_feature_contract(model):
    assert model.feature_names == FEATURE_NAMES
    assert model.version.startswith("synthetic-")
    assert 0 < model.review_threshold <= model.decline_threshold < 1.5


def test_scores_are_probabilities_and_risky_beats_normal(model):
    normal, risky = model.score(NORMAL), model.score(RISKY)
    assert 0.0 <= normal <= 1.0 and 0.0 <= risky <= 1.0
    assert risky > normal
    assert normal < model.review_threshold


def test_explanations_are_sorted_and_positive(model):
    factors = model.explain(RISKY)
    assert 1 <= len(factors) <= 3
    assert all(factor.impact > 0 and factor.message for factor in factors)
    assert [f.impact for f in factors] == sorted((f.impact for f in factors), reverse=True)


def test_nothing_to_explain_at_the_typical_values(model):
    assert model.explain(dict(model.baselines)) == []


def test_missing_feature_is_an_error(model):
    with pytest.raises(KeyError):
        model.score({})


def test_feature_list_mismatch_is_rejected(model):
    with pytest.raises(ValueError):
        FraudModel(model.estimator, {**model.metadata, "feature_names": ["x"]})


def test_artifact_path_is_repository_relative(model):
    assert model.artifact_path == "ml/artifacts/deployed/fraud_model.joblib"
