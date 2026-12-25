"""Database guards for the ledger (FUND-F01): rows are append-only, and every entry balances at commit.

TRUNCATE (test flush) is not a row-level operation and is unaffected.
"""

from django.db import migrations

APPEND_ONLY = """
CREATE OR REPLACE FUNCTION ledger_no_update_delete() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'ledger rows are append-only' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER ledger_ledgeraccount_append_only BEFORE UPDATE OR DELETE ON ledger_ledgeraccount
    FOR EACH ROW EXECUTE FUNCTION ledger_no_update_delete();
CREATE TRIGGER ledger_journalentry_append_only BEFORE UPDATE OR DELETE ON ledger_journalentry
    FOR EACH ROW EXECUTE FUNCTION ledger_no_update_delete();
CREATE TRIGGER ledger_posting_append_only BEFORE UPDATE OR DELETE ON ledger_posting
    FOR EACH ROW EXECUTE FUNCTION ledger_no_update_delete();
"""

APPEND_ONLY_REVERSE = """
DROP TRIGGER IF EXISTS ledger_posting_append_only ON ledger_posting;
DROP TRIGGER IF EXISTS ledger_journalentry_append_only ON ledger_journalentry;
DROP TRIGGER IF EXISTS ledger_ledgeraccount_append_only ON ledger_ledgeraccount;
DROP FUNCTION IF EXISTS ledger_no_update_delete();
"""

BALANCED = """
CREATE OR REPLACE FUNCTION ledger_entry_balanced() RETURNS trigger AS $$
DECLARE
    total bigint;
    lines integer;
    bad_currency integer;
BEGIN
    SELECT COALESCE(SUM(p.amount_minor), 0), COUNT(*),
           COUNT(*) FILTER (WHERE p.currency <> e.currency)
      INTO total, lines, bad_currency
      FROM ledger_posting p JOIN ledger_journalentry e ON e.id = p.entry_id
     WHERE p.entry_id = NEW.entry_id;
    IF total <> 0 OR lines < 2 OR bad_currency > 0 THEN
        RAISE EXCEPTION 'ledger entry does not balance' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;
CREATE CONSTRAINT TRIGGER ledger_posting_balanced AFTER INSERT ON ledger_posting
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_entry_balanced();
"""

BALANCED_REVERSE = """
DROP TRIGGER IF EXISTS ledger_posting_balanced ON ledger_posting;
DROP FUNCTION IF EXISTS ledger_entry_balanced();
"""


class Migration(migrations.Migration):
    dependencies = [("ledger", "0001_initial")]

    operations = [
        migrations.RunSQL(APPEND_ONLY, APPEND_ONLY_REVERSE),
        migrations.RunSQL(BALANCED, BALANCED_REVERSE),
    ]
