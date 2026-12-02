"""Unidade no atendimento (Entrega 1 de `docs/specs/2026-12-02-unidades.md`):
a do horário a que ele pende, senão a principal.
"""

import django.db.models.deletion
from django.db import migrations, models

from base.db import composite_tenant_foreign_key


class Migration(migrations.Migration):

    dependencies = [
        ('scheduling', '0014_unidade'),
        ('clinical', '0014_encounterexamlink'),
        ('tenancy', '0026_unidade_principal'),
    ]

    operations = [
        migrations.AddField(
            model_name='encounter',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.RunSQL(
            'UPDATE clinical_encounter x SET unidade_id = a.unidade_id FROM scheduling_appointment a WHERE a.id = x.appointment_id AND x.unidade_id IS NULL AND a.unidade_id IS NOT NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            'UPDATE clinical_encounter x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL',
            migrations.RunSQL.noop,
        ),
        composite_tenant_foreign_key('clinical_encounter', 'unidade_id', 'tenancy_unidade', 'clinical_encounter_unidade_tenant_fk'),
    ]
