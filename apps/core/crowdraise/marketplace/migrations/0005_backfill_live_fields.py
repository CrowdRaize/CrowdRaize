from django.db import migrations

# Listings approved before MKT-F03 get the searchable copy of their version, as `browse.copy_live_fields` makes it.
SQL = """
UPDATE marketplace_agentlisting l SET
    live_category = v.content->>'category',
    live_delivery = v.content->>'delivery',
    live_price_minor = v.price_minor,
    first_published_at = (
        SELECT min(x.published_at) FROM marketplace_agentlistingversion x WHERE x.listing_id = l.id
    ),
    search_vector =
        setweight(to_tsvector('english', v.content->>'title'), 'A')
        || setweight(to_tsvector('english', replace(v.content->>'category', '_', ' ')), 'B')
        || setweight(to_tsvector('english', v.content->>'description'), 'C')
FROM marketplace_agentlistingversion v
WHERE v.id = l.published_version_id
"""


class Migration(migrations.Migration):
    dependencies = [("marketplace", "0004_buying")]

    operations = [migrations.RunSQL(SQL, migrations.RunSQL.noop)]
