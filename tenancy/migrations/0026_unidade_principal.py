"""Uma unidade principal por clínica, com o lugar copiado da identidade.

Entrega 1 de `docs/specs/2026-12-02-unidades.md`. Toda clínica que existe
ganha a sua principal, chamada "Principal", com endereço, telefone e e-mail
**copiados** do `ClinicProfile` — ou vazios, se a clínica nunca abriu a
identidade. O perfil não é tocado: ele continua sendo o que a tela edita até
a Entrega 2, e é ele que garante o endereço certo se o código voltar à versão
anterior.

Repetível: clínica que já tem principal é pulada. A volta não apaga nada aqui
— desfazer a `0025` derruba a tabela inteira.
"""
from django.db import migrations

CAMPOS_DO_LUGAR = (
    'address_line', 'address_district', 'city', 'state', 'postal_code', 'phone', 'email',
)


def criar_principais(apps, schema_editor):
    Tenant = apps.get_model('tenancy', 'Tenant')
    ClinicProfile = apps.get_model('tenancy', 'ClinicProfile')
    Unidade = apps.get_model('tenancy', 'Unidade')

    perfis = {perfil.tenant_id: perfil for perfil in ClinicProfile.objects.all()}
    com_principal = set(Unidade.objects.filter(principal=True).values_list('tenant_id', flat=True))
    novas = []
    for tenant_id in Tenant.objects.values_list('id', flat=True):
        if tenant_id in com_principal:
            continue
        perfil = perfis.get(tenant_id)
        valores = {campo: (getattr(perfil, campo) or '') for campo in CAMPOS_DO_LUGAR} if perfil else {}
        novas.append(Unidade(tenant_id=tenant_id, nome='Principal', principal=True, **valores))
    Unidade.objects.bulk_create(novas)


class Migration(migrations.Migration):

    dependencies = [
        ('tenancy', '0025_unidade'),
    ]

    operations = [
        migrations.RunPython(criar_principais, migrations.RunPython.noop),
    ]
