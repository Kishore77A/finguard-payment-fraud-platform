"""Dataset loading, chronological splitting and feature building for the fraud benchmark."""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "ml" / "data"
BASE_FEATURES = [f"V{i}" for i in range(1, 29)] + ["Amount"]
FEATURES = BASE_FEATURES + ["log_amount"]
TARGET = "Class"


@dataclass(frozen=True)
class Dataset:
    source: str
    time_basis: str
    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame


def load_raw() -> tuple[pd.DataFrame, str, str]:
    kaggle = DATA_DIR / "creditcard.csv"
    openml = DATA_DIR / "creditcard_openml.csv"
    if kaggle.exists():
        frame = pd.read_csv(kaggle).sort_values("Time", kind="stable").reset_index(drop=True)
        return frame, "Kaggle creditcard.csv (ULB Machine Learning Group)", "sorted by the Time column"
    if openml.exists():
        return (
            pd.read_csv(openml),
            "OpenML dataset 1597 (copy of the ULB credit card fraud data)",
            "row order; this copy has no Time column, and the original file is time-ordered, "
            "but this copy's order was not independently verified",
        )
    raise SystemExit(f"No dataset found in {DATA_DIR}")


def add_features(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    out["log_amount"] = np.log1p(out["Amount"])
    return out


def chronological_split(
    frame: pd.DataFrame, train_frac: float = 0.6, val_frac: float = 0.2
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Split by position, earliest rows first. Never shuffles."""
    n = len(frame)
    train_end = int(n * train_frac)
    val_end = int(n * (train_frac + val_frac))
    return frame.iloc[:train_end], frame.iloc[train_end:val_end], frame.iloc[val_end:]


def exact_overlap(train: pd.DataFrame, test: pd.DataFrame) -> tuple[int, int]:
    """Test rows whose features appear identically in train: (all rows, fraud rows)."""
    train_hashes = pd.util.hash_pandas_object(train[BASE_FEATURES], index=False).to_numpy()
    test_hashes = pd.util.hash_pandas_object(test[BASE_FEATURES], index=False).to_numpy()
    seen = np.isin(test_hashes, train_hashes)
    return int(seen.sum()), int((seen & (test[TARGET].to_numpy() == 1)).sum())


def load_dataset() -> Dataset:
    frame, source, time_basis = load_raw()
    train, validation, test = chronological_split(add_features(frame))
    return Dataset(source, time_basis, train, validation, test)
