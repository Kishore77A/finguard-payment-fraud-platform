import numpy as np

from ml.synthetic.generator import SCENARIOS, generate_dataset
from app.fraud.features import FEATURE_NAMES  # noqa: E402  (ml import above makes backend/ importable)

SMALL = {"n_users": 40, "days": 20, "incident_rate": 0.5, "seed": 7}


def test_generator_is_deterministic():
    assert generate_dataset(**SMALL).equals(generate_dataset(**SMALL))


def test_generated_data_is_valid():
    frame = generate_dataset(**SMALL)
    assert frame["timestamp"].is_monotonic_increasing
    assert not frame[FEATURE_NAMES].isna().any().any()
    assert np.isfinite(frame[FEATURE_NAMES].to_numpy(dtype=float)).all()
    assert frame["amount_minor"].between(100, 100_000_000).all()
    assert set(frame["label"].unique()) <= {0, 1}
    assert frame["label"].sum() > 0


def test_labels_and_scenarios_agree():
    frame = generate_dataset(**SMALL)
    legit, fraud = frame[frame["label"] == 0], frame[frame["label"] == 1]
    assert (legit["scenario"] == "legit").all()
    assert (legit["incident_id"] == -1).all()
    assert set(fraud["scenario"]) <= set(SCENARIOS)
    assert (fraud["incident_id"] >= 0).all()
