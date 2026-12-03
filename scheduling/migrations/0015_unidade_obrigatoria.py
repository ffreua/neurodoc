"""A unidade passa a ser obrigatória no banco (Entrega 4 de
`docs/specs/2026-12-02-unidades.md`, regra E4-1): o horário e a grade de horários.

Nasceu anulável na Entrega 1 — coluna obrigatória na mesma versão que a cria
quebraria a réplica antiga do `app` durante o deploy — e esperou uma versão
inteira no ar com todo escritor gravando-a pelo carimbo do `save()`.

O preenchimento vem antes de exigir, e é a rede, não o caminho: a contagem de
nulos das duas instalações é conferida antes de publicar. Clínica sem
principal (nenhuma deveria haver) ganha a sua aqui, como `garantir_principal`
faria. `SET CONSTRAINTS ALL IMMEDIATE` dispara já as chaves estrangeiras
adiadas do `UPDATE`: sem ele, o `ALTER TABLE` seguinte, na mesma transação,
recusa com "pending trigger events".
"""

import django.db.models.deletion
from django.db import migrations, models

TABELAS = ['scheduling_appointment', 'scheduling_availabilityrule']


def preencher(apps, schema_editor):
    Unidade = apps.get_model('tenancy', 'Unidade')
    with schema_editor.connection.cursor() as cursor:
        for tabela in TABELAS:
            cursor.execute(
                f'SELECT DISTINCT tenant_id FROM {tabela} x WHERE x.unidade_id IS NULL AND NOT EXISTS '
                f'(SELECT 1 FROM tenancy_unidade u WHERE u.tenant_id = x.tenant_id AND u.principal)'
            )
            for (tenant_id,) in cursor.fetchall():
                Unidade.objects.get_or_create(tenant_id=tenant_id, principal=True, defaults={'nome': 'Principal'})
            cursor.execute(
                f'UPDATE {tabela} x SET unidade_id = u.id FROM tenancy_unidade u '
                f'WHERE u.tenant_id = x.tenant_id AND u.principal AND x.unidade_id IS NULL'
            )
        cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')


class Migration(migrations.Migration):

    dependencies = [
        ('scheduling', '0014_unidade'),
        ('tenancy', '0027_unidade_atuacao_e_limite'),
    ]

    operations = [
        migrations.RunPython(preencher, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='appointment',
            name='unidade',
            field=models.ForeignKey(blank=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        migrations.AlterField(
            model_name='availabilityrule',
            name='unidade',
            field=models.ForeignKey(blank=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
    ]
