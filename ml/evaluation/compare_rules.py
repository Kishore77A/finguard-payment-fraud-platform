"""Compare rules-only, model-only and the hybrid engine on the SYNTHETIC test split.

Rule constants were fixed before this comparison and were not tuned on the test split.
Run from the project root: python -m ml.evaluation.compare_rules
"""
import json
from collections import Counter

import joblib
import numpy as np

from app.fraud.engine import combine, decision_from_rules
from app.fraud.features import FEATURE_NAMES
from app.fraud.rules import DEFAULT_POLICY, evaluate_rules
from app.models.enums import FraudDecision
from ml.evaluation.metrics import operating_point
from ml.preprocessing.data import ROOT, chronological_split
from ml.synthetic.generator import load_or_generate
from ml.training.train_deployed import incident_detection

DEPLOYED = ROOT / "ml" / "artifacts" / "deployed"


def summarise(flag, y, test):
    point = operating_point(y, flag.astype(float), 0.5)
    return {"point": point, "incidents": incident_detection(test, flag)}


def main() -> None:
    _, _, test = chronological_split(load_or_generate())
    metadata = json.loads((DEPLOYED / "model_metadata.json").read_text(encoding="utf-8"))
    model = joblib.load(DEPLOYED / "fraud_model.joblib")
    review, decline = metadata["thresholds"]["review"], metadata["thresholds"]["decline"]

    features = test[FEATURE_NAMES]
    scores = model.predict_proba(features)[:, 1]
    amounts = test["amount_minor"].to_numpy()
    y = test["label"].to_numpy()

    rules_flag = np.zeros(len(test), dtype=bool)
    hybrid_flag = np.zeros(len(test), dtype=bool)
    model_flag = scores >= review
    rules_counts, hybrid_counts = Counter(), Counter()
    for i, row in enumerate(features.to_dict("records")):
        hits = evaluate_rules(row, int(amounts[i]), DEFAULT_POLICY)
        rules_decision = decision_from_rules(hits)
        hybrid_decision = combine(hits, float(scores[i]), review, decline, DEFAULT_POLICY)
        rules_flag[i] = rules_decision != FraudDecision.APPROVE
        hybrid_flag[i] = hybrid_decision != FraudDecision.APPROVE
        rules_counts[rules_decision.value] += 1
        hybrid_counts[hybrid_decision.value] += 1

    results = {
        "Rules only": summarise(rules_flag, y, test),
        "Model only (review threshold)": summarise(model_flag, y, test),
        "Hybrid (rules + model)": summarise(hybrid_flag, y, test),
    }
    scenarios = [s for s in results["Rules only"]["incidents"] if s != "all"]

    lines = [
        "# Rules only vs model only vs hybrid engine (SYNTHETIC DATA)",
        "",
        "Evaluated on the chronological test split of the simulated dataset. A transaction counts as flagged when the",
        "decision is REVIEW or DECLINE (for the model alone: score at or above the review threshold).",
        "Rule constants were fixed before this comparison and not tuned on the test split.",
        "These numbers describe the simulator, not real fraud.",
        "",
        "| Engine | Precision | Recall | Legit flagged per 10,000 | TP | FP | FN | TN |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, res in results.items():
        p = res["point"]
        lines.append(
            f"| {name} | {p['precision']:.3f} | {p['recall']:.3f} | {10_000 * p['fpr']:.1f} | "
            f"{p['tp']} | {p['fp']} | {p['fn']} | {p['tn']:,} |"
        )
    model_point = results["Model only (review threshold)"]["point"]
    hybrid_point = results["Hybrid (rules + model)"]["point"]
    lines += [
        "",
        "Effect of adding the rules to the model (hybrid minus model only): "
        f"TP {hybrid_point['tp'] - model_point['tp']:+d}, FP {hybrid_point['fp'] - model_point['fp']:+d}, "
        f"FN {hybrid_point['fn'] - model_point['fn']:+d}.",
        "",
        "## Fraud incidents with at least one event flagged",
        "",
        "| Engine | All | " + " | ".join(scenarios) + " |",
        "|---|---|" + "---|" * len(scenarios),
    ]
    for name, res in results.items():
        inc = res["incidents"]
        cells = [f"{100 * inc['all']['detected']:.0f}% of {inc['all']['incidents']}"]
        cells += [f"{100 * inc[s]['detected']:.0f}% of {inc[s]['incidents']}" for s in scenarios]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += [
        "",
        f"Decision counts, rules only: {dict(rules_counts)}",
        f"Decision counts, hybrid: {dict(hybrid_counts)}",
        "",
    ]
    report = "\n".join(lines)
    (DEPLOYED / "rules_vs_hybrid.md").write_text(report, encoding="utf-8")
    print(report)
    print(f"Saved {DEPLOYED / 'rules_vs_hybrid.md'}")


if __name__ == "__main__":
    main()
