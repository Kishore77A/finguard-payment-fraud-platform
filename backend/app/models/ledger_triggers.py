from sqlalchemy import DDL, event

from app.models.ledger import LedgerEntry

# Postgres-only integrity rules for the ledger. The same SQL is copied into the Alembic migration
# (migrations are snapshots), and registered here so test databases built by create_all get it too.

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

# Everything hangs off ledger_entries' after_create: by then journal_entries already exists.
for _statement in (
    CHECK_BALANCED_FN,
    BALANCED_TRIGGER,
    FORBID_MUTATION_FN,
    APPEND_ONLY_LEDGER,
    APPEND_ONLY_JOURNAL,
):
    event.listen(LedgerEntry.__table__, "after_create", DDL(_statement).execute_if(dialect="postgresql"))
