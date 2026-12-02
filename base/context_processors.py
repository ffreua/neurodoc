"""Context shared by the Duralux application shell.

Everything here is derived from ``request.access_context`` and therefore
scoped to the tenant of the current request; nothing is cached across
requests. Outside ``/app/`` the processor returns the empty shell so
public pages (landing, authentication, document access) render without a
sidebar.
"""
from django.db.models import F
from django.urls import Resolver404, resolve

from tenancy.contract import CONTRATADO

from .content import INSTAGRAM
from .paginas_seo import AREAS as PAGINAS_AREAS, RECURSOS as PAGINAS_RECURSOS
from tenancy.permissions import Capability

from . import pwa
from .version import VERSION

#: Todas as capacidades declaradas, para o dicionário do template trazer
#: também as negadas — uma chave ausente e uma chave `False` se comportam
#: igual no template, mas a lista completa é o que permite conferir a
#: cobertura sem abrir o código.
_ALL_CAPABILITIES = frozenset(
    value for name, value in vars(Capability).items()
    if not name.startswith('_') and isinstance(value, str)
)


def _section(request):
    match = getattr(request, 'resolver_match', None)
    if match is None:
        # Context processors run before the view for some error paths.
        try:
            match = resolve(request.path_info)
        except Resolver404:
            return ''
    return match.namespace or ''


def _view_name(request):
    """Nome da rota atual, para o menu distinguir irmãos do mesmo app.

    `documents` responde tanto pela assinatura quanto pela fila do portal;
    sem isto, abrir a fila acende o item errado no menu lateral.
    """
    match = getattr(request, 'resolver_match', None)
    return getattr(match, 'url_name', '') or ''


def _degustacao(tenant, context):
    from django.utils import timezone

    from tenancy import degustacao
    from tenancy.plans import plan_label

    if not tenant.degustacao_ate:
        return None
    base = {
        'plano': plan_label(degustacao.PLANO_DEGUSTADO),
        'depois': plan_label(degustacao.PLANO_DEPOIS),
        'ultimo_dia': degustacao.ultimo_dia(tenant),
    }
    if degustacao.em_andamento(tenant):
        return {
            **base, 'em_andamento': True,
            'dias': degustacao.dias_restantes(tenant),
            'ia_restante': max(degustacao.TETO_IA - degustacao.uso_de_ia(tenant), 0),
            'sms_restante': max(degustacao.TETO_SMS - tenant.degustacao_sms, 0),
        }
    encerrada = tenant.degustacao_encerrada_em
    if (encerrada and context.can(Capability.MANAGE_ORGANIZATION)
            and timezone.now() - encerrada < timezone.timedelta(days=30)):
        return {**base, 'em_andamento': False, 'retirados': len(tenant.degustacao_retirados or [])}
    return None


def _initials(user):
    parts = [p for p in (user.first_name, user.last_name) if p]
    if parts:
        return ''.join(p[0] for p in parts[:2]).upper()
    return (user.email or '?')[0].upper()


def shell(request):
    user = getattr(request, 'user', None)
    context = getattr(request, 'access_context', None)
    data = {
        # A versao do produto, em toda tela. Constante de modulo, sem
        # consulta: o rodape do aplicativo e o da pagina publica mostram a
        # mesma, e quem abre um chamado de suporte tem o numero a vista sem
        # precisar procurar.
        'nd_versao': VERSION,
        # Quem mantém a plataforma, no rodapé público: razão social e CNPJ
        # lidos do contrato de adesão, que é onde a empresa é qualificada —
        # um segundo texto escrito à mão divergiria dele no primeiro ajuste.
        'nd_mantenedora': CONTRATADO,
        'nd_instagram': INSTAGRAM,
        # As páginas de entrada da busca, para o rodapé público. Listas de
        # módulo, sem consulta: este processador roda em toda requisição.
        'nd_paginas_areas': PAGINAS_AREAS,
        'nd_paginas_recursos': PAGINAS_RECURSOS,
        'nd_section': _section(request),
        'nd_view': _view_name(request),
        'nd_portal_requests': 0,
        'nd_portal_visible': False,
        'nd_sncr_ativo': False,
        'nd_tenant': None,
        'nd_clinic_has_logo': False,
        'nd_roles': [],
        'nd_unread_notifications': 0,
        'nd_unread_messages': 0,
        'nd_recent_notifications': (),
        'nd_user_initials': _initials(user) if user is not None and user.is_authenticated else '',
        'nd_can': {},
        'nd_sem_medico': False,
        'nd_segundo_fator_prazo': None,
        'nd_degustacao': None,
        'nd_vigencia': None,
        # O aplicativo instalado (`base/pwa.py`): a página se oferece como o
        # app da equipe (manifesto e worker) fora das telas do paciente.
        'nd_app_instalavel': pwa.instalavel(getattr(request, 'path', '') or ''),
        'nd_pwa_sw': pwa.worker_ligado(),
    }
    if context is None:
        return data

    from notifications.models import Notification
    from tenancy.models import Tenant

    mine = Notification.objects.filter(tenant_id=context.tenant_id, user_id=context.user_id)
    data['nd_tenant'] = Tenant.objects.filter(id=context.tenant_id).first()
    # Só se há logotipo: o menu decide entre a imagem da clínica e o escudo
    # genérico. `only` porque a linha do perfil traz endereço, aviso do
    # portal e mais — e isto roda em toda requisição de `/app/`.
    from tenancy.models import ClinicProfile

    data['nd_clinic_has_logo'] = ClinicProfile.objects.filter(
        tenant_id=context.tenant_id,
    ).exclude(logo_path='').exists()
    # As unidades (`docs/specs/2026-12-02-unidades.md`): a lista só vai à
    # tela quando há mais de uma — com uma, nenhum seletor nem rótulo de
    # unidade aparece (regra UN-01). A atual é a da sessão, validada.
    from tenancy import unidades as _unidades

    _ativas = _unidades.ordenadas(context.tenant_id)
    data['nd_unidades'] = _ativas if len(_ativas) > 1 else []
    data['nd_unidade_atual'] = (
        _unidades.atual(request, _ativas) if len(_ativas) > 1 else (_ativas[0] if _ativas else None)
    )
    data['nd_roles'] = sorted(context.permissions)
    # Dicionário, e não conjunto: `{% if nd_can.read_clinical %}` com um nome
    # errado dá falso e **esconde** o item, enquanto uma verificação escrita
    # ao contrário o mostraria a quem não pode abri-lo. Errar para o lado de
    # esconder é o único erro aceitável aqui.
    #
    # Isto governa o que aparece, não o que é permitido: quem decide são as
    # views (`tenancy.permissions`). Menu escondido sem view protegida é
    # decoração; view protegida sem menu escondido é um 404 na cara de quem
    # clicou. As duas coisas juntas é que fazem sentido.
    data['nd_can'] = {
        name: context.can(name) for name in context.capabilities | _ALL_CAPABILITIES
    }
    data['nd_unread_notifications'] = mine.filter(read_at__isnull=True).count()
    # Mensagens da equipe: uma soma sobre as poucas linhas de participação
    # deste usuário, e não uma contagem na tabela de mensagens — ver o
    # comentário de `ConversationMember.unread_count`. É o que acende a
    # badge do botão ao lado do sino já na primeira renderização, sem
    # esperar a sondagem do JavaScript.
    from teamchat.services import unread_total

    data['nd_unread_messages'] = unread_total(context.tenant_id, context.user_id)
    # Não lidas primeiro, como na central. O sino mostra cinco linhas: se
    # ordenar só por data, cinco avisos lidos hoje escondem o pendente de
    # ontem — que é justamente o que ainda precisa de alguém.
    data['nd_recent_notifications'] = list(
        mine.order_by(F('read_at').asc(nulls_first=True), '-created_at')[:5]
    )
    data.update(_portal_badge(context))
    # Clínica sem médico: o aviso fica no alto de toda tela de `/app/` até
    # alguém receber o papel. Para todos os vínculos, e não só para o
    # responsável — a secretária que procura o prontuário e não o encontra
    # precisa saber por quê, mesmo sem poder resolver. Uma consulta
    # `EXISTS` por requisição, sem cache: o aviso some na tela seguinte à
    # do cadastro do médico, que é quando quem cadastrou vai conferir.
    if data['nd_tenant'] is not None:
        from tenancy.limits import has_doctor

        data['nd_sem_medico'] = not has_doctor(data['nd_tenant'])
        # Degustação do Completo (`tenancy/degustacao.py`): a faixa diz quanto
        # falta e quanto resta de IA e SMS; depois do fim, por trinta dias,
        # lembra o responsável de que dá para contratar. Lido da linha que já
        # está na mão — nenhuma consulta para quem não veio da degustação.
        data['nd_degustacao'] = _degustacao(data['nd_tenant'], context)
        # Vigência do plano pago (1.47, `contratacao/vigencias.py`): a faixa
        # aparece trinta dias antes do fim, fica depois de vencido e por um
        # tempo depois da passagem ao Gratuito, só para o responsável — quem
        # renova. Uma consulta, e só para quem administra.
        if context.can(Capability.MANAGE_ORGANIZATION):
            from contratacao.vigencias import situacao

            estado = situacao(data['nd_tenant'])
            if estado and estado['faixa']:
                data['nd_vigencia'] = estado
    # Segundo fator obrigatório que ainda não chegou ao prazo: o aviso diz o
    # dia e leva à configuração (`accounts/mfa.py`).
    from accounts import mfa

    if mfa.segundo_fator_pendente(request.user, context.permissions):
        data['nd_segundo_fator_prazo'] = mfa.prazo_do_segundo_fator()
    # Numeração do SNCR: o item do menu existe só com a integração ligada
    # (`sncr.models.Configuracao.ativo`) e só para quem emite receita. Uma
    # linha só, lida para quem tem a capacidade.
    if context.can(Capability.ISSUE_DOCUMENT):
        from sncr.models import Configuracao

        data['nd_sncr_ativo'] = Configuracao.objects.filter(ativo=True).exists()
    # Faturamento TISS: mesma regra. A chave da instalação só é lida para
    # quem já tem a capacidade — que só existe com plano e liberação da
    # clínica (`tenancy.context`). As demais clínicas não pagam a consulta.
    if context.can(Capability.TISS_VIEW):
        from tiss.models import Configuracao as ConfiguracaoTiss

        data['nd_tiss_ativo'] = ConfiguracaoTiss.objects.filter(ativo=True).exists()
    return data


def _portal_badge(context):
    """Quantos pedidos do portal esperam revisão, e se o item aparece.

    O menu só existe para quem pode abrir prontuário, e só quando há o que
    ver: portal publicado, ou fila com pedido pendente. A segunda condição
    importa porque despublicar o portal não apaga o que já chegou — sem
    ela, os pedidos recebidos ficariam sem porta de entrada no dia em que a
    clínica desligasse o formulário.

    A contagem custa um `COUNT` com índice em (tenant, status) e só roda
    para quem tem a capacidade clínica.
    """
    if not context.can(Capability.READ_CLINICAL):
        return {'nd_portal_requests': 0, 'nd_portal_exams': 0, 'nd_portal_total': 0,
                'nd_portal_visible': False}

    from documents.models import DocumentRequest, DocumentRequestStatus, PortalExamUpload
    from tenancy.models import ClinicProfile

    abertos = DocumentRequest.objects.filter(
        tenant_id=context.tenant_id,
        status__in=[DocumentRequestStatus.RECEIVED, DocumentRequestStatus.IN_REVIEW],
    ).count()
    # Os exames que o paciente mandou e ninguém marcou como vistos
    # (2026-11-26): o contador que substituiu o aviso do sino. O mesmo
    # critério do alerta do prontuário, `portal_exames.pendentes`.
    exames = PortalExamUpload.objects.filter(
        tenant_id=context.tenant_id, acknowledged_at=None,
    ).count()
    visivel = abertos > 0 or exames > 0 or ClinicProfile.objects.filter(
        tenant_id=context.tenant_id, patient_portal_enabled=True,
    ).exists()
    return {'nd_portal_requests': abertos, 'nd_portal_exams': exames,
            'nd_portal_total': abertos + exames, 'nd_portal_visible': visivel}
