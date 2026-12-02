"""Unidade no documento médico (Entrega 1 de `docs/specs/2026-12-02-unidades.md`):
a do atendimento, senão a principal. O PDF já emitido não muda — está
guardado; a coluna diz de onde ele saiu.
"""

import django.db.models.deletion
from django.db import migrations, models

from base.db import composite_tenant_foreign_key


class Migration(migrations.Migration):

    dependencies = [
        ('clinical', '0015_encounter_unidade'),
        ('documents', '0011_medicaldocument_lme'),
        ('tenancy', '0026_unidade_principal'),
    ]

    operations = [
        migrations.AddField(
            model_name='medicaldocument',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.RunSQL(
            'UPDATE documents_medicaldocument x SET unidade_id = e.unidade_id FROM clinical_encounter e WHERE e.id = x.encounter_id AND x.unidade_id IS NULL AND e.unidade_id IS NOT NULL',
            migrations.RunSQL.noop,
        ),
        migrations.RunSQL(
            'UPDATE documents_medicaldocument x SET unidade_id = u.id FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL',
            migrations.RunSQL.noop,
        ),
        composite_tenant_foreign_key('documents_medicaldocument', 'unidade_id', 'tenancy_unidade', 'documents_medicaldocument_unidade_tenant_fk'),
    ]
