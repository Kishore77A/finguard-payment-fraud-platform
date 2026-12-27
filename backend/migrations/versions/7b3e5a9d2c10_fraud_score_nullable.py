"""fraud assessments: risk_score may be null when the model is unavailable

Revision ID: 7b3e5a9d2c10
Revises: 4a1d9e7c0b21
"""
import sqlalchemy as sa
from alembic import op

revision = "7b3e5a9d2c10"
down_revision = "4a1d9e7c0b21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("fraud_assessments", "risk_score", existing_type=sa.Float(), nullable=True)


def downgrade() -> None:
    # Lossy: rows without a score get 0 so the NOT NULL constraint can return.
    op.execute("UPDATE fraud_assessments SET risk_score = 0 WHERE risk_score IS NULL")
    op.alter_column("fraud_assessments", "risk_score", existing_type=sa.Float(), nullable=False)
