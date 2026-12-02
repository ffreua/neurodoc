"""Unidade na agenda (Entrega 1 de `docs/specs/2026-12-02-unidades.md`).

Coluna anulável com a chave composta `(tenant_id, unidade_id)`; horário,
regra, pausa e o horário incluído ou excluído recebem a principal da
clínica. Férias, bloqueio e feriado ficam nulos (são do médico), e a lista
de espera também (nula = qualquer unidade).
"""

import django.db.models.deletion
from django.db import migrations, models

from base.db import composite_tenant_foreign_key


class Migration(migrations.Migration):

    dependencies = [
        ('scheduling', '0013_teleatendimento_link'),
        ('tenancy', '0026_unidade_principal'),
    ]

    operations = [
        migrations.AddField(
            model_name='appointment',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.AddField(
            model_name='availabilityrule',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.AddField(
            model_name='pacienteemespera',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.AddField(
            model_name='recurringbreak',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.AddField(
            model_name='scheduleblock',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.RunSQL(
            'UPDATE scheduling_appointment x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            'UPDATE scheduling_availabilityrule x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            'UPDATE scheduling_recurringbreak x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            "UPDATE scheduling_scheduleblock x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL AND x.kind IN ('extra_availability', 'removed_slot')",
            migrations.RunSQL.noop,
        ),
        composite_tenant_foreign_key('scheduling_appointment', 'unidade_id', 'tenancy_unidade', 'scheduling_appointment_unidade_tenant_fk'),
        composite_tenant_foreign_key('scheduling_availabilityrule', 'unidade_id', 'tenancy_unidade', 'scheduling_availabilityrule_unidade_tenant_fk'),
        composite_tenant_foreign_key('scheduling_recurringbreak', 'unidade_id', 'tenancy_unidade', 'scheduling_recurringbreak_unidade_tenant_fk'),
        composite_tenant_foreign_key('scheduling_scheduleblock', 'unidade_id', 'tenancy_unidade', 'scheduling_scheduleblock_unidade_tenant_fk'),
        composite_tenant_foreign_key('scheduling_pacienteemespera', 'unidade_id', 'tenancy_unidade', 'scheduling_pacienteemespera_unidade_tenant_fk'),
    ]
