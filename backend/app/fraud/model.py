"""Loads the deployed fraud model once and scores / explains payments with it."""
import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from app.fraud.features import FEATURE_NAMES

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]

DESCRIPTIONS = {
    "log_amount": "large payment amount",
    "amount_to_avg_ratio": "amount is far from this customer's recent typical amount",
    "txn_count_1h": "many payments in the previous hour",
    "txn_count_24h": "many payments in the previous 24 hours",
    "log_seconds_since_last": "unusual time since the previous payment",
    "failed_attempts_1h": "recent failed payment attempts",
    "device_is_new": "payment from a device not seen before",
    "country_mismatch": "payment from a country that differs from the usual one",
    "new_destination": "first payment to this destination",
    "is_night": "payment made at night (India time)",
    "history_count": "length of this customer's payment history",
}


@dataclass(frozen=True)
class Factor:
    feature: str
    value: float
    baseline: float
    impact: float
    message: str


def default_model_dir() -> Path:
    from app.core.config import get_settings

    return get_settings().fraud_model_dir or (REPO_ROOT / "ml" / "artifacts" / "deployed")


class FraudModel:
    def __init__(self, estimator: Any, metadata: dict[str, Any], directory: Path | None = None) -> None:
        if list(metadata["feature_names"]) != FEATURE_NAMES:
            raise ValueError("model feature list does not match app.fraud.features.FEATURE_NAMES")
        self.estimator = estimator
        self.metadata = metadata
        self.directory = directory
        self.version: str = metadata["model_version"]
        self.feature_names: list[str] = list(metadata["feature_names"])
        self.baselines: dict[str, float] = dict(metadata["feature_baselines"])
        self.review_threshold = float(metadata["thresholds"]["review"])
        self.decline_threshold = float(metadata["thresholds"]["decline"])

    @classmethod
    def load(cls, directory: Path | None = None) -> "FraudModel":
        """Only load model files you produced yourself: joblib files can run code when opened."""
        directory = directory or default_model_dir()
        metadata = json.loads((directory / "model_metadata.json").read_text(encoding="utf-8"))
        estimator = joblib.load(directory / "fraud_model.joblib")
        return cls(estimator, metadata, directory)

    @property
    def artifact_path(self) -> str:
        path = (self.directory or default_model_dir()) / "fraud_model.joblib"
        try:
            return path.resolve().relative_to(REPO_ROOT).as_posix()
        except ValueError:
            return path.as_posix()

    def _frame(self, rows: list[list[float]]) -> pd.DataFrame:
        return pd.DataFrame(rows, columns=self.feature_names)

    def score(self, features: dict[str, float]) -> float:
        row = [float(features[name]) for name in self.feature_names]
        return float(self.estimator.predict_proba(self._frame([row]))[0, 1])

    def explain(self, features: dict[str, float], top_n: int = 3, min_impact: float = 0.02) -> list[Factor]:
        """Single-feature ablation: how much does the score drop if one feature takes its typical value?

        Model-agnostic and cheap, but it is not SHAP. Impacts need not add up to the score.
        """
        base_row = [float(features[name]) for name in self.feature_names]
        rows = [base_row]
        for index, name in enumerate(self.feature_names):
            variant = list(base_row)
            variant[index] = float(self.baselines[name])
            rows.append(variant)
        probabilities = self.estimator.predict_proba(self._frame(rows))[:, 1]
        full = float(probabilities[0])

        factors = []
        for index, name in enumerate(self.feature_names):
            impact = full - float(probabilities[index + 1])
            if impact >= min_impact:
                value, baseline = base_row[index], float(self.baselines[name])
                message = (
                    f"{DESCRIPTIONS[name]} (value {value:.2f}, typical {baseline:.2f}, +{impact:.2f} risk)"
                )
                factors.append(Factor(name, value, baseline, impact, message))
        factors.sort(key=lambda factor: factor.impact, reverse=True)
        return factors[:top_n]


@lru_cache
def _load_cached() -> FraudModel | None:
    try:
        return FraudModel.load()
    except Exception:
        logger.exception("could not load the fraud model; payments will fall back to manual review")
        return None


def get_fraud_model() -> FraudModel | None:
    """FastAPI dependency. The model is loaded once per process. None means unavailable."""
    return _load_cached()
