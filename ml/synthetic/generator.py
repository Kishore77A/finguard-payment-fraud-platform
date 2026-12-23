"""Synthetic behavioural transaction generator for the model that runs inside FinGuard.

Everything here is simulated. Models trained on it must always be described as trained on
synthetic data. Run from the project root: python -m ml.synthetic.generator
"""
from pathlib import Path

import numpy as np
import pandas as pd

from app.fraud.features import FEATURE_NAMES, Event, compute_features

ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "ml" / "data" / "synthetic_transactions.csv"

START_EPOCH = 1_735_669_800  # midnight India time at the start of day 0
COUNTRIES = ["IN", "US", "GB", "AE", "SG", "DE", "NG", "RU", "BR"]
FOREIGN = COUNTRIES[1:]
SCENARIOS = ["ato_burst", "card_testing", "high_value", "subtle"]
HOUR_WEIGHTS = np.array(
    [1, 1, 1, 1, 1, 1, 2, 4, 6, 8, 9, 9, 9, 8, 8, 8, 9, 10, 11, 11, 10, 8, 5, 2], dtype=float
)
HOUR_WEIGHTS = HOUR_WEIGHTS / HOUR_WEIGHTS.sum()
DEFAULTS = {"n_users": 3000, "days": 60, "incident_rate": 0.12, "seed": 42}


def _minor(rupees: float) -> int:
    return int(min(max(round(rupees * 100), 100), 100_000_000))


def _record(t, user, amount_rupees, device, country, payee, failed, label=0, scenario="legit", incident_id=-1):
    return {
        "timestamp": float(t),
        "user_id": user["id"],
        "amount_minor": _minor(amount_rupees),
        "device_id": device,
        "country": country,
        "destination_id": payee,
        "failed": bool(failed),
        "label": label,
        "scenario": scenario,
        "incident_id": incident_id,
    }


def _make_users(rng, n_users):
    users = []
    for uid in range(n_users):
        users.append(
            {
                "id": uid,
                "home": "IN" if rng.random() < 0.9 else str(rng.choice(FOREIGN)),
                "devices": [f"u{uid}-d{i}" for i in range(int(rng.integers(1, 3)))],
                "mean_log": float(rng.normal(np.log(900.0), 0.7)),
                "rate": float(rng.gamma(2.0, 0.6)),
                "payees": [f"p{uid}-{i}" for i in range(int(rng.integers(3, 9)))],
            }
        )
    return users


def _legit_event(rng, user, t):
    roll = rng.random()
    if roll < 0.92:
        device = user["devices"][0]
    elif roll < 0.99:
        device = user["devices"][int(rng.integers(0, len(user["devices"])))]
    else:  # a legitimate new phone
        device = f"u{user['id']}-new{int(rng.integers(0, 10**6))}"
    country = user["home"] if rng.random() > 0.025 else str(rng.choice(FOREIGN))  # a legitimate trip
    if rng.random() < 0.70:
        payee = user["payees"][int(rng.integers(0, len(user["payees"])))]
    else:
        payee = f"np{int(rng.integers(0, 10**7))}"
    amount = float(np.exp(rng.normal(user["mean_log"], 0.8)))
    if rng.random() < 0.015:  # a legitimate big purchase
        amount *= float(rng.uniform(4, 12))
    return _record(t, user, amount, device, country, payee, rng.random() < 0.02)


def _legit_events(rng, user, days):
    count = int(rng.poisson(user["rate"] * days))
    if count == 0:
        return []
    day = rng.integers(0, days, count)
    hour = rng.choice(24, count, p=HOUR_WEIGHTS)
    second = rng.random(count) * 3600.0
    times = np.sort(START_EPOCH + day * 86_400 + hour * 3_600 + second)
    out = []
    for t in times:
        first = _legit_event(rng, user, float(t))
        out.append(first)
        if rng.random() < 0.02:  # a short shopping spree on the same device and country
            for k in range(int(rng.integers(1, 4))):
                extra = _legit_event(rng, user, float(t) + float(rng.uniform(60, 900)) * (k + 1))
                extra["device_id"], extra["country"] = first["device_id"], first["country"]
                out.append(extra)
    return out


def _fraud_events(rng, user, days, incident_id):
    kind = str(rng.choice(SCENARIOS, p=[0.45, 0.25, 0.20, 0.10]))
    day = int(rng.integers(5, days))
    if kind != "subtle" and rng.random() < 0.5:
        hour = int(rng.integers(0, 6))
    else:
        hour = int(rng.choice(24, p=HOUR_WEIGHTS))
    t = START_EPOCH + day * 86_400 + hour * 3_600 + float(rng.random()) * 3_600.0
    typical = float(np.exp(user["mean_log"]))
    attacker_device = f"atk-{int(rng.integers(0, 10**8))}"
    foreign = rng.random() < 0.7
    country = str(rng.choice(FOREIGN)) if foreign and kind != "subtle" else user["home"]
    mule = f"mule{int(rng.integers(0, 10**7))}"
    events = []

    def add(offset, amount, device, payee, failed):
        events.append(
            _record(t + offset, user, amount, device, country, payee, failed, 1, kind, incident_id)
        )

    if kind == "ato_burst":  # account takeover: several large payments to mule accounts
        offset = 0.0
        for _ in range(int(rng.integers(3, 8))):
            payee = mule if rng.random() < 0.6 else f"mule{int(rng.integers(0, 10**7))}"
            add(offset, typical * float(rng.uniform(1.5, 6.0)), attacker_device, payee, rng.random() < 0.2)
            offset += float(rng.exponential(240.0))
    elif kind == "card_testing":  # many tiny payments, many failures
        offset = 0.0
        for _ in range(int(rng.integers(5, 13))):
            payee = f"merch{int(rng.integers(0, 10**7))}"
            add(offset, float(rng.uniform(1, 30)), attacker_device, payee, rng.random() < 0.5)
            offset += float(rng.exponential(50.0))
    elif kind == "high_value":  # one large payment to a new payee
        device = attacker_device if rng.random() < 0.9 else user["devices"][0]
        add(0.0, typical * float(rng.uniform(5, 15)), device, mule, rng.random() < 0.1)
    else:  # subtle: close to normal behaviour on purpose
        offset = 0.0
        for _ in range(int(rng.integers(1, 3))):
            device = user["devices"][0] if rng.random() < 0.6 else attacker_device
            add(offset, typical * float(rng.uniform(0.8, 2.5)), device, mule, False)
            offset += 1_200.0
    return events


def generate_raw(n_users, days, incident_rate, seed):
    rng = np.random.default_rng(seed)
    users = _make_users(rng, n_users)
    records = []
    incident_id = 0
    for user in users:
        records.extend(_legit_events(rng, user, days))
        for _ in range(int(rng.poisson(incident_rate))):
            records.extend(_fraud_events(rng, user, days, incident_id))
            incident_id += 1
    return pd.DataFrame.from_records(records)


def add_features(raw):
    """Attach point-in-time features using the SAME function the backend uses at serving time."""
    raw = raw.sort_values(["user_id", "timestamp"], kind="stable").reset_index(drop=True)
    rows = []
    for _, group in raw.groupby("user_id", sort=False):
        history: list[Event] = []
        for record in group.itertuples(index=False):
            event = Event(
                float(record.timestamp),
                int(record.amount_minor),
                record.device_id,
                record.country,
                record.destination_id,
                bool(record.failed),
            )
            rows.append(compute_features(history, event))
            history.append(event)
    features = pd.DataFrame(rows, columns=FEATURE_NAMES)
    combined = pd.concat([raw, features], axis=1)
    return combined.sort_values("timestamp", kind="stable").reset_index(drop=True)


def generate_dataset(n_users=3000, days=60, incident_rate=0.12, seed=42):
    return add_features(generate_raw(n_users, days, incident_rate, seed))


def load_or_generate():
    if DATA_PATH.exists():
        return pd.read_csv(DATA_PATH)
    frame = generate_dataset(**DEFAULTS)
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(DATA_PATH, index=False)
    return frame


def main() -> None:
    frame = generate_dataset(**DEFAULTS)
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(DATA_PATH, index=False)
    frauds = frame[frame["label"] == 1]
    print(f"rows={len(frame):,}  fraud_events={len(frauds):,}  fraud_rate={len(frauds) / len(frame):.3%}")
    print(f"fraud incidents={frauds['incident_id'].nunique()}")
    print("incidents by scenario:")
    print(frauds.groupby("scenario")["incident_id"].nunique().to_string())
    print(f"Saved {DATA_PATH}")


if __name__ == "__main__":
    main()
