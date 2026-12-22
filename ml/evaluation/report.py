"""Render the benchmark results as a markdown report. Every number comes from the results dict."""
from datetime import date
from pathlib import Path
from typing import Any

LABELS = {
    "logistic_regression": "Logistic Regression",
    "random_forest": "Random Forest",
    "xgboost": "XGBoost",
}


def _pct(value: float, digits: int = 1) -> str:
    return f"{100 * value:.{digits}f}%"


def write_report(path: Path, info: dict[str, Any], results: dict[str, Any], selected: str) -> None:
    lines: list[str] = []
    add = lines.append

    add("# FinGuard fraud model benchmark (public dataset)")
    add("")
    add(f"Generated {date.today().isoformat()} by `python -m ml.training.benchmark`. Every number below is produced by that script.")
    add("")
    add("## Data")
    add("")
    add(f"- Source: {info['source']}")
    add(f"- Time ordering: {info['time_basis']}")
    add(f"- Features ({len(info['features'])}): V1-V28 (anonymised PCA components), Amount, log_amount. Time is not used as a feature.")
    add("")
    add("| Split | Rows | Frauds | Fraud rate |")
    add("|---|---|---|---|")
    for name, split in info["splits"].items():
        add(f"| {name} | {split['rows']:,} | {split['frauds']} | {_pct(split['rate'], 3)} |")
    add("")
    add(
        f"Leakage check: {info['test_rows_identical_to_train_rows']:,} test rows have feature values identical to a "
        f"training row ({info['test_fraud_rows_identical_to_train_rows']} of them fraud). They were kept, not removed."
    )
    add("")
    add("## Method")
    add("")
    add("- Chronological split: earliest 60% train, next 20% validation, last 20% test. No shuffling.")
    add("- Model and threshold selection used the validation split only. The test split was used once, for reporting.")
    add("- Class imbalance: class weights (logistic regression, random forest) and scale_pos_weight (XGBoost). No resampling.")
    add("- Hyperparameters were lightly tuned: logistic regression C on validation PR-AUC; random forest fixed; XGBoost trees chosen by early stopping on validation.")
    add("- PR-AUC is average precision. The 95% interval resamples test rows 200 times and is indicative only.")
    add("- Accuracy is not reported, because it is uninformative at this class balance.")
    add("")
    test_prevalence = info["splits"]["test"]["rate"]
    add(f"A model with no skill has a test PR-AUC of about {test_prevalence:.4f}, the test fraud rate.")
    add("")
    add("## Test results at the max-F1 threshold (threshold chosen on validation)")
    add("")
    add("| Model | PR-AUC | PR-AUC 95% interval | ROC-AUC | Precision | Recall | F1 | False-positive rate | TP | FP | FN | TN |")
    add("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for name, res in results.items():
        test, ci = res["test"], res["test"]["pr_auc_ci95"]
        p = res["operating_points"]["max_f1"]["test"]
        add(
            f"| {LABELS[name]} | {test['pr_auc']:.3f} | {ci[0]:.3f} - {ci[1]:.3f} | {test['roc_auc']:.3f} | "
            f"{p['precision']:.3f} | {p['recall']:.3f} | {p['f1']:.3f} | {_pct(p['fpr'], 3)} | "
            f"{p['tp']} | {p['fp']} | {p['fn']} | {p['tn']:,} |"
        )
    add("")
    add("## Test results at the threshold that reached at least 80% recall on validation")
    add("")
    add("| Model | Threshold | Precision | Recall | False-positive rate | TP | FP | FN | TN |")
    add("|---|---|---|---|---|---|---|---|---|")
    for name, res in results.items():
        p = res["operating_points"]["recall_80"]["test"]
        add(
            f"| {LABELS[name]} | {p['threshold']:.4f} | {p['precision']:.3f} | {p['recall']:.3f} | "
            f"{_pct(p['fpr'], 3)} | {p['tp']} | {p['fp']} | {p['fn']} | {p['tn']:,} |"
        )
    add("")
    add("## Validation results (used for selection)")
    add("")
    add("| Model | Validation PR-AUC | Validation ROC-AUC | Parameters |")
    add("|---|---|---|---|")
    for name, res in results.items():
        val = res["validation"]
        params = ", ".join(f"{k}={v}" for k, v in res["params"].items())
        add(f"| {LABELS[name]} | {val['pr_auc']:.3f} | {val['roc_auc']:.3f} | {params} |")
    add("")
    add(f"Highest validation PR-AUC: **{LABELS[selected]}**. This was decided on validation data, before looking at the test split.")
    if not info["xgboost_included"]:
        add("")
        add("XGBoost was not installed when this ran, so it is not part of the comparison.")
    add("")
    add("## Figures")
    add("")
    add("![Precision-recall curves on the test set](figures/pr_curves_test.png)")
    add("")
    add("![Confusion matrices on the test set](figures/confusion_matrices_test.png)")
    add("")
    add("## Limitations")
    add("")
    add("- The OpenML copy has no Time column. Time order is assumed from row order, which was not independently verified.")
    add("- The features are anonymised PCA components, so the models cannot be interpreted feature by feature.")
    add("- The test split contains few frauds, so the intervals are wide. Differences smaller than the intervals should not be read as one model being better.")
    add("- The fraud rate differs between splits (see the Data table), so a threshold chosen on validation does not transfer perfectly.")
    add("- This is a benchmark on a public 2013 card dataset. It says nothing about how the same models would perform on other data.")
    add("- The model that runs inside the FinGuard payment flow is a separate model trained on a synthetic behavioural dataset. Its results must be labelled synthetic wherever they appear.")
    add("")

    path.write_text("\n".join(lines), encoding="utf-8")
