# FinGuard fraud model benchmark (public dataset)

Generated 2026-12-22 by `python -m ml.training.benchmark`. Every number below is produced by that script.

## Data

- Source: OpenML dataset 1597 (copy of the ULB credit card fraud data)
- Time ordering: row order; this copy has no Time column, and the original file is time-ordered, but this copy's order was not independently verified
- Features (30): V1-V28 (anonymised PCA components), Amount, log_amount. Time is not used as a feature.

| Split | Rows | Frauds | Fraud rate |
|---|---|---|---|
| train | 170,884 | 360 | 0.211% |
| validation | 56,961 | 57 | 0.100% |
| test | 56,962 | 75 | 0.132% |

Leakage check: 648 test rows have feature values identical to a training row (0 of them fraud). They were kept, not removed.

## Method

- Chronological split: earliest 60% train, next 20% validation, last 20% test. No shuffling.
- Model and threshold selection used the validation split only. The test split was used once, for reporting.
- Class imbalance: class weights (logistic regression, random forest) and scale_pos_weight (XGBoost). No resampling.
- Hyperparameters were lightly tuned: logistic regression C on validation PR-AUC; random forest fixed; XGBoost trees chosen by early stopping on validation.
- PR-AUC is average precision. The 95% interval resamples test rows 200 times and is indicative only.
- Accuracy is not reported, because it is uninformative at this class balance.

A model with no skill has a test PR-AUC of about 0.0013, the test fraud rate.

## Test results at the max-F1 threshold (threshold chosen on validation)

| Model | PR-AUC | PR-AUC 95% interval | ROC-AUC | Precision | Recall | F1 | False-positive rate | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Logistic Regression | 0.745 | 0.619 - 0.852 | 0.982 | 0.943 | 0.667 | 0.781 | 0.005% | 50 | 3 | 25 | 56,884 |
| Random Forest | 0.815 | 0.711 - 0.887 | 0.966 | 0.889 | 0.747 | 0.812 | 0.012% | 56 | 7 | 19 | 56,880 |
| XGBoost | 0.795 | 0.685 - 0.865 | 0.981 | 0.902 | 0.733 | 0.809 | 0.011% | 55 | 6 | 20 | 56,881 |

## Test results at the threshold that reached at least 80% recall on validation

| Model | Threshold | Precision | Recall | False-positive rate | TP | FP | FN | TN |
|---|---|---|---|---|---|---|---|---|
| Logistic Regression | 0.9633 | 0.412 | 0.840 | 0.158% | 63 | 90 | 12 | 56,797 |
| Random Forest | 0.1128 | 0.446 | 0.827 | 0.135% | 62 | 77 | 13 | 56,810 |
| XGBoost | 0.8447 | 0.630 | 0.773 | 0.060% | 58 | 34 | 17 | 56,853 |

## Validation results (used for selection)

| Model | Validation PR-AUC | Validation ROC-AUC | Parameters |
|---|---|---|---|
| Logistic Regression | 0.774 | 0.970 | C=10.0 |
| Random Forest | 0.770 | 0.981 | n_estimators=150, max_depth=12, min_samples_leaf=5 |
| XGBoost | 0.777 | 0.975 | best_iteration=109, max_depth=4, learning_rate=0.05, scale_pos_weight=473.7 |

Highest validation PR-AUC: **XGBoost**. This was decided on validation data, before looking at the test split.

## Figures

![Precision-recall curves on the test set](figures/pr_curves_test.png)

![Confusion matrices on the test set](figures/confusion_matrices_test.png)

## Limitations

- The OpenML copy has no Time column. Time order is assumed from row order, which was not independently verified.
- The features are anonymised PCA components, so the models cannot be interpreted feature by feature.
- The test split contains few frauds, so the intervals are wide. Differences smaller than the intervals should not be read as one model being better.
- The fraud rate differs between splits (see the Data table), so a threshold chosen on validation does not transfer perfectly.
- This is a benchmark on a public 2013 card dataset. It says nothing about how the same models would perform on other data.
- The model that runs inside the FinGuard payment flow is a separate model trained on a synthetic behavioural dataset. Its results must be labelled synthetic wherever they appear.
