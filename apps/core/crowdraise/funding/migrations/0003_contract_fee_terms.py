# FUND-F06: ContractFeeTerms (written by hand while Docker was unavailable; checked with makemigrations --check).

import django.db.models.deletion
import uuid
from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('contracts', '0006_funding_hold_source'),
        ('funding', '0002_funding_phase'),
    ]

    operations = [
        migrations.CreateModel(
            name='ContractFeeTerms',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('investor_pct', models.DecimalField(decimal_places=2, max_digits=5)),
                ('founder_pct', models.DecimalField(decimal_places=2, max_digits=5)),
                ('frozen_at', models.DateTimeField(blank=True, null=True)),
                ('contract', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='fee_terms', to='contracts.contract')),
            ],
            options={
                'ordering': ('-created_at', '-id'),
                'abstract': False,
                'constraints': [
                    models.CheckConstraint(condition=models.Q(('investor_pct__gte', Decimal('0.00')), ('investor_pct__lte', Decimal('10.00'))), name='contract_fee_terms_investor_pct_range'),
                    models.CheckConstraint(condition=models.Q(('founder_pct__gte', Decimal('0.00')), ('founder_pct__lte', Decimal('10.00'))), name='contract_fee_terms_founder_pct_range'),
                ],
            },
        ),
    ]
