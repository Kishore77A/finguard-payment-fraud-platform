"""Train the model that runs inside FinGuard, on SYNTHETIC behavioural data.

Run from the project root: python -m ml.training.train_deployed
"""
import json
from datetime import datetime, timezone

import joblib
import numpy as np
from sklearn.metrics import precision_recall_curve

from ml.evaluation.metrics import bootstrap_pr_auc, operating_point, ranking_metrics
from ml.evaluation.report import LABELS
from ml.preprocessing.data import ROOT, chronological_split
from ml.synthetic.generator import DEFAULTS, load_or_generate
from ml.training.benchmark import XGBClassifier, fit_logistic, fit_random_forest, fit_xgboost
from app.fraud.features import FEATURE_NAMES  # noqa: E402

DEPLOYED_DIR = ROOT / "ml" / "artifacts" / "deployed"
REVIEW_RECALL_TARGET = 0.85
DECLINE_PRECISION_TARGET = 0.90


def pick_thresholds(y_val, scores) -> tuple[float, float]:
    """review: highest threshold keeping 85% recall. decline: lowest threshold with 90% precision."""
    precision, recall, thresholds = precision_recall_curve(y_val, scores)
    p, r = precision[:-1], recall[:-1]
    reachable = np.where(r >= REVIEW_RECALL_TARGET)[0]
    review = float(thresholds[reachable[-1]]) if len(reachable) else float(thresholds[0])
    candidates = np.where((p >= DECLINE_PRECISION_TARGET) & (thresholds >= review))[0]
    decline = float(thresholds[candidates[0]]) if len(candidates) else 1.01
    return review, max(decline, review)


def incident_detection(test, flagged) -> dict[str, dict[str, float]]:
    """Share of fraud incidents with at least one event at or above the threshold."""
    mask = test["label"].to_numpy() == 1
    frauds = test[mask].copy()
    frauds["flagged"] = flagged[mask]
    per_incident = frauds.groupby("incident_id").agg(scenario=("scenario", "first"), caught=("flagged", "any"))
    result = {"all": {"incidents": int(len(per_incident)), "detected": float(per_incident["caught"].mean())}}
    for scenario, group in per_incident.groupby("scenario"):
        result[str(scenario)] = {"incidents": int(len(group)), "detected": float(group["caught"].mean())}
    return result


def split_summary(part) -> dict[str, float]:
    frauds = part[part["label"] == 1]
    return {
        "rows": int(len(part)),
        "fraud_events": int(len(frauds)),
        "fraud_incidents": int(frauds["incident_id"].nunique()),
        "fraud_rate": float(part["label"].mean()),
    }


def build_report(ctx) -> str:
    lines = []
    add = lines.append
    add("# FinGuard deployed fraud model (SYNTHETIC DATA)")
    add("")
    add("Everything below comes from simulated transactions. These numbers describe how the model behaves on the")
    add("simulator that this project's author wrote, not how it would behave on real customers. They must not be")
    add("quoted as real-world fraud detection performance.")
    add("")
    add(f"Model version: `{ctx['version']}` ({LABELS[ctx['selected']]}). Generated {ctx['trained_at']}.")
    add("")
    add("## Data")
    add("")
    add(f"Simulator settings: {ctx['settings']}. Chronological split 60/20/20 by timestamp.")
    add("")
    add("| Split | Rows | Fraud events | Fraud incidents | Fraud rate |")
    add("|---|---|---|---|---|")
    for name, s in ctx["splits"].items():
        add(f"| {name} | {s['rows']:,} | {s['fraud_events']} | {s['fraud_incidents']} | {100 * s['fraud_rate']:.3f}% |")
    add("")
    add("Fraud events arrive in bursts, so the number of independent cases is the incident count, not the event count.")
    add("")
    add("## Model selection (validation PR-AUC decides)")
    add("")
    add("| Model | Validation PR-AUC | Test PR-AUC |")
    add("|---|---|---|")
    for name, row in ctx["table"].items():
        add(f"| {LABELS[name]} | {row['validation']['pr_auc']:.3f} | {row['test']['pr_auc']:.3f} |")
    add("")
    low, high = ctx["ci"]
    add(
        f"Selected: **{LABELS[ctx['selected']]}**. Test PR-AUC {ctx['test_metrics']['pr_auc']:.3f} "
        f"(row-level 95% interval {low:.3f} - {high:.3f}, which overstates certainty because events within an incident are correlated)."
    )
    add(f"No-skill PR-AUC on the test split is about {ctx['splits']['test']['fraud_rate']:.4f}.")
    add("")
    add("## Policy thresholds (chosen on validation)")
    add("")
    add(f"- review threshold {ctx['review']:.4f}: the highest score that still reaches {int(100 * REVIEW_RECALL_TARGET)}% validation recall")
    add(f"- decline threshold {ctx['decline']:.4f}: the lowest score with at least {int(100 * DECLINE_PRECISION_TARGET)}% validation precision")
    add("- The score is a ranking score, not a calibrated probability.")
    add("")
    add("## Test results at each threshold")
    add("")
    add("| Threshold | Precision | Recall | False-positive rate | Legit flagged per 10,000 | TP | FP | FN | TN |")
    add("|---|---|---|---|---|---|---|---|---|")
    for label, p in (("review", ctx["review_point"]), ("decline", ctx["decline_point"])):
        add(
            f"| {label} ({p['threshold']:.4f}) | {p['precision']:.3f} | {p['recall']:.3f} | {100 * p['fpr']:.3f}% | "
            f"{10_000 * p['fpr']:.1f} | {p['tp']} | {p['fp']} | {p['fn']} | {p['tn']:,} |"
        )
    add("")
    add("## Fraud incidents caught at the review threshold (test split)")
    add("")
    add("| Scenario | Incidents | Share with at least one event flagged |")
    add("|---|---|---|")
    for scenario, row in ctx["incident_detection"].items():
        add(f"| {scenario} | {row['incidents']} | {100 * row['detected']:.0f}% |")
    add("")
    add("## Limitations")
    add("")
    add("- The data is simulated from assumptions written by the project author. The model can only learn patterns the simulator contains.")
    add("- The simulator is stationary: fraud tactics do not change over time, which real fraud does. Real-world drift would lower these numbers.")
    add("- The subtle fraud type is built to resemble normal behaviour, and detection of it is expected to be weak.")
    add("- A user's first transactions have no history, so behavioural features are neutral. Rules must cover that case.")
    add("- Hyperparameters were lightly tuned. Thresholds were chosen on validation, not on test.")
    add("")
    return "\n".join(lines)


def main() -> None:
    frame = load_or_generate()
    train, validation, test = chronological_split(frame)
    X_train, y_train = train[FEATURE_NAMES], train["label"].to_numpy()
    X_val, y_val = validation[FEATURE_NAMES], validation["label"].to_numpy()
    X_test, y_test = test[FEATURE_NAMES], test["label"].to_numpy()
    print(f"train={len(train):,}  validation={len(validation):,}  test={len(test):,}  (all synthetic)")

    candidates = {
        "logistic_regression": lambda: fit_logistic(X_train, y_train, X_val, y_val),
        "random_forest": lambda: fit_random_forest(X_train, y_train),
    }
    if XGBClassifier is not None:
        candidates["xgboost"] = lambda: fit_xgboost(X_train, y_train, X_val, y_val)

    table = {}
    for name, train_fn in candidates.items():
        print(f"\n[{LABELS[name]}] training...")
        model, params = train_fn()
        val_scores = model.predict_proba(X_val)[:, 1]
        test_scores = model.predict_proba(X_test)[:, 1]
        table[name] = {
            "model": model,
            "params": params,
            "val_scores": val_scores,
            "test_scores": test_scores,
            "validation": ranking_metrics(y_val, val_scores),
            "test": ranking_metrics(y_test, test_scores),
        }
        print(f"  validation PR-AUC={table[name]['validation']['pr_auc']:.4f}  test PR-AUC={table[name]['test']['pr_auc']:.4f}")

    selected = max(table, key=lambda n: table[n]["validation"]["pr_auc"])
    best = table[selected]
    review, decline = pick_thresholds(y_val, best["val_scores"])
    flagged = best["test_scores"] >= review
    now = datetime.now(timezone.utc)
    version = f"synthetic-{selected}-{now:%Y%m%d}"

    ctx = {
        "version": version,
        "selected": selected,
        "trained_at": now.strftime("%Y-%m-%d"),
        "settings": ", ".join(f"{k}={v}" for k, v in DEFAULTS.items()),
        "splits": {
            "train": split_summary(train),
            "validation": split_summary(validation),
            "test": split_summary(test),
        },
        "table": {n: {"validation": r["validation"], "test": r["test"]} for n, r in table.items()},
        "ci": bootstrap_pr_auc(y_test, best["test_scores"]),
        "test_metrics": best["test"],
        "review": review,
        "decline": decline,
        "review_point": operating_point(y_test, best["test_scores"], review),
        "decline_point": operating_point(y_test, best["test_scores"], decline),
        "incident_detection": incident_detection(test, flagged),
    }

    DEPLOYED_DIR.mkdir(parents=True, exist_ok=True)
    model_path = DEPLOYED_DIR / "fraud_model.joblib"
    joblib.dump(best["model"], model_path, compress=3)
    metadata = {
        "model_version": version,
        "model_type": selected,
        "trained_at": now.isoformat(),
        "synthetic_data": True,
        "feature_names": FEATURE_NAMES,
        "feature_baselines": {k: float(v) for k, v in train[FEATURE_NAMES].median().items()},
        "thresholds": {"review": review, "decline": decline},
        "score_note": "ranking score, not a calibrated probability",
        "params": best["params"],
        "simulator": DEFAULTS,
        "splits": ctx["splits"],
        "metrics": {
            "validation": best["validation"],
            "test": best["test"],
            "test_pr_auc_ci95": list(ctx["ci"]),
            "review_point_test": ctx["review_point"],
            "decline_point_test": ctx["decline_point"],
            "incident_detection_test": ctx["incident_detection"],
        },
    }
    (DEPLOYED_DIR / "model_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (DEPLOYED_DIR / "model_report.md").write_text(build_report(ctx), encoding="utf-8")

    print("\n=== Deployed model (SYNTHETIC data) ===")
    print(f"selected={LABELS[selected]}  version={version}")
    print(f"thresholds: review={review:.4f}  decline={decline:.4f}")
    for label, point in (("review", ctx["review_point"]), ("decline", ctx["decline_point"])):
        print(
            f"test @ {label}: precision={point['precision']:.3f}  recall={point['recall']:.3f}  "
            f"FPR={100 * point['fpr']:.3f}%  legit flagged per 10,000={10_000 * point['fpr']:.1f}"
        )
    print("incidents caught at review threshold (test):")
    for scenario, row in ctx["incident_detection"].items():
        print(f"  {scenario:<13} incidents={row['incidents']:>3}  detected={100 * row['detected']:.0f}%")
    print(f"model file: {model_path.stat().st_size / 1024:.0f} KB")
    print(f"report: {DEPLOYED_DIR / 'model_report.md'}")


if __name__ == "__main__":
    main()
