# Rules only vs model only vs hybrid engine (SYNTHETIC DATA)

Evaluated on the chronological test split of the simulated dataset. A transaction counts as flagged when the
decision is REVIEW or DECLINE (for the model alone: score at or above the review threshold).
Rule constants were fixed before this comparison and not tuned on the test split.
These numbers describe the simulator, not real fraud.

| Engine | Precision | Recall | Legit flagged per 10,000 | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|
| Rules only | 0.739 | 0.374 | 9.6 | 119 | 42 | 199 | 43,761 |
| Model only (review threshold) | 0.921 | 0.877 | 5.5 | 279 | 24 | 39 | 43,779 |
| Hybrid (rules + model) | 0.813 | 0.890 | 14.8 | 283 | 65 | 35 | 43,738 |

Effect of adding the rules to the model (hybrid minus model only): TP +4, FP +41, FN -4.

## Fraud incidents with at least one event flagged

| Engine | All | ato_burst | card_testing | high_value | subtle |
|---|---|---|---|---|---|
| Rules only | 63% of 65 | 57% of 23 | 95% of 19 | 53% of 19 | 0% of 4 |
| Model only (review threshold) | 91% of 65 | 96% of 23 | 100% of 19 | 84% of 19 | 50% of 4 |
| Hybrid (rules + model) | 92% of 65 | 96% of 23 | 100% of 19 | 89% of 19 | 50% of 4 |

Decision counts, rules only: {'APPROVE': 43960, 'REVIEW': 147, 'DECLINE': 14}
Decision counts, hybrid: {'APPROVE': 43773, 'DECLINE': 282, 'REVIEW': 66}
