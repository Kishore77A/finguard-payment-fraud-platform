from app.fraud.features import FEATURE_NAMES, Event, compute_features, features_to_row

NOW = 1_000_000.0
MIDNIGHT_IST = 1_735_669_800  # 2025-01-01 00:00 India time


def ev(offset_seconds, amount=10_000, device="d1", country="IN", dest="p1", failed=False):
    return Event(NOW + offset_seconds, amount, device, country, dest, failed)


def test_cold_start_is_neutral():
    features = compute_features([], ev(0, amount=50_000))
    assert features["history_count"] == 0
    assert features["amount_to_avg_ratio"] == 1.0
    assert features["device_is_new"] == 0
    assert features["country_mismatch"] == 0
    assert features["new_destination"] == 0


def test_window_counts_and_failed_attempts():
    history = [ev(-20 * 3600), ev(-2 * 3600), ev(-1800, failed=True)]
    features = compute_features(history, ev(0))
    assert features["txn_count_1h"] == 1
    assert features["txn_count_24h"] == 3
    assert features["failed_attempts_1h"] == 1
    assert features["history_count"] == 3


def test_new_device_country_and_destination_are_flagged():
    history = [ev(-3600 * h) for h in (5, 4, 3)]
    features = compute_features(history, ev(0, device="new-device", country="US", dest="p9"))
    assert features["device_is_new"] == 1
    assert features["country_mismatch"] == 1
    assert features["new_destination"] == 1


def test_known_values_are_not_flagged():
    history = [ev(-3600 * h) for h in (5, 4, 3)]
    features = compute_features(history, ev(0))
    assert features["device_is_new"] == 0
    assert features["country_mismatch"] == 0
    assert features["new_destination"] == 0


def test_amount_ratio_uses_the_median():
    history = [ev(-300, amount=100), ev(-200, amount=100), ev(-100, amount=100_000)]
    assert compute_features(history, ev(0, amount=300))["amount_to_avg_ratio"] == 3.0


def test_night_flag_follows_india_time():
    night = Event(MIDNIGHT_IST + 2 * 3600, 100, "d", "IN", "p", False)
    noon = Event(MIDNIGHT_IST + 12 * 3600, 100, "d", "IN", "p", False)
    assert compute_features([], night)["is_night"] == 1
    assert compute_features([], noon)["is_night"] == 0


def test_features_to_row_follows_feature_names():
    features = compute_features([ev(-60)], ev(0))
    row = features_to_row(features)
    assert len(row) == len(FEATURE_NAMES)
    assert row[0] == features["log_amount"]
    assert row[-1] == features["history_count"]
