from app.fraud.features import FEATURE_NAMES
from app.fraud.model import Factor


def neutral_features(**overrides):
    base = {
        "log_amount": 6.0,
        "amount_to_avg_ratio": 1.0,
        "txn_count_1h": 0.0,
        "txn_count_24h": 1.0,
        "log_seconds_since_last": 11.0,
        "failed_attempts_1h": 0.0,
        "device_is_new": 0.0,
        "country_mismatch": 0.0,
        "new_destination": 0.0,
        "is_night": 0.0,
        "history_count": 20.0,
    }
    assert set(base) == set(FEATURE_NAMES)
    base.update(overrides)
    return base


class StubModel:
    version = "stub-1"
    review_threshold = 0.5
    decline_threshold = 0.8

    def __init__(self, score=0.1, fail=False, explain_fails=False):
        self._score = score
        self.fail = fail
        self.explain_fails = explain_fails

    def score(self, features):
        if self.fail:
            raise RuntimeError("model exploded")
        return self._score

    def explain(self, features, top_n=3):
        if self.explain_fails:
            raise RuntimeError("explanation exploded")
        return [Factor("device_is_new", 1.0, 0.0, 0.30, "payment from a device not seen before (+0.30 risk)")]
