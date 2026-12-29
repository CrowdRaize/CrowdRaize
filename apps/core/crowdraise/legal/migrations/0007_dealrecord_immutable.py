from django.db import migrations

FORWARD = """
CREATE FUNCTION legal_dealrecord_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'deal records are immutable';
END;
$$;
CREATE TRIGGER legal_dealrecord_immutable BEFORE UPDATE OR DELETE ON legal_dealrecord
FOR EACH ROW EXECUTE FUNCTION legal_dealrecord_immutable();
"""
REVERSE = """
DROP TRIGGER IF EXISTS legal_dealrecord_immutable ON legal_dealrecord;
DROP FUNCTION IF EXISTS legal_dealrecord_immutable();
"""


class Migration(migrations.Migration):
    dependencies = [("legal", "0006_templates_review_records")]

    operations = [migrations.RunSQL(FORWARD, REVERSE)]
