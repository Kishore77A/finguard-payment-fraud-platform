# FinGuard deployed fraud model (SYNTHETIC DATA)

Everything below comes from simulated transactions. These numbers describe how the model behaves on the
simulator that this project's author wrote, not how it would behave on real customers. They must not be
quoted as real-world fraud detection performance.

Model version: `synthetic-random_forest-20261223` (Random Forest). Generated 2026-12-23.

## Data

Simulator settings: n_users=3000, days=60, incident_rate=0.12, seed=42. Chronological split 60/20/20 by timestamp.

| Split | Rows | Fraud events | Fraud incidents | Fraud rate |
|---|---|---|---|---|
| train | 132,362 | 877 | 184 | 0.663% |
| validation | 44,121 | 270 | 72 | 0.612% |
| test | 44,121 | 318 | 65 | 0.721% |

Fraud events arrive in bursts, so the number of independent cases is the incident count, not the event count.

## Model selection (validation PR-AUC decides)

| Model | Validation PR-AUC | Test PR-AUC |
|---|---|---|
| Logistic Regression | 0.819 | 0.906 |
| Random Forest | 0.906 | 0.949 |
| XGBoost | 0.903 | 0.949 |

Selected: **Random Forest**. Test PR-AUC 0.949 (row-level 95% interval 0.930 - 0.966, which overstates certainty because events within an incident are correlated).
No-skill PR-AUC on the test split is about 0.0072.

## Policy thresholds (chosen on validation)

- review threshold 0.5244: the highest score that still reaches 85% validation recall
- decline threshold 0.6104: the lowest score with at least 90% validation precision
- The score is a ranking score, not a calibrated probability.

## Test results at each threshold

| Threshold | Precision | Recall | False-positive rate | Legit flagged per 10,000 | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|---|
| review (0.5244) | 0.921 | 0.877 | 0.055% | 5.5 | 279 | 24 | 39 | 43,779 |
| decline (0.6104) | 0.961 | 0.852 | 0.025% | 2.5 | 271 | 11 | 47 | 43,792 |

## Fraud incidents caught at the review threshold (test split)

| Scenario | Incidents | Share with at least one event flagged |
|---|---|---|
| all | 65 | 91% |
| ato_burst | 23 | 96% |
| card_testing | 19 | 100% |
| high_value | 19 | 84% |
| subtle | 4 | 50% |

## Limitations

- The data is simulated from assumptions written by the project author. The model can only learn patterns the simulator contains.
- The simulator is stationary: fraud tactics do not change over time, which real fraud does. Real-world drift would lower these numbers.
- The subtle fraud type is built to resemble normal behaviour, and detection of it is expected to be weak.
- A user's first transactions have no history, so behavioural features are neutral. Rules must cover that case.
- Hyperparameters were lightly tuned. Thresholds were chosen on validation, not on test.
