"""Register the deployed fraud model in the model_versions table and mark it active.

Run from the backend folder: python ../scripts/register_model.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.database import SessionLocal  # noqa: E402
from app.fraud.model import FraudModel  # noqa: E402
from app.repositories.fraud_repository import FraudRepository  # noqa: E402


def main() -> None:
    model = FraudModel.load()
    with SessionLocal() as db:
        FraudRepository(db).register_model(
            model.version, model.metadata.get("metrics", {}), model.artifact_path
        )
        db.commit()
    print(f"Registered and activated model {model.version}")


if __name__ == "__main__":
    main()
