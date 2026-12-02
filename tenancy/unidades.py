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
from django.db import IntegrityError, models, transaction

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


# ---------------------------------------------------------------- Entrega 2
#
# Cadastro, unidade atual e o nome que vai ao paciente. Toda escrita passa
# por aqui e vai à trilha (`record_audit_event`) só com ids e nomes de
# campo: a trilha guarda o que mudou, não o valor.

class UnidadeRecusada(Exception):
    """Recusa do cadastro de unidades, em português e com o caminho."""


#: A chave da unidade atual na sessão. Não é fronteira de acesso (D2): é o
#: lugar que a pessoa vê primeiro — e por isso a troca de clínica a apaga.
CHAVE_DA_SESSAO = 'unidade_id'


def ordenadas(tenant_id, incluir_arquivadas=False):
    from .models import Unidade

    consulta = Unidade.objects.filter(tenant_id=tenant_id)
    if not incluir_arquivadas:
        consulta = consulta.filter(ativa=True)
    return list(consulta.order_by('-principal', 'ordem', 'nome'))


def da_clinica(tenant_id, unidade_id, incluir_arquivadas=False):
    """A unidade desta clínica com este id, ou `None` — nunca a de outra."""
    import uuid

    from .models import Unidade

    try:
        uuid.UUID(str(unidade_id))
    except (TypeError, ValueError):
        return None
    consulta = Unidade.objects.filter(tenant_id=tenant_id, id=unidade_id)
    if not incluir_arquivadas:
        consulta = consulta.filter(ativa=True)
    return consulta.first()


def ids_de_atuacao(membership_id):
    """As unidades ativas em que o vínculo atua; lista vazia é "em todas"."""
    from .models import AtuacaoNaUnidade

    return list(
        AtuacaoNaUnidade.objects.filter(membership_id=membership_id, unidade__ativa=True)
        .values_list('unidade_id', flat=True)
    )


def atual(request, unidades_ativas=None):
    """A unidade em que a pessoa está agora — guardada na requisição.

    Com uma unidade só, é ela. Com várias: a escolhida no seletor do
    cabeçalho, se ainda for desta clínica e estiver ativa; senão a única em
    que a pessoa atua; senão a principal. Um id forjado na sessão, de outra
    clínica ou arquivado, é ignorado e cai no padrão.
    """
    guardada = getattr(request, '_unidade_atual', None)
    if guardada is not None:
        return guardada
    contexto = request.access_context
    unidades = unidades_ativas if unidades_ativas is not None else ordenadas(contexto.tenant_id)
    escolhida = None
    if len(unidades) > 1:
        sid = request.session.get(CHAVE_DA_SESSAO)
        escolhida = next((u for u in unidades if str(u.id) == str(sid)), None)
        if escolhida is None:
            minhas = ids_de_atuacao(contexto.membership_id)
            if len(minhas) == 1:
                escolhida = next((u for u in unidades if u.id == minhas[0]), None)
    if escolhida is None:
        escolhida = unidades[0] if unidades else principal(contexto.tenant_id)
    request._unidade_atual = escolhida
    return escolhida


def definir_atual(request, unidade_id):
    unidade = da_clinica(request.access_context.tenant_id, unidade_id)
    if unidade is None:
        return None
    request.session[CHAVE_DA_SESSAO] = str(unidade.id)
    request._unidade_atual = unidade
    return unidade


def nome_para_paciente(tenant, unidade=None, limite=None):
    """O nome que o paciente lê: "Clínica — Unidade" com duas ou mais (D6).

    Com uma unidade só, o nome da clínica, como sempre foi. O corte
    (`limite`) é o de cada canal — 24 no SMS, 40 na confirmação, 60 no
    WhatsApp —, e como a unidade vem no fim, é ela que o corte come primeiro:
    o nome da clínica é o que está na porta.
    """
    clinica = tenant.trade_name or tenant.legal_name or 'Clínica'
    nome = clinica
    if unidade is not None and tem_varias(tenant.id):
        nome = f'{clinica} — {unidade.nome}'
    return nome[:limite] if limite else nome


def _trilha(context, acao, unidade, **dados):
    from audit.services import record_audit_event

    record_audit_event(
        context.user_id, context.tenant_id, acao,
        object_type='unidade', object_id=unidade.id, outcome='success',
        integrity_metadata=dados or None,
    )


def _espelhar_no_perfil(unidade):
    """A principal editada pela tela de Unidades volta ao perfil da clínica.

    O outro sentido da escrita dupla: enquanto o perfil guardar o endereço
    (até a Entrega 4), ele é o que o código anterior imprimiria num rollback
    — e tem de ser o da principal.
    """
    from .models import CAMPOS_DO_LUGAR, ClinicProfile

    perfil, _ = ClinicProfile.objects.get_or_create(tenant_id=unidade.tenant_id)
    mudou = [c for c in CAMPOS_DO_LUGAR if (getattr(perfil, c) or '') != (getattr(unidade, c) or '')]
    if not mudou:
        return
    for campo in mudou:
        setattr(perfil, campo, getattr(unidade, campo) or '')
    # `update_fields` com campos do lugar faz o `save()` do perfil copiar de
    # volta para a principal — que já está igual, e por isso não grava nada.
    perfil.save(update_fields=[*mudou, 'updated_at'])


@transaction.atomic
def criar(context, dados):
    from .limits import assert_can_add_unidade
    from .models import Unidade

    assert_can_add_unidade(context.tenant_id)
    unidade = Unidade(tenant_id=context.tenant_id, **dados)
    unidade.full_clean()
    unidade.save()
    _trilha(context, 'tenancy.unidade_criada', unidade)
    return unidade


@transaction.atomic
def editar(context, unidade, dados):
    mudou = []
    for campo, valor in dados.items():
        if getattr(unidade, campo) != valor:
            setattr(unidade, campo, valor)
            mudou.append(campo)
    if not mudou:
        return unidade
    unidade.full_clean()
    unidade.save()
    if unidade.principal:
        _espelhar_no_perfil(unidade)
    _trilha(context, 'tenancy.unidade_alterada', unidade, campos=sorted(mudou))
    return unidade


@transaction.atomic
def tornar_principal(context, unidade):
    from .models import Unidade

    if unidade.principal:
        return unidade
    if not unidade.ativa:
        raise UnidadeRecusada('Reative a unidade antes de torná-la a principal.')
    anterior = Unidade.objects.select_for_update().get(tenant_id=context.tenant_id, principal=True)
    anterior.principal = False
    anterior.save(update_fields=['principal', 'updated_at'])
    unidade.principal = True
    unidade.save(update_fields=['principal', 'updated_at'])
    _espelhar_no_perfil(unidade)
    _trilha(context, 'tenancy.unidade_principal_trocada', unidade, anterior=str(anterior.id))
    return unidade


def pendencias_para_arquivar(unidade):
    """O que impede arquivar: horário futuro, grade vigente, agenda de exame ativa."""
    from django.utils import timezone

    from agenda_exames.models import Recurso
    from scheduling.models import OCCUPYING_STATUSES, Appointment, AvailabilityRule

    hoje = timezone.localdate()
    motivos = []
    futuros = Appointment.objects.filter(
        unidade=unidade, status__in=list(OCCUPYING_STATUSES), starts_at__gte=timezone.now(),
    ).count()
    if futuros:
        motivos.append(f'{futuros} horário(s) marcado(s) daqui para a frente — remarque-os para outra unidade')
    regras = AvailabilityRule.objects.filter(unidade=unidade).filter(
        models.Q(ends_on__isnull=True) | models.Q(ends_on__gte=hoje),
    ).count()
    if regras:
        motivos.append(f'{regras} regra(s) de horário em vigor — encerre-as em Configurar horários')
    recursos = Recurso.objects.filter(unidade=unidade, ativo=True).count()
    if recursos:
        motivos.append(f'{recursos} agenda(s) de exame ativa(s) — mude-as de unidade ou desative-as')
    return motivos


@transaction.atomic
def arquivar(context, unidade):
    if unidade.principal:
        raise UnidadeRecusada(
            'A unidade principal não se arquiva. Torne outra unidade a principal antes.'
        )
    if not unidade.ativa:
        return unidade
    motivos = pendencias_para_arquivar(unidade)
    if motivos:
        raise UnidadeRecusada('Esta unidade ainda tem ' + '; '.join(motivos) + '.')
    from .models import AtuacaoNaUnidade

    # A atuação na unidade arquivada sai junto: sem isso, o médico que atuava
    # só nela não apareceria na agenda de unidade nenhuma — e passa a atuar
    # em todas, que é o estado de quem nunca foi restrito.
    AtuacaoNaUnidade.objects.filter(unidade=unidade).delete()
    unidade.ativa = False
    unidade.save(update_fields=['ativa', 'updated_at'])
    _trilha(context, 'tenancy.unidade_arquivada', unidade)
    return unidade


@transaction.atomic
def reativar(context, unidade):
    from .limits import assert_can_add_unidade

    if unidade.ativa:
        return unidade
    assert_can_add_unidade(context.tenant_id)
    unidade.ativa = True
    unidade.save(update_fields=['ativa', 'updated_at'])
    _trilha(context, 'tenancy.unidade_reativada', unidade)
    return unidade


@transaction.atomic
def definir_atuacao(context, membership, unidade_ids):
    """Grava em quais unidades o vínculo atua. Nenhuma, ou todas, é "em todas"."""
    from audit.services import record_audit_event

    from .models import AtuacaoNaUnidade

    validas = {u.id for u in ordenadas(context.tenant_id)}
    pedidas = set()
    for valor in unidade_ids:
        unidade = da_clinica(context.tenant_id, valor)
        if unidade is None:
            raise UnidadeRecusada('Unidade desconhecida nesta clínica.')
        pedidas.add(unidade.id)
    if pedidas == validas:
        # Marcar todas é o mesmo que não restringir — e gravar vazio mantém a
        # pessoa também na unidade que nascer depois.
        pedidas = set()
    atuais = set(
        AtuacaoNaUnidade.objects.filter(membership=membership).values_list('unidade_id', flat=True)
    )
    if atuais == pedidas:
        return
    AtuacaoNaUnidade.objects.filter(membership=membership).exclude(unidade_id__in=pedidas).delete()
    for unidade_id in pedidas - atuais:
        AtuacaoNaUnidade.objects.create(
            tenant_id=context.tenant_id, membership=membership, unidade_id=unidade_id,
        )
    record_audit_event(
        context.user_id, context.tenant_id, 'tenancy.atuacao_definida',
        object_type='membership', object_id=membership.id, outcome='success',
        integrity_metadata={'unidades': len(pedidas)},
    )
