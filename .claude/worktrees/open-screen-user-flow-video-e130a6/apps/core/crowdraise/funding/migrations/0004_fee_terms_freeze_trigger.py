"""FUND-F06: a frozen `ContractFeeTerms` row can never change or be deleted (rates fixed at send-for-signature).

TRUNCATE (test flush) is not a row-level operation and is unaffected.
"""

from django.db import migrations

FROZEN = """
CREATE OR REPLACE FUNCTION funding_fee_terms_frozen() RETURNS trigger AS $$
BEGIN
    IF OLD.frozen_at IS NOT NULL THEN
        RAISE EXCEPTION 'contract fee terms are frozen' USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER funding_contractfeeterms_frozen BEFORE UPDATE OR DELETE ON funding_contractfeeterms
    FOR EACH ROW EXECUTE FUNCTION funding_fee_terms_frozen();
"""

FROZEN_REVERSE = """
DROP TRIGGER IF EXISTS funding_contractfeeterms_frozen ON funding_contractfeeterms;
DROP FUNCTION IF EXISTS funding_fee_terms_frozen();
"""


class Migration(migrations.Migration):
    dependencies = [("funding", "0003_contract_fee_terms")]

    operations = [migrations.RunSQL(FROZEN, FROZEN_REVERSE)]
