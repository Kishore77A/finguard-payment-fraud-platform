"""Explore the credit card fraud dataset. Run: python ml/preprocessing/explore.py"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # write PNG files, never open a window

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "ml" / "data"
FIG_DIR = ROOT / "ml" / "artifacts" / "figures"


def load() -> tuple[pd.DataFrame, str]:
    kaggle, openml = DATA_DIR / "creditcard.csv", DATA_DIR / "creditcard_openml.csv"
    if kaggle.exists():
        return pd.read_csv(kaggle), "Kaggle file (has a Time column)"
    if openml.exists():
        return pd.read_csv(openml), "OpenML copy (no Time column; row order is used as time order)"
    raise SystemExit(f"No dataset found in {DATA_DIR}")


def main() -> None:
    df, source = load()
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    print("== Source ==")
    print(source)

    print("\n== Shape ==")
    print(df.shape)
    print("\n== Columns ==")
    print(list(df.columns))
    print("\n== Missing values (total) ==")
    print(int(df.isna().sum().sum()))
    print("\n== Duplicate rows ==")
    print(int(df.duplicated().sum()))

    counts = df["Class"].value_counts().sort_index()
    legit, fraud = int(counts.get(0, 0)), int(counts.get(1, 0))
    print("\n== Class balance ==")
    print(f"legit={legit:,}  fraud={fraud:,}  fraud_rate={fraud / len(df):.4%}")
    print(
        f"Always predicting 'legit' scores {legit / len(df):.2%} accuracy and catches zero fraud, "
        "which is why we never use accuracy."
    )
    print(f"A model with no skill has PR-AUC about {fraud / len(df):.4f} (the fraud rate).")

    if "Time" in df.columns:
        ordered = df.sort_values("Time", kind="stable").reset_index(drop=True)
        print("\n== Time ==")
        print(f"span={df['Time'].max() / 3600:.1f} hours, rows sorted by Time: {bool(df['Time'].is_monotonic_increasing)}")
    else:
        ordered = df.reset_index(drop=True)
        print("\n== Time ==")
        print("No Time column: row order is treated as time order (limitation to state in the report).")

    print("\n== Amount by class ==")
    print(df.groupby("Class")["Amount"].describe().round(2).to_string())

    n = len(ordered)
    train_end, val_end = int(n * 0.6), int(n * 0.8)
    parts = {
        "train": ordered.iloc[:train_end],
        "validation": ordered.iloc[train_end:val_end],
        "test": ordered.iloc[val_end:],
    }
    print("\n== Chronological 60/20/20 split (preview) ==")
    for name, part in parts.items():
        print(f"{name:<11} rows={len(part):>7,}  frauds={int(part['Class'].sum()):>4}  rate={part['Class'].mean():.4%}")

    fig, ax = plt.subplots(figsize=(5, 4))
    ax.bar(["legit", "fraud"], [legit, fraud], color=["#4c78a8", "#e45756"])
    ax.set_yscale("log")
    ax.set_ylabel("transactions")
    ax.set_title("Class balance (log scale)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "class_balance.png", dpi=120)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4))
    bins = np.logspace(-2, np.log10(df["Amount"].max() + 1), 60)
    for label, cls, color in (("legit", 0, "#4c78a8"), ("fraud", 1, "#e45756")):
        values = df.loc[df["Class"] == cls, "Amount"].clip(lower=0.01)
        ax.hist(values, bins=bins, alpha=0.6, density=True, label=label, color=color)
    ax.set_xscale("log")
    ax.set_xlabel("amount (log scale)")
    ax.set_ylabel("density")
    ax.set_title("Transaction amount by class")
    ax.legend()
    fig.tight_layout()
    fig.savefig(FIG_DIR / "amount_by_class.png", dpi=120)
    plt.close(fig)

    chunk = np.arange(n) * 20 // n
    per_chunk = ordered.groupby(chunk)["Class"].agg(["size", "sum"])
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(per_chunk.index, per_chunk["sum"], color="#e45756")
    ax.set_xlabel("time order (20 equal chunks of rows)")
    ax.set_ylabel("frauds")
    ax.set_title("Fraud count across the time-ordered data")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fraud_over_time.png", dpi=120)
    plt.close(fig)

    print(f"\nFigures saved to {FIG_DIR}")


if __name__ == "__main__":
    main()
