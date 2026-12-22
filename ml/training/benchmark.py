"""Train and compare fraud models. Run from the project root: python -m ml.training.benchmark"""
import json
import time

import joblib
import matplotlib

matplotlib.use("Agg")  # write PNG files, never open a window

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.ensemble import RandomForestClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, precision_recall_curve  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402

from ml.evaluation.metrics import (  # noqa: E402
    bootstrap_pr_auc,
    operating_point,
    ranking_metrics,
    threshold_for_recall,
    threshold_max_f1,
)
from ml.evaluation.report import LABELS, write_report  # noqa: E402
from ml.preprocessing.data import FEATURES, ROOT, TARGET, exact_overlap, load_dataset  # noqa: E402

try:
    from xgboost import XGBClassifier
except ImportError:  # XGBoost is optional in the project spec
    XGBClassifier = None

ARTIFACTS = ROOT / "ml" / "artifacts"
MODELS_DIR = ARTIFACTS / "models"
FIGURES_DIR = ARTIFACTS / "figures"
SEED = 42


def fit_logistic(X_train, y_train, X_val, y_val):
    best = None
    for c in (0.01, 0.1, 1.0, 10.0):
        model = make_pipeline(
            StandardScaler(),
            LogisticRegression(alpha=1.0 / c, class_weight="balanced", max_iter=2000),
        )
        model.fit(X_train, y_train)
        score = average_precision_score(y_val, model.predict_proba(X_val)[:, 1])
        print(f"    C={c:<6} validation PR-AUC={score:.4f}")
        if best is None or score > best[0]:
            best = (score, c, model)
    return best[2], {"C": best[1]}


def fit_random_forest(X_train, y_train):
    params = {"n_estimators": 150, "max_depth": 12, "min_samples_leaf": 5}
    model = RandomForestClassifier(
        **params,
        max_features="sqrt",
        class_weight="balanced_subsample",
        n_jobs=-1,
        random_state=SEED,
    )
    model.fit(X_train, y_train)
    return model, params


def fit_xgboost(X_train, y_train, X_val, y_val):
    positives = int(y_train.sum())
    weight = (len(y_train) - positives) / positives
    model = XGBClassifier(
        n_estimators=600,
        learning_rate=0.05,
        max_depth=4,
        subsample=0.8,
        colsample_bytree=0.8,
        scale_pos_weight=weight,
        eval_metric="aucpr",
        early_stopping_rounds=40,
        tree_method="hist",
        n_jobs=-1,
        random_state=SEED,
    )
    model.fit(X_train, y_train, eval_set=[(X_val, y_val)], verbose=False)
    params = {
        "best_iteration": int(model.best_iteration),
        "max_depth": 4,
        "learning_rate": 0.05,
        "scale_pos_weight": round(float(weight), 1),
    }
    return model, params


def save_plots(results, test_scores, y_test) -> None:
    prevalence = float(np.mean(y_test))

    fig, ax = plt.subplots(figsize=(6.5, 5))
    for name, scores in test_scores.items():
        precision, recall, _ = precision_recall_curve(y_test, scores)
        pr_auc = results[name]["test"]["pr_auc"]
        ax.plot(recall, precision, label=f"{LABELS[name]} (PR-AUC {pr_auc:.3f})")
    ax.axhline(prevalence, linestyle="--", color="grey", label=f"no skill ({prevalence:.4f})")
    ax.set_xlabel("recall")
    ax.set_ylabel("precision")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1.02)
    ax.set_title("Precision-recall curves (test set)")
    ax.legend(loc="upper right")
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / "pr_curves_test.png", dpi=120)
    plt.close(fig)

    names = list(test_scores)
    fig, axes = plt.subplots(1, len(names), figsize=(4.2 * len(names), 4), squeeze=False)
    for ax, name in zip(axes[0], names):
        point = results[name]["operating_points"]["max_f1"]["test"]
        matrix = np.array([[point["tn"], point["fp"]], [point["fn"], point["tp"]]])
        shade = np.log1p(matrix)
        ax.imshow(shade, cmap="Blues")
        for (i, j), value in np.ndenumerate(matrix):
            color = "white" if shade[i, j] > shade.max() / 2 else "black"
            ax.text(j, i, f"{value:,}", ha="center", va="center", color=color)
        ax.set_xticks([0, 1], labels=["legit", "fraud"])
        ax.set_yticks([0, 1], labels=["legit", "fraud"])
        ax.set_xlabel("predicted")
        ax.set_ylabel("actual")
        ax.set_title(LABELS[name])
    fig.tight_layout()
    fig.savefig(FIGURES_DIR / "confusion_matrices_test.png", dpi=120)
    plt.close(fig)


def main() -> None:
    data = load_dataset()
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)

    X_train, y_train = data.train[FEATURES], data.train[TARGET].to_numpy()
    X_val, y_val = data.validation[FEATURES], data.validation[TARGET].to_numpy()
    X_test, y_test = data.test[FEATURES], data.test[TARGET].to_numpy()

    print(f"Source: {data.source}")
    print(f"Time basis: {data.time_basis}")
    for label, part in (("train", data.train), ("validation", data.validation), ("test", data.test)):
        print(f"  {label:<11} rows={len(part):>7,}  frauds={int(part[TARGET].sum()):>4}")

    trainers = [
        ("logistic_regression", lambda: fit_logistic(X_train, y_train, X_val, y_val)),
        ("random_forest", lambda: fit_random_forest(X_train, y_train)),
    ]
    if XGBClassifier is not None:
        trainers.append(("xgboost", lambda: fit_xgboost(X_train, y_train, X_val, y_val)))
    else:
        print("xgboost is not installed: it will be skipped")

    results: dict[str, dict] = {}
    test_scores: dict[str, np.ndarray] = {}
    for name, train in trainers:
        print(f"\n[{LABELS[name]}] training...")
        started = time.perf_counter()
        model, params = train()
        seconds = time.perf_counter() - started

        val_scores = model.predict_proba(X_val)[:, 1]
        scores = model.predict_proba(X_test)[:, 1]
        threshold_f1 = threshold_max_f1(y_val, val_scores)
        threshold_recall = threshold_for_recall(y_val, val_scores, 0.80)
        low, high = bootstrap_pr_auc(y_test, scores)

        results[name] = {
            "params": params,
            "train_seconds": round(seconds, 1),
            "validation": ranking_metrics(y_val, val_scores),
            "test": {**ranking_metrics(y_test, scores), "pr_auc_ci95": [low, high]},
            "operating_points": {
                "max_f1": {
                    "validation": operating_point(y_val, val_scores, threshold_f1),
                    "test": operating_point(y_test, scores, threshold_f1),
                },
                "recall_80": {
                    "validation": operating_point(y_val, val_scores, threshold_recall),
                    "test": operating_point(y_test, scores, threshold_recall),
                },
            },
        }
        test_scores[name] = scores
        joblib.dump(model, MODELS_DIR / f"{name}.joblib", compress=3)
        print(f"  trained in {seconds:.0f}s, validation PR-AUC={results[name]['validation']['pr_auc']:.4f}")

    overlap_total, overlap_fraud = exact_overlap(data.train, data.test)
    info = {
        "source": data.source,
        "time_basis": data.time_basis,
        "features": FEATURES,
        "splits": {
            name: {
                "rows": len(part),
                "frauds": int(part[TARGET].sum()),
                "rate": float(part[TARGET].mean()),
            }
            for name, part in (("train", data.train), ("validation", data.validation), ("test", data.test))
        },
        "test_rows_identical_to_train_rows": overlap_total,
        "test_fraud_rows_identical_to_train_rows": overlap_fraud,
        "xgboost_included": "xgboost" in results,
    }
    selected = max(results, key=lambda n: results[n]["validation"]["pr_auc"])

    (ARTIFACTS / "benchmark_metrics.json").write_text(
        json.dumps({"info": info, "results": results, "selected_by_validation_pr_auc": selected}, indent=2),
        encoding="utf-8",
    )
    save_plots(results, test_scores, y_test)
    write_report(ARTIFACTS / "benchmark_report.md", info, results, selected)

    print("\n=== Summary (test set; thresholds chosen on validation) ===")
    print(f"no-skill PR-AUC (test fraud rate): {info['splits']['test']['rate']:.4f}")
    for name, res in results.items():
        p = res["operating_points"]["max_f1"]["test"]
        ci = res["test"]["pr_auc_ci95"]
        print(
            f"{LABELS[name]:<20} PR-AUC={res['test']['pr_auc']:.3f} [{ci[0]:.3f}-{ci[1]:.3f}]  "
            f"precision={p['precision']:.3f}  recall={p['recall']:.3f}  F1={p['f1']:.3f}  FPR={100 * p['fpr']:.3f}%"
        )
    print(f"Highest validation PR-AUC: {LABELS[selected]}")
    print(f"Test rows identical to train rows: {overlap_total:,} (fraud: {overlap_fraud})")
    print(f"Report: {ARTIFACTS / 'benchmark_report.md'}")


if __name__ == "__main__":
    main()
