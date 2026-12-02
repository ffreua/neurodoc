"""Onde cada pessoa atua e o limite de unidades negociado (Entrega 2 de
`docs/specs/2026-12-02-unidades.md`).

Nada é preenchido: vínculo sem atuação atua em todas as unidades, e o
limite nulo cai no plano. As duas chaves compostas garantem que a atuação
liga vínculo e unidade da mesma clínica.
"""

import django.db.models.deletion
import uuid
from django.db import migrations, models

from base.db import composite_tenant_foreign_key


class Migration(migrations.Migration):

    dependencies = [
        ('tenancy', '0026_unidade_principal'),
    ]

    operations = [
        migrations.AddField(
            model_name='tenant',
            name='unidade_limit_override',
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='AtuacaoNaUnidade',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('row_version', models.BigIntegerField(default=1)),
                ('membership', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='atuacoes', to='tenancy.membership')),
                ('tenant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='tenancy.tenant')),
                ('unidade', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade')),
            ],
            options={
                'abstract': False,
                'constraints': [models.UniqueConstraint(fields=('tenant', 'id'), name='tenancy_atuacaonaunidade_tenant_id_uniq'), models.UniqueConstraint(fields=('membership', 'unidade'), name='tenancy_atuacao_uniq')],
            },
        ),
        composite_tenant_foreign_key('tenancy_atuacaonaunidade', 'membership_id', 'tenancy_membership', 'tenancy_atuacao_membership_tenant_fk'),
        composite_tenant_foreign_key('tenancy_atuacaonaunidade', 'unidade_id', 'tenancy_unidade', 'tenancy_atuacao_unidade_tenant_fk'),
    ]
