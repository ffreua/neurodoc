"""Unidade na agenda de exame (Entrega 1 de `docs/specs/2026-12-02-unidades.md`):
o equipamento está na principal até alguém dizer outra coisa.
"""

import django.db.models.deletion
from django.db import migrations, models

from base.db import composite_tenant_foreign_key


class Migration(migrations.Migration):

    dependencies = [
        ('agenda_exames', '0001_initial'),
        ('tenancy', '0026_unidade_principal'),
    ]

    operations = [
        migrations.AddField(
            model_name='recurso',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.RunSQL(
            'UPDATE agenda_exames_recurso x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL',
            migrations.RunSQL.noop,
        ),
        composite_tenant_foreign_key('agenda_exames_recurso', 'unidade_id', 'tenancy_unidade', 'agenda_exames_recurso_unidade_tenant_fk'),
    ]
