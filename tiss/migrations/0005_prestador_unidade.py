"""Unidade no prestador TISS (Entrega 1 de `docs/specs/2026-12-02-unidades.md`).
Nula = serve a qualquer unidade, que é o estado de todo prestador que já
existe — por isso nada é preenchido.
"""

import django.db.models.deletion
from django.db import migrations, models

from base.db import composite_tenant_foreign_key


class Migration(migrations.Migration):

    dependencies = [
        ('tenancy', '0026_unidade_principal'),
        ('tiss', '0004_guia_reserva_exame'),
    ]

    operations = [
        migrations.AddField(
            model_name='prestador',
            name='unidade',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='tenancy.unidade'),
        ),
        composite_tenant_foreign_key('tiss_prestador', 'unidade_id', 'tenancy_unidade', 'tiss_prestador_unidade_tenant_fk'),
    ]
