"""Point-in-time behavioural features for fraud scoring.

Pure Python with no framework imports, so the SAME code builds the training data (ml/synthetic)
and scores live payments (backend). One implementation avoids training/serving skew.

`history` must hold only transactions that happened strictly BEFORE the one being scored,
sorted oldest first.
"""
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

HOUR = 3_600.0
DAY = 86_400.0
IST_OFFSET_SECONDS = 19_800
MAX_LOOKBACK_EVENTS = 200
MEDIAN_WINDOW = 50
MAX_GAP_SECONDS = 30 * DAY
MAX_RATIO = 50.0
MAX_HISTORY_COUNT = 100

FEATURE_NAMES = [
    "log_amount",
    "amount_to_avg_ratio",
    "txn_count_1h",
    "txn_count_24h",
    "log_seconds_since_last",
    "failed_attempts_1h",
    "device_is_new",
    "country_mismatch",
    "new_destination",
    "is_night",
    "history_count",
]


@dataclass(frozen=True)
class Event:
    timestamp: float  # seconds since the Unix epoch (UTC)
    amount_minor: int
    device_id: str | None
    country: str | None
    destination_id: str
    failed: bool


def compute_features(history: Sequence[Event], current: Event) -> dict[str, float]:
    recent = history[-MAX_LOOKBACK_EVENTS:]
    now = current.timestamp

    count_1h = count_24h = failed_1h = 0
    for event in reversed(recent):
        age = now - event.timestamp
        if age > DAY:
            break
        count_24h += 1
        if age <= HOUR:
            count_1h += 1
            if event.failed:
                failed_1h += 1

    if recent:
        amounts = sorted(e.amount_minor for e in recent[-MEDIAN_WINDOW:])
        median = max(amounts[len(amounts) // 2], 1)
        ratio = min(current.amount_minor / median, MAX_RATIO)
        gap = min(max(now - recent[-1].timestamp, 0.0), MAX_GAP_SECONDS)
        known_devices = {e.device_id for e in recent if e.device_id}
        known_destinations = {e.destination_id for e in recent}
        countries = Counter(e.country for e in recent if e.country)
        home_country = countries.most_common(1)[0][0] if countries else None
        device_is_new = 1.0 if current.device_id and current.device_id not in known_devices else 0.0
        country_mismatch = (
            1.0 if current.country and home_country and current.country != home_country else 0.0
        )
        new_destination = 1.0 if current.destination_id not in known_destinations else 0.0
    else:  # cold start: nothing is known, so nothing is flagged
        ratio, gap = 1.0, MAX_GAP_SECONDS
        device_is_new = country_mismatch = new_destination = 0.0

    local_hour = int((now + IST_OFFSET_SECONDS) // HOUR) % 24
    return {
        "log_amount": math.log1p(current.amount_minor / 100.0),
        "amount_to_avg_ratio": float(ratio),
        "txn_count_1h": float(count_1h),
        "txn_count_24h": float(count_24h),
        "log_seconds_since_last": math.log1p(gap),
        "failed_attempts_1h": float(failed_1h),
        "device_is_new": device_is_new,
        "country_mismatch": country_mismatch,
        "new_destination": new_destination,
        "is_night": 1.0 if local_hour < 6 else 0.0,
        "history_count": float(min(len(history), MAX_HISTORY_COUNT)),
    }


def features_to_row(features: dict[str, float]) -> list[float]:
    """Order a feature dict the way the model was trained."""
    return [features[name] for name in FEATURE_NAMES]
