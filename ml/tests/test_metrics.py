import numpy as np
import pandas as pd

from ml.evaluation.metrics import (
    bootstrap_pr_auc,
    operating_point,
    threshold_for_recall,
    threshold_max_f1,
)
from ml.preprocessing.data import chronological_split


def test_operating_point_counts():
    y = [0, 0, 0, 1, 1]
    scores = [0.1, 0.6, 0.2, 0.7, 0.4]
    point = operating_point(y, scores, 0.5)
    assert (point["tn"], point["fp"], point["fn"], point["tp"]) == (2, 1, 1, 1)
    assert point["precision"] == 0.5
    assert point["recall"] == 0.5
    assert point["f1"] == 0.5
    assert abs(point["fpr"] - 1 / 3) < 1e-9


def _imbalanced_scores():
    rng = np.random.default_rng(0)
    y = np.array([1] * 50 + [0] * 5000)
    scores = np.concatenate([rng.normal(0.3, 0.1, 50), rng.normal(0.1, 0.1, 5000)])
    return y, scores


def test_threshold_for_recall_reaches_target():
    y, scores = _imbalanced_scores()
    threshold = threshold_for_recall(y, scores, 0.8)
    assert operating_point(y, scores, threshold)["recall"] >= 0.8


def test_max_f1_threshold_beats_a_default_of_half():
    y, scores = _imbalanced_scores()
    tuned = operating_point(y, scores, threshold_max_f1(y, scores))["f1"]
    default = operating_point(y, scores, 0.5)["f1"]
    assert tuned > default


def test_chronological_split_keeps_order_and_does_not_overlap():
    frame = pd.DataFrame({"order": range(100)})
    train, validation, test = chronological_split(frame)
    assert (len(train), len(validation), len(test)) == (60, 20, 20)
    assert train["order"].max() < validation["order"].min()
    assert validation["order"].max() < test["order"].min()
    assert list(train["order"]) == sorted(train["order"])


def test_bootstrap_interval_is_ordered_and_in_range():
    y, scores = _imbalanced_scores()
    low, high = bootstrap_pr_auc(y, scores, n_boot=50)
    assert 0.0 <= low <= high <= 1.0
