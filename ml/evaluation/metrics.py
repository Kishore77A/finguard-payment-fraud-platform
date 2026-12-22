"""Fraud-appropriate metrics. Accuracy is deliberately absent."""
import numpy as np
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    precision_recall_curve,
    roc_auc_score,
)


def ranking_metrics(y_true, scores) -> dict[str, float]:
    return {
        "pr_auc": float(average_precision_score(y_true, scores)),
        "roc_auc": float(roc_auc_score(y_true, scores)),
    }


def threshold_max_f1(y_true, scores) -> float:
    precision, recall, thresholds = precision_recall_curve(y_true, scores)
    p, r = precision[:-1], recall[:-1]
    f1 = 2 * p * r / np.clip(p + r, 1e-12, None)
    return float(thresholds[int(np.argmax(f1))])


def threshold_for_recall(y_true, scores, target: float = 0.8) -> float:
    """The highest threshold that still reaches the target recall."""
    _, recall, thresholds = precision_recall_curve(y_true, scores)
    ok = np.where(recall[:-1] >= target)[0]
    if len(ok) == 0:
        return float(thresholds[0])
    return float(thresholds[ok[-1]])


def operating_point(y_true, scores, threshold: float) -> dict[str, float | int]:
    predicted = np.asarray(scores) >= threshold
    tn, fp, fn, tp = confusion_matrix(np.asarray(y_true), predicted, labels=[0, 1]).ravel()
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    return {
        "threshold": float(threshold),
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "fpr": float(fpr),
        "tn": int(tn),
        "fp": int(fp),
        "fn": int(fn),
        "tp": int(tp),
    }


def bootstrap_pr_auc(y_true, scores, n_boot: int = 200, seed: int = 42) -> tuple[float, float]:
    """Rough 95% interval for PR-AUC by resampling rows. Ignores time dependence, so treat as indicative."""
    rng = np.random.default_rng(seed)
    y = np.asarray(y_true)
    s = np.asarray(scores)
    n = len(y)
    values = []
    for _ in range(n_boot):
        idx = rng.integers(0, n, n)
        if y[idx].sum() == 0:
            continue
        values.append(average_precision_score(y[idx], s[idx]))
    low, high = np.percentile(values, [2.5, 97.5])
    return float(low), float(high)
