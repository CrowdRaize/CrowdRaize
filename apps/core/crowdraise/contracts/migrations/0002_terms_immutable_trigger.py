from django.db import migrations

FUNCTION = """
CREATE OR REPLACE FUNCTION contracts_contract_terms_immutable() RETURNS trigger AS $$
BEGIN
    IF NEW.deal_id IS DISTINCT FROM OLD.deal_id
       OR NEW.summary_version IS DISTINCT FROM OLD.summary_version
       OR NEW.terms_snapshot IS DISTINCT FROM OLD.terms_snapshot
       OR NEW.currency IS DISTINCT FROM OLD.currency
       OR NEW.funding_mode IS DISTINCT FROM OLD.funding_mode
       OR NEW.founder_id IS DISTINCT FROM OLD.founder_id
       OR NEW.investor_id IS DISTINCT FROM OLD.investor_id
       OR NEW.startup_id IS DISTINCT FROM OLD.startup_id THEN
        RAISE EXCEPTION 'contract_terms_immutable' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""


class Migration(migrations.Migration):
    dependencies = [("contracts", "0001_initial")]

    operations = [
        migrations.RunSQL(FUNCTION, "DROP FUNCTION IF EXISTS contracts_contract_terms_immutable();"),
        migrations.RunSQL(
            """
            CREATE TRIGGER contracts_contract_terms_immutable
            BEFORE UPDATE ON contracts_contract
            FOR EACH ROW EXECUTE FUNCTION contracts_contract_terms_immutable();
            """,
            "DROP TRIGGER IF EXISTS contracts_contract_terms_immutable ON contracts_contract;",
        ),
    ]
