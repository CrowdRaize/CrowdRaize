from typing import Any

from django.db import migrations

FUNCTION = """
CREATE OR REPLACE FUNCTION audit_log_reject_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit log is append-only' USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;
"""

FORWARD: list[str | tuple[str, Any]] = [
    FUNCTION,
    """
    CREATE TRIGGER audit_log_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_auditlog
    FOR EACH ROW EXECUTE FUNCTION audit_log_reject_change();
    """,
    """
    CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON audit_auditlog
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_reject_change();
    """,
]
REVERSE: list[str | tuple[str, Any]] = [
    "DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_auditlog;",
    "DROP TRIGGER IF EXISTS audit_log_no_update_delete ON audit_auditlog;",
    "DROP FUNCTION IF EXISTS audit_log_reject_change();",
]


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial")]
    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
