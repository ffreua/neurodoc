"""Unidades da clínica — a porta única (`docs/specs/2026-12-02-unidades.md`).

Toda leitura do **lugar** (endereço, telefone e e-mail que saem no papel e na
mensagem) passa por aqui, como toda escrita na trilha passa por
`record_audit_event`. Até a Entrega 1 eram oito
`ClinicProfile.objects.filter(...).first()` espalhados, e uma clínica com dois
endereços exigiria lembrar da unidade em cada um — o primeiro esquecido
imprimiria a receita com o endereço da outra.

A unidade de cada coisa segue uma cadeia, sempre a mesma: o que está gravado
nela; senão a da origem (o horário de um atendimento, o atendimento de um
documento); senão a **principal**. Com uma unidade só, toda cadeia termina na
principal — e o papel sai como sempre saiu.
"""
from django.db import IntegrityError, transaction

#: O nome com que a principal nasce. Só aparece quando a clínica tem duas ou
#: mais (com uma, nenhuma tela nem papel mostra unidade), e aí pode ser
#: renomeada.
NOME_DA_PRINCIPAL = 'Principal'


def principal(tenant_id):
    """A unidade principal da clínica — criada na hora se ainda faltar."""
    from .models import Unidade

    unidade = Unidade.objects.filter(tenant_id=tenant_id, principal=True).first()
    if unidade is not None:
        return unidade
    return garantir_principal(tenant_id)


def garantir_principal(tenant_id):
    """Cria a principal se a clínica não tem, copiando o lugar do perfil.

    Chamada por quem cria clínica (aceite do convite, `seed_demo`) e, como
    rede, por `principal()`: clínica criada por um caminho que não a chamou
    — um roteiro, um comando — ganha a sua na primeira leitura.

    Segura em corrida: duas requisições que chegam juntas a uma clínica
    recém-criada esbarram na restrição de uma principal por clínica, e a
    que perde lê a da que ganhou.
    """
    from .models import CAMPOS_DO_LUGAR, ClinicProfile, Unidade

    existente = Unidade.objects.filter(tenant_id=tenant_id, principal=True).first()
    if existente is not None:
        return existente
    perfil = ClinicProfile.objects.filter(tenant_id=tenant_id).first()
    valores = {campo: getattr(perfil, campo) or '' for campo in CAMPOS_DO_LUGAR} if perfil else {}
    try:
        with transaction.atomic():
            return Unidade.objects.create(
                tenant_id=tenant_id, nome=NOME_DA_PRINCIPAL, principal=True, **valores,
            )
    except IntegrityError:
        return Unidade.objects.get(tenant_id=tenant_id, principal=True)


def espelhar_perfil(perfil):
    """Copia o lugar do perfil da clínica para a unidade principal.

    É a escrita dupla da Entrega 1: a tela de identidade grava o perfil, o
    papel lê a unidade, e as duas não podem divergir. Só grava quando algo
    mudou.
    """
    from .models import CAMPOS_DO_LUGAR

    unidade = principal(perfil.tenant_id)
    mudou = [
        campo for campo in CAMPOS_DO_LUGAR
        if (getattr(unidade, campo) or '') != (getattr(perfil, campo) or '')
    ]
    if not mudou:
        return unidade
    for campo in mudou:
        setattr(unidade, campo, getattr(perfil, campo) or '')
    unidade.save(update_fields=[*mudou, 'updated_at'])
    return unidade


def ativas(tenant_id):
    from .models import Unidade

    return Unidade.objects.filter(tenant_id=tenant_id, ativa=True)


def tem_varias(tenant_id):
    """Se a clínica tem mais de uma unidade ativa — é o que acende seletor e nome."""
    return ativas(tenant_id).count() > 1


def carimbar(instancia, kwargs, unidade_id=None):
    """Grava a unidade numa linha que vai ao banco sem ela (o `save()` chama).

    O caminho explícito é o certo — quem marca o horário sabe a unidade da
    célula —, e este é a rede, como o nome do paciente normalizado no
    `save()`: quem criar a linha por um caminho novo não precisa lembrar.
    `bulk_create` não passa por `save()`, e por isso a coluna só fica
    obrigatória na Entrega 4, depois de a contagem de nulos zerar nas duas
    instalações.
    """
    if instancia.unidade_id is not None:
        return
    instancia.unidade_id = unidade_id or principal(instancia.tenant_id).id
    campos = kwargs.get('update_fields')
    if campos is not None:
        kwargs['update_fields'] = [*campos, 'unidade']


def _relida(unidade_id):
    """A unidade lida do banco agora — e não a guardada no objeto.

    O papel e a mensagem liam o `ClinicProfile` do banco a cada vez; a
    unidade em cache no horário (`appointment.unidade`) ficaria com o
    endereço de quando o objeto foi carregado. Mesmo número de consultas
    que antes, e o mesmo comportamento (`check_aviso_de_horario` muda o
    endereço no meio e confere a mensagem seguinte).
    """
    from .models import Unidade

    return Unidade.objects.filter(id=unidade_id).first()


def do_horario(appointment):
    """A unidade onde o horário acontece."""
    unidade = _relida(appointment.unidade_id) if appointment.unidade_id else None
    return unidade or principal(appointment.tenant_id)


def id_do_horario(appointment_id):
    from scheduling.models import Appointment

    return Appointment.objects.filter(id=appointment_id).values_list('unidade_id', flat=True).first()


def id_do_atendimento(encounter_id):
    """A unidade de um atendimento: a dele, senão a do horário a que ele pende."""
    from clinical.models import Encounter

    linha = (
        Encounter.objects.filter(id=encounter_id)
        .values_list('unidade_id', 'appointment__unidade_id').first()
    )
    if linha is None:
        return None
    return linha[0] or linha[1]


def do_documento(document):
    """A unidade cujo endereço sai no papel do documento."""
    unidade_id = document.unidade_id
    if unidade_id is None and document.encounter_id:
        unidade_id = id_do_atendimento(document.encounter_id)
    unidade = _relida(unidade_id) if unidade_id else None
    return unidade or principal(document.tenant_id)
