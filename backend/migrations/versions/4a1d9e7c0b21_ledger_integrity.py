"""ledger integrity: nullable journal transaction, balance trigger, append-only guards

Revision ID: 4a1d9e7c0b21
Revises: c23c9b9e5d19
"""
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "4a1d9e7c0b21"
down_revision = "c23c9b9e5d19"
branch_labels = None
depends_on = None

CHECK_BALANCED_FN = """
CREATE OR REPLACE FUNCTION check_journal_balanced() RETURNS trigger AS $$
DECLARE
    jid uuid;
    debits bigint;
    credits bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        jid := OLD.journal_id;
    ELSE
        jid := NEW.journal_id;
    END IF;
    SELECT COALESCE(SUM(amount_minor) FILTER (WHERE entry_type = 'DEBIT'), 0),
           COALESCE(SUM(amount_minor) FILTER (WHERE entry_type = 'CREDIT'), 0)
      INTO debits, credits
      FROM ledger_entries
     WHERE journal_id = jid;
    IF debits <> credits THEN
        RAISE EXCEPTION 'ledger journal is unbalanced'
            USING ERRCODE = '23514',
                  DETAIL = 'journal ' || jid::text || ' debits=' || debits::text || ' credits=' || credits::text;
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;
"""

BALANCED_TRIGGER = """
CREATE CONSTRAINT TRIGGER trg_ledger_entries_balanced
AFTER INSERT OR UPDATE OR DELETE ON ledger_entries
DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION check_journal_balanced();
"""

FORBID_MUTATION_FN = """
CREATE OR REPLACE FUNCTION forbid_ledger_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'ledger tables are append-only' USING ERRCODE = '23001';
END;
$$ LANGUAGE plpgsql;
"""

APPEND_ONLY_LEDGER = """
CREATE TRIGGER trg_ledger_entries_append_only
BEFORE UPDATE OR DELETE ON ledger_entries
FOR EACH ROW EXECUTE FUNCTION forbid_ledger_mutation();
"""

APPEND_ONLY_JOURNAL = """
CREATE TRIGGER trg_journal_entries_append_only
BEFORE UPDATE OR DELETE ON journal_entries
FOR EACH ROW EXECUTE FUNCTION forbid_ledger_mutation();
"""


def upgrade() -> None:
    op.alter_column(
        "journal_entries",
        "transaction_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=True,
    )
    op.execute(CHECK_BALANCED_FN)
    op.execute(BALANCED_TRIGGER)
    op.execute(FORBID_MUTATION_FN)
    op.execute(APPEND_ONLY_LEDGER)
    op.execute(APPEND_ONLY_JOURNAL)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_journal_entries_append_only ON journal_entries")
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_entries_append_only ON ledger_entries")
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_entries_balanced ON ledger_entries")
    op.execute("DROP FUNCTION IF EXISTS forbid_ledger_mutation()")
    op.execute("DROP FUNCTION IF EXISTS check_journal_balanced()")
    op.alter_column(
        "journal_entries",
        "transaction_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )
