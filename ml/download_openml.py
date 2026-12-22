"""Fetch the credit card fraud dataset from OpenML and save it as ml/data/creditcard_openml.csv.

This copy has no Time column, so row order (the original file's time order) is used as time order.
"""
from pathlib import Path

from sklearn.datasets import fetch_openml

OUT = Path(__file__).resolve().parent / "data" / "creditcard_openml.csv"
FEATURES = [f"V{i}" for i in range(1, 29)] + ["Amount"]

print("Loading from OpenML (dataset 1597), cached after the first download...")
frame = fetch_openml(data_id=1597, as_frame=True, parser="auto").frame
frame["Class"] = frame["Class"].astype(str).astype(int)
frame = frame[FEATURES + ["Class"]]

rows, cols, frauds = len(frame), frame.shape[1], int(frame["Class"].sum())
missing = int(frame.isna().sum().sum())
print(f"rows={rows:,}  columns={cols}  frauds={frauds}  missing_values={missing}")
if rows != 284_807 or frauds != 492 or cols != 30:
    raise SystemExit("Unexpected dataset. Not saving it. Tell me these numbers.")

OUT.parent.mkdir(parents=True, exist_ok=True)
frame.to_csv(OUT, index=False)
print(f"Saved {OUT}")
