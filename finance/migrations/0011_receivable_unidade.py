"""Unidade na cobrança (Entrega 1 de `docs/specs/2026-12-02-unidades.md`):
a do horário, senão a do atendimento, senão a do recurso do exame, senão
a principal.
"""

import django.db.models.deletion
from django.db import migrations, models

from base.db import composite_tenant_foreign_key


class Migration(migrations.Migration):

    dependencies = [
        ('scheduling', '0014_unidade'),
        ('clinical', '0015_encounter_unidade'),
        ('agenda_exames', '0002_recurso_unidade'),
        ('finance', '0010_cobranca_zero_quitada'),
        ('tenancy', '0026_unidade_principal'),
    ]

    operations = [
        migrations.AddField(
            model_name='receivable',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.RunSQL(
            'UPDATE finance_receivable x SET unidade_id = a.unidade_id FROM scheduling_appointment a WHERE a.id = x.appointment_id AND x.unidade_id IS NULL AND a.unidade_id IS NOT NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            'UPDATE finance_receivable x SET unidade_id = e.unidade_id FROM clinical_encounter e WHERE e.id = x.encounter_id AND x.unidade_id IS NULL AND e.unidade_id IS NOT NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            'UPDATE finance_receivable x SET unidade_id = r.unidade_id FROM agenda_exames_reserva v JOIN agenda_exames_recurso r ON r.id = v.recurso_id WHERE v.id = x.reserva_exame_id AND x.unidade_id IS NULL AND r.unidade_id IS NOT NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            'UPDATE finance_receivable x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL',
            migrations.RunSQL.noop,
        ),
        composite_tenant_foreign_key('finance_receivable', 'unidade_id', 'tenancy_unidade', 'finance_receivable_unidade_tenant_fk'),
    ]
