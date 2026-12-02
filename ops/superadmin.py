"""Console do superadministrador da instalação.

Quem opera o servidor precisa responder a perguntas que nenhuma tela da
clínica responde: quantas organizações existem, quem tem conta, se a fila
está andando, se o banco responde, e — a mais importante — quem fez o quê
no sistema inteiro.

**Só leitura, e nunca conteúdo clínico.**

Esta é a decisão que governa o arquivo. A tentação óbvia seria dar ao
superadministrador uma visão de tudo, prontuário incluído; e um sistema em
que o sigilo médico depende da disciplina de quem hospeda o servidor não é
um sistema com sigilo médico. Auditar é saber *quem fez o quê*, não ler o
que foi escrito — e `AuditEvent` foi desenhado exatamente assim: guarda
ação, ator, organização, objeto e desfecho, e nunca texto de prontuário.

Por isso a trilha aqui mostra `documents.medicaldocument_created` com o
identificador do documento, e não a receita. Para ler o prontuário de um
paciente continua sendo preciso ter vínculo clínico naquela clínica, o que
aparece na própria trilha.

**As escritas, e so estas.** Em setembro/2026 eram duas, e este paragrafo
dizia "duas, e so duas" ate 2026-10-18, quando ja eram seis:

- comerciais: emitir e revogar convite de plataforma
  (`InvitationsView`, `InvitationRevokeView`), mudar o plano
  (`TenantPlanView`) e suspender, encerrar ou reativar a organizacao
  (`TenantStatusView`);
- de operacao (Operacao, em `/instalacao/operacao/`): o provedor de IA
  padrao (`InstallationAIView`), a lista de enderecos de IA liberados
  (`AIAllowlistView`) e o ensaio da coleta de arquivos
  (`GarbageCollectionView`).

Todas sao atos sobre a instalacao, nao sobre pacientes, e nao existem em
nenhuma outra tela. Todas gravam `AuditEvent`. Exigem motivo escrito a
troca de plano, a mudanca de estado e a autorizacao de apagar arquivos -
as tres que alguem vai precisar explicar meses depois.

O resto do que exige escrita - criar usuario, mudar senha, corrigir dado -
continua no admin tecnico do Django (`/admin/`), que ja registra cada
alteracao em `LogEntry`. Este console nao duplica aquilo; ele aponta para
la. E nenhuma destas escritas toca em prontuario, que e a linha que o
arquivo inteiro protege. Escrita nova aqui entra nesta lista.

Acesso: `is_superuser` **e** MFA verificada, a mesma exigência dos painéis
técnicos (`base.middleware.TechnicalPanelMFAMiddleware`). Um console que
lê a trilha de auditoria da instalação inteira atrás de senha só seria uma
credencial roubada de distância do histórico de todas as clínicas.
"""
import hashlib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import connection
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from base.version import version_display

PAGE_SIZE = 100

#: Quantos nomes de organizacao o aviso de "sem contrato" imprime antes de
#: virar um numero. Doze cabe em duas linhas; acima disso o aviso deixa de
#: ser aviso e vira lista.
NOMES_VISIVEIS = 12


class SuperAdminView(LoginRequiredMixin, View):
    """Base: superusuário com MFA verificada, ou 404.

    404 e não 403 pela razão já adotada no resto do sistema: quem não pode
    entrar não precisa saber que a tela existe.

    A verificação é feita aqui e não confiada ao middleware dos painéis
    técnicos, que só cobre os prefixos `/admin/dj-*`. Uma tela nova sob
    outro caminho nasceria desprotegida.
    """

    def dispatch(self, request, *args, **kwargs):
        user = request.user
        if not (user.is_authenticated and user.is_active
                and user.is_superuser and user.is_verified()):
            raise Http404
        return super().dispatch(request, *args, **kwargs)


def _nav(active):
    return {'nav_active': active}


#: Quanto tempo o código do login vale para as ações graves do console.
#: O login aceita o segundo fator por 8 horas, e era só isso que separava
#: uma sessão esquecida aberta de encerrar uma clínica ou autorizar o
#: apagamento de arquivo clínico (revisão de 2026-11-02, S6). Dez minutos é
#: o mesmo prazo da área TISS (requisito 83 do A9).
RECONFIRMACAO_GRAVE_SEGUNDOS = 600


def _pede_codigo_de_novo(request, volta):
    """Redireciona à reconfirmação se o código não é recente; senão, None.

    Só na direção que destrói ou expõe: encerrar e suspender clínica,
    autorizar o apagamento, ligar o SNCR e o TISS. Desligar continua um
    clique — freio que pede código chega tarde.
    """
    from accounts import mfa
    from django.urls import reverse

    if mfa.mfa_verified_recently(request, max_age_seconds=RECONFIRMACAO_GRAVE_SEGUNDOS):
        return None
    messages.info(request, 'Ação grave: confirme o código do aplicativo e repita a ação.')
    return mfa.redirect_to_mfa_confirm(request, destino=reverse(volta))


# ------------------------------------------------------------------ visão geral

def _avisos_de_seguranca():
    """O que está frouxo nesta instalação, dito onde alguém vai ler.

    Todos estes são estados legítimos em algum momento da vida de uma
    instalação — e nenhum deles deveria durar. `SECURE_HSTS_SECONDS`
    começa em `0` de propósito, porque o navegador **guarda** a instrução
    e ligá-la antes de o HTTPS funcionar deixa o site inalcançável para
    quem já visitou, sem desfazer pelo servidor. O problema não é o valor
    inicial: é que nada nunca lembra de trocá-lo, e uma instalação segue
    anos sem HSTS porque o dia de ligar não chegou na lista de ninguém.

    Só aparece o que está errado. Uma tela que lista vinte itens verdes e
    um vermelho é uma tela em que ninguém vê o vermelho.
    """
    avisos = []
    https = str(settings.PUBLIC_BASE_URL or '').startswith('https://')

    if settings.DEBUG:
        avisos.append({
            'titulo': 'Modo de depuração ligado',
            'texto': (
                'Com DEBUG=True qualquer erro mostra a configuração e trechos do '
                'código a quem provocou o erro. Nunca em produção.'
            ),
            'acao': 'DEBUG=False no .env, e publique de novo.',
            'grave': True,
        })

    # Sem HTTPS a instrução não se aplica: é o ambiente local, onde o
    # valor 0 é o certo e o aviso seria ruído permanente.
    if https and not settings.SECURE_HSTS_SECONDS:
        avisos.append({
            'titulo': 'HSTS desligado',
            'texto': (
                'O site responde em HTTPS, mas não manda o navegador exigir HTTPS nas '
                'próximas visitas. Quem digitar o endereço sem "https://" numa rede '
                'hostil pode ser levado a uma cópia em HTTP sem perceber.'
            ),
            'acao': (
                'Depois de confirmar que o cadeado aparece sem aviso: '
                'SECURE_HSTS_SECONDS=31536000 no .env e publique de novo. '
                'O navegador guarda a instrução — ligue só quando o HTTPS estiver '
                'comprovadamente funcionando, porque voltar atrás não depende de nós.'
            ),
            'grave': False,
        })
    elif https and settings.SECURE_HSTS_SECONDS and not settings.SECURE_HSTS_INCLUDE_SUBDOMAINS:
        # O texto dizia "a instalacao usa subdominio por clinica como alias".
        # Nao usa: a clinica vem de `request.session['tenant_id']`, e nenhuma
        # linha le o hostname. A infraestrutura foi preparada para isso -- DNS
        # curinga, certificado curinga, `ALLOWED_HOSTS` com `.dominio` --, mas
        # e plano, nao realidade.
        #
        # Corrigido em 2026-10-02 porque a conclusao estava certa pelo motivo
        # errado, e motivo errado em painel de operacao custa caro: nesta mesma
        # sessao uma afirmacao falsa sobre a rede, no `CLAUDE.md`, levou a um
        # diagnostico errado. O risco real e outro, e e maior: com DNS curinga
        # **todo** subdominio possivel ja responde, entao
        # `http://qualquer-coisa.dominio` e um alvo de downgrade hoje.
        avisos.append({
            'titulo': 'HSTS não cobre os subdomínios',
            'texto': (
                'O domínio principal exige HTTPS; um subdomínio, não. Se o DNS tiver '
                'curinga, qualquer nome inventado responde — e a primeira visita a '
                '"http://algo.seu-dominio" vai em texto claro, onde dá para engolir o '
                'redirecionamento e servir uma cópia.'
            ),
            'acao': (
                'Confira que o certificado cobre os subdomínios (um curinga "*.dominio" '
                'cobre UM nível, não dois) e que nenhum serviço em subdomínio depende de '
                'HTTP. Então SECURE_HSTS_INCLUDE_SUBDOMAINS=True e publique. '
                'Vale a mesma regra do HSTS: o navegador guarda, e voltar atrás não '
                'depende de nós.'
            ),
            'grave': False,
        })

    if not settings.SECRETS_MASTER_KEY:
        avisos.append({
            'titulo': 'Chave-mestra de segredos ausente',
            'texto': (
                'Sem ela a clínica não consegue guardar as próprias credenciais de '
                'e-mail e SMS — o campo aceita, e o envio falha depois.'
            ),
            'acao': 'Grave o secret NEURODOC_SECRETS_MASTER_KEY e publique de novo.',
            'grave': True,
        })

    return avisos


def _database_facts():
    """Versão do Postgres e tamanho do banco.

    Uma consulta, e não `pg_stat_*` inteiro: o que se quer saber ao abrir a
    página é se o banco responde e quanto ele já ocupa. O resto está no
    painel técnico.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT version(), pg_database_size(current_database())')
            version, size = cursor.fetchone()
        return {
            'ok': True,
            'version': version.split(' on ')[0],
            'size_mb': round(size / (1024 * 1024), 1),
        }
    except Exception as exc:                                # noqa: BLE001
        # Falha de banco não pode derrubar a página que existe para
        # diagnosticar falha de banco.
        return {'ok': False, 'error': str(exc)[:200]}


def _broker_facts():
    from ops import runtime

    return {
        'redis': _probe(runtime.redis_ready),
        'broker': _probe(runtime.broker_ready),
    }


def _probe(check):
    try:
        return {'ok': bool(check())}
    except Exception as exc:                                # noqa: BLE001
        return {'ok': False, 'error': str(exc)[:200]}


def _celery_facts():
    """Filas e tarefas periódicas, pelo que o Celery reporta.

    Tolerante a worker fora do ar de propósito: a página serve para
    descobrir que ele está fora, e uma exceção aqui daria 500 justamente
    no momento em que a informação é necessária.
    """
    try:
        from core.celery import app as celery_app

        inspector = celery_app.control.inspect(timeout=1.5)
        active = inspector.active() or {}
        scheduled = inspector.scheduled() or {}
        registered = inspector.registered() or {}
        return {
            'ok': bool(active or registered),
            'workers': sorted(set(active) | set(registered)),
            'active': sum(len(v) for v in active.values()),
            'scheduled': sum(len(v) for v in scheduled.values()),
        }
    except Exception as exc:                                # noqa: BLE001
        return {'ok': False, 'error': str(exc)[:200]}


class OverviewView(SuperAdminView):
    def get(self, request):
        from accounts.models import User
        from audit.models import AuditEvent
        from documents.models import MedicalDocument
        from patients.models import Patient
        from tenancy.models import Membership, MembershipStatus, Tenant

        agora = timezone.now()
        dia = agora - timezone.timedelta(days=1)
        context = _nav('overview')
        context.update({
            'release_id': settings.RELEASE_ID,
            # Dois numeros, e nao um: o SHA diz qual codigo roda, a versao
            # diz que produto e. Quem opera precisa do primeiro para achar
            # o commit; quem atende um chamado precisa do segundo para
            # saber do que a clinica esta falando.
            'versao': version_display(),
            'debug': settings.DEBUG,
            'public_base_url': settings.PUBLIC_BASE_URL,
            # As chaves não aparecem — só se estão configuradas. Um console
            # que exibisse credencial transformaria a sessão do
            # superadministrador na chave-mestra de todas as integrações.
            'flags': [
                ('E-mail (instalação)', settings.EMAIL_ENABLED),
                ('SMS (instalação)', settings.SMS_ENABLED),
                ('IA (instalação)', settings.AI_ENABLED),
                ('Chave-mestra de segredos', bool(settings.SECRETS_MASTER_KEY)),
                # O estado do HSTS ao lado dos outros interruptores, e nao
                # so no aviso: quem vem conferir a instalacao procura a
                # linha, e um aviso que sumiu depois de resolvido nao
                # responde "esta ligado?".
                ('HSTS (HTTPS obrigatório no navegador)', bool(settings.SECURE_HSTS_SECONDS)),
            ],
            'database': _database_facts(),
            'celery': _celery_facts(),
            'counts': {
                'tenants': Tenant.objects.count(),
                'users': User.objects.count(),
                'memberships': Membership.objects.filter(status=MembershipStatus.ACTIVE).count(),
                'patients': Patient.objects.count(),
                'documents': MedicalDocument.objects.count(),
                'audit_day': AuditEvent.objects.filter(created_at__gte=dia).count(),
                'audit_denied_day': AuditEvent.objects.filter(
                    created_at__gte=dia, outcome='denied',
                ).count(),
            },
            'docs_enabled': settings.NEURODOC_DOCS_ENABLED,
            'avisos': _avisos_de_seguranca(),
        })
        context.update(_broker_facts())
        return render(request, 'ops/superadmin/overview.html', context)


# ---------------------------------------------------------------- organizações

class TenantsView(SuperAdminView):
    """As organizacoes da instalacao, com uso contra limite do plano.

    O uso ao lado do limite e o que torna a troca de plano uma decisao em
    vez de um palpite: rebaixar uma clinica para um teto abaixo do que ela
    ja usa e legitimo - nada some, ela so para de crescer -, mas e preciso
    **ver** que e isso que vai acontecer antes de confirmar.
    """

    def get(self, request):
        from tenancy import limits
        from tenancy.models import MembershipStatus, Tenant, TenantStatus
        from tenancy.plans import PLANS, PUBLIC_ORDER

        linhas = []
        for tenant in Tenant.objects.annotate(
            member_count=Count(
                'membership', filter=Q(membership__status=MembershipStatus.ACTIVE), distinct=True,
            ),
            # Responsável que nunca confirmou o e-mail: o cadastro ocupa o
            # CNPJ ou o CPF sem ninguém ter provado que é dono do endereço
            # (revisão de 2026-11-02, C5). O selo deixa à vista o caso que o
            # dono verdadeiro do documento vai relatar pelo contato.
            responsavel_sem_confirmar=Count(
                'membership', filter=Q(
                    membership__roles__contains=['owner'],
                    membership__user__email_verified_at__isnull=True,
                ), distinct=True,
            ),
        ).order_by('legal_name'):
            from tenancy import degustacao

            linhas.append({
                'obj': tenant,
                'patients': limits.patient_status(tenant),
                'doctors': limits.doctor_status(tenant),
                'unidades': limits.unidade_status(tenant),
                'degustacao': (
                    'em_andamento' if degustacao.em_andamento(tenant)
                    else 'encerrada' if tenant.degustacao_ate and tenant.degustacao_encerrada_em
                    else ''
                ),
                'degustacao_ultimo_dia': degustacao.ultimo_dia(tenant),
            })
        context = _nav('tenants')
        context['rows'] = linhas
        context['statuses'] = [
            {'code': str(code), 'label': rotulo} for code, rotulo in TenantStatus.choices
        ]
        context['plans'] = [
            {'code': str(code), 'label': PLANS[code]['label'],
             'patients': limits.describe_limit(PLANS[code]['max_patients']),
             'doctors': limits.describe_limit(PLANS[code]['max_doctors'])}
            for code in PUBLIC_ORDER
        ]
        return render(request, 'ops/superadmin/tenants.html', context)


class TenantPlanView(SuperAdminView):
    """Troca o plano de uma organizacao que ja existe.

    Exige motivo escrito. Um plano trocado sem motivo e indistinguivel de
    um erro seis meses depois, e a pergunta que se faz entao - "por que
    esta clinica tem 1.200 pacientes?" - nao tem outra fonte: o e-mail que
    combinou se perdeu, e quem combinou pode nao estar mais aqui.

    Nunca apaga nem esconde nada. Rebaixar abaixo do uso corrente e
    permitido e **congela**: os registros continuam acessiveis, e o
    sistema apenas recusa o proximo. E a regra da Entrega 1, e ela vale
    daqui tambem.
    """

    def post(self, request, tenant_id):
        from audit.services import record_audit_event
        from tenancy.models import Tenant
        from tenancy.plans import PLANS

        tenant = get_object_or_404(Tenant, id=tenant_id)
        plano = request.POST.get('plan', '')
        motivo = (request.POST.get('plan_note') or '').strip()

        if plano not in PLANS:
            messages.error(request, 'Plano desconhecido.')
            return redirect('superadmin:tenants')
        if not motivo:
            messages.error(
                request,
                'Escreva o motivo da troca. E o que responde "por que esta clinica '
                'tem este plano?" quando alguem perguntar depois.',
            )
            return redirect('superadmin:tenants')

        def _inteiro(campo):
            """Vazio e nulo (usa o plano); zero e zero.

            `int(valor or 0)` transformaria o campo em branco em zero, que
            e um limite legitimo - e travaria a clinica inteira por um
            campo que a pessoa so nao preencheu.
            """
            bruto = (request.POST.get(campo) or '').strip()
            if not bruto:
                return None
            valor = int(bruto)
            if valor < 0:
                raise ValueError('Limite nao pode ser negativo.')
            return valor

        try:
            pacientes = _inteiro('patient_limit_override')
            medicos = _inteiro('doctor_limit_override')
            # Unidades além do plano (`docs/specs/2026-12-02-unidades.md`, D1).
            unidades_limite = _inteiro('unidade_limit_override')
        except ValueError:
            messages.error(request, 'Os limites devem ser numeros inteiros, ou ficar em branco.')
            return redirect('superadmin:tenants')

        anterior = {
            'plan': tenant.plan,
            'patient_limit_override': tenant.patient_limit_override,
            'doctor_limit_override': tenant.doctor_limit_override,
            'unidade_limit_override': tenant.unidade_limit_override,
        }
        tenant.plan = plano
        tenant.patient_limit_override = pacientes
        tenant.doctor_limit_override = medicos
        tenant.unidade_limit_override = unidades_limite
        tenant.plan_note = motivo[:255]
        # Subir para um plano com TISS é contratá-lo: o faturamento abre junto,
        # como no cadastro pelo convite (`tenancy.services.liberar_tiss_pelo_plano`).
        # Só na **passagem** de um plano sem TISS para um com — quem o recolheu
        # aqui na mão e só ajustou limites não o vê religado —, **ou** na
        # conversão da degustação: durante ela o plano já é o Completo, e a
        # passagem não aparecia, deixando a clínica que contratou sem TISS
        # (lacuna do PD-M01, 2026-11-17).
        from tenancy.plans import has_tiss
        from tenancy.services import liberar_tiss_pelo_plano, registrar_tiss_automatico

        veio_da_degustacao = bool(tenant.degustacao_ate)
        campos_tiss, tiss_automatico = [], False
        if not has_tiss(anterior['plan']) or veio_da_degustacao:
            tiss_automatico = liberar_tiss_pelo_plano(tenant)
            if tiss_automatico:
                campos_tiss = ['tiss_liberado', 'tiss_nota']
        tenant.full_clean()
        tenant.save(update_fields=[
            'plan', 'patient_limit_override', 'doctor_limit_override', 'unidade_limit_override',
            'plan_note', 'updated_at', *campos_tiss,
        ])
        if tiss_automatico:
            registrar_tiss_automatico(tenant, request.user, 'console')
        # Clínica que veio da degustação: trocar o plano no console é a
        # conversão em contrato. O prazo sai de cena e os médicos que
        # perderam o papel no oitavo dia voltam, até o limite do plano novo
        # (`tenancy/degustacao.py::converter`).
        from tenancy import degustacao

        devolvidos = degustacao.converter(tenant, por=request.user)
        if devolvidos:
            messages.info(request, f'{devolvidos} médico(s) da degustação voltaram ao perfil médico.')
        record_audit_event(
            request.user, tenant, 'tenancy.tenant_plan_changed',
            object_type='tenant', object_id=tenant.id, outcome='success',
            integrity_metadata={
                'from': anterior,
                'to': {'plan': tenant.plan,
                       'patient_limit_override': tenant.patient_limit_override,
                       'doctor_limit_override': tenant.doctor_limit_override,
                       'unidade_limit_override': tenant.unidade_limit_override},
                # O motivo entra na trilha: e administrativo, nunca clinico.
                'note': tenant.plan_note,
            },
        )
        messages.success(request, f'Plano de {tenant.legal_name} atualizado.')
        return redirect('superadmin:tenants')


class TenantDegustacaoView(SuperAdminView):
    """Estende a degustação em andamento por mais sete dias.

    Para a conversa que ainda não terminou: a clínica testando, a decisão de
    contratar marcada para a semana seguinte. Só em andamento — reabrir uma
    degustação encerrada seria uma segunda degustação com outro nome. A
    conversão em contrato é a troca de plano, logo acima.
    """

    def post(self, request, tenant_id):
        from tenancy import degustacao
        from tenancy.models import Tenant

        tenant = get_object_or_404(Tenant, id=tenant_id)
        if degustacao.estender(tenant, degustacao.DIAS, por=request.user):
            messages.success(
                request,
                f'Degustação de {tenant.legal_name} estendida até '
                f'{degustacao.ultimo_dia(tenant):%d/%m/%Y}.',
            )
        else:
            messages.error(request, 'Só a degustação em andamento pode ser estendida.')
        return redirect('superadmin:tenants')


class TenantStatusView(SuperAdminView):
    """Suspende, encerra ou reativa uma organizacao. Nunca apaga.

    Sao dois desligamentos diferentes, e a diferenca importa:

    `suspended` e a falta de pagamento. A clinica **congela** -- todo mundo
    continua entrando, lendo prontuario, imprimindo e exportando, e nada e
    criado nem alterado. Cortar o acesso do medico ao registro dos proprios
    pacientes por um boleto atrasado transformaria uma questao comercial num
    problema de assistencia, e o prontuario tem guarda de vinte anos que nao
    e do sistema decidir interromper.

    `closed` e a rescisao. A porta fecha e a tela explica a quem recorrer.
    O dado **continua no banco**: encerrar contrato nao e apagar arquivo.

    Exige motivo escrito, como a troca de plano. "Por que esta clinica esta
    suspensa?" seis meses depois nao tem outra fonte -- o e-mail que
    combinou se perdeu, e quem combinou pode nao estar mais aqui.
    """

    def post(self, request, tenant_id):
        from django.utils import timezone

        from audit.services import record_audit_event
        from tenancy.models import Tenant, TenantStatus

        tenant = get_object_or_404(Tenant, id=tenant_id)
        estado = request.POST.get('status', '')
        motivo = (request.POST.get('status_note') or '').strip()

        if estado not in TenantStatus.values:
            messages.error(request, 'Estado desconhecido.')
            return redirect('superadmin:tenants')
        if estado == tenant.status:
            messages.info(request, f'{tenant.legal_name} ja esta neste estado.')
            return redirect('superadmin:tenants')
        if not motivo:
            messages.error(
                request,
                'Escreva o motivo. E o que responde "por que esta clinica esta '
                'assim?" quando alguem perguntar depois.',
            )
            return redirect('superadmin:tenants')
        if estado in (TenantStatus.CLOSED, TenantStatus.SUSPENDED):
            pedido = _pede_codigo_de_novo(request, 'superadmin:tenants')
            if pedido is not None:
                return pedido

        from django.db import transaction

        # A troca relê a linha travada: duas abas abertas na mesma clínica
        # encerravam duas vezes — e mandavam dois e-mails de encerramento ao
        # cliente (revisão de 2026-11-02, C10). A segunda agora encontra o
        # estado já trocado e para aqui.
        with transaction.atomic():
            tenant = Tenant.objects.select_for_update().get(id=tenant.id)
            if estado == tenant.status:
                messages.info(request, f'{tenant.legal_name} ja esta neste estado.')
                return redirect('superadmin:tenants')
            anterior = tenant.status
            tenant.status = estado
            tenant.status_note = motivo[:255]
            tenant.status_changed_at = timezone.now()
            tenant.full_clean()
            tenant.save(update_fields=['status', 'status_note', 'status_changed_at', 'updated_at'])
        record_audit_event(
            request.user, tenant, 'tenancy.tenant_status_changed',
            object_type='tenant', object_id=tenant.id, outcome='success',
            integrity_metadata={
                'from': anterior, 'to': tenant.status,
                # O motivo entra na trilha: e administrativo, nunca clinico.
                'note': tenant.status_note,
            },
        )
        rotulo = dict(TenantStatus.choices)[estado]
        if estado == TenantStatus.CLOSED:
            # O responsável sabe no dia, e por escrito: o motivo vai como
            # justificativa (`tenancy/encerramento.py`). Fora da transação do
            # estado — a falha de e-mail não desfaz o encerramento.
            from tenancy.encerramento import avisar_encerramento

            enviados = avisar_encerramento(tenant)
            record_audit_event(
                request.user, tenant, 'tenancy.encerramento_avisado',
                object_type='tenant', object_id=tenant.id,
                # `error`, e não `failure`: é o valor que `AuditOutcome`
                # conhece e o que o filtro da trilha procura.
                outcome='success' if enviados else 'error',
                integrity_metadata={'emails': enviados},
            )
            if enviados:
                messages.success(
                    request,
                    f'{tenant.legal_name}: {rotulo}. A justificativa foi enviada por e-mail a '
                    f'{enviados} responsável(is).',
                )
            else:
                messages.warning(
                    request,
                    f'{tenant.legal_name}: {rotulo}. Nenhum e-mail de encerramento saiu: a '
                    'organização não tem responsável ativo com e-mail, ou o envio falhou.',
                )
            return redirect('superadmin:tenants')
        messages.success(request, f'{tenant.legal_name}: {rotulo}.')
        return redirect('superadmin:tenants')


# ------------------------------------------------------------------- operação

#: O que se digita para autorizar o apagamento. Existe porque um clique so
#: nao e proporcional ao que a acao faz: o botao do freio de emergencia
#: (voltar ao ensaio) e um clique, e o botao que libera apagar arquivo
#: clinico nao pode ser o mesmo gesto.
CONFIRMACAO_APAGAR = 'APAGAR'


class OperationsView(SuperAdminView):
    """As chaves da instalacao que se viram sem republicar o stack.

    Duas moram aqui, e as duas vieram das decisoes da auditoria pre-deploy:

    - **enderecos de API liberados** para provedor de IA proprio. O processo
      `app` alcanca a rede interna e tambem a internet. A lista diz o que,
      alem do catalogo, ele pode procurar;
    - **o ensaio da coleta de lixo** do disco. Ligado, a passagem semanal
      conta e registra sem apagar.

    Por que no console e nao no `.env`. Nao e conveniencia: e que **desligar
    demorava**. Uma trava que so se solta editando arquivo, regerando o
    runtime e republicando nao serve de freio de emergencia -- e as duas sao
    exatamente isso. Descobrir na segunda-feira que a coleta apagou demais e
    ter de esperar um ciclo de deploy para para-la e o cenario que esta tela
    impede.

    Quem entra aqui e `is_superuser` com MFA, como no resto do console: a
    rede que sera alcancada e a do servidor, e o arquivo que sera apagado
    esta no disco dele.
    """

    def get(self, request):
        from ai.providers.catalog import PROVIDER_CHOICES
        from base.models import InstallationSettings

        config = InstallationSettings.carregar()
        provedor, modelo, base_url = config.ia_da_instalacao()
        return render(request, 'ops/superadmin/operations.html', {
            'nav_active': 'operations',
            'config': config,
            'hosts': sorted(config.hosts_de_ia()),
            'confirmacao': CONFIRMACAO_APAGAR,
            'ia_provedores': PROVIDER_CHOICES,
            'ia_provedor': provedor,
            'ia_modelo': modelo,
            'ia_base_url': base_url,
            'ia_modelos': config.ai_available_models or [],
            'ia_fora_da_lista': config.ia_modelo_fora_da_lista,
            'ia_modelo_pesado': config.ai_model_pesado,
            'ia_pesado_fora_da_lista': config.ia_modelo_pesado_fora_da_lista,
            'reserva_modelos': config.ai_reserva_modelos or [],
            'sncr': sncr_resumo(),
            'tiss': tiss_resumo(),
            'descartaveis': descartaveis_resumo(),
            'whatsapp': whatsapp_resumo(),
        })


def whatsapp_resumo():
    """Quantas clínicas configuraram e ativaram o WhatsApp pela Twilio."""
    from communications.models import WhatsAppTwilio

    configuradas = WhatsAppTwilio.objects.exclude(account_sid='')
    return {
        'configuradas': configuradas.count(),
        'verificadas': configuradas.filter(verificado_em__isnull=False).count(),
        'ativas': configuradas.filter(verificado_em__isnull=False, ativo=True).count(),
        'confirmacao': CONFIRMACAO_LIBERAR_WHATSAPP,
    }


CONFIRMACAO_LIBERAR_WHATSAPP = 'LIBERAR'


class WhatsAppTwilioInstallationView(SuperAdminView):
    """A chave do WhatsApp pela Twilio na instalação inteira.

    Nasce desligada, e a liberação espera o parecer jurídico registrado em
    `docs/governance/whatsapp-twilio.md`. **Assimétrica, como a do TISS:**
    recolher é um clique e para todo envio na hora (inclusive o que já está
    na fila, que `_send` reconfere); liberar exige o código do segundo fator,
    a palavra e o motivo, que vai para a trilha.
    """

    def post(self, request):
        from audit.services import record_audit_event
        from base.models import InstallationSettings

        config = InstallationSettings.carregar()
        acao = request.POST.get('acao')
        if acao == 'recolher':
            config.whatsapp_twilio_liberado = False
            config.whatsapp_twilio_nota = ''
            evento, aviso = 'ops.whatsapp_twilio_recolhido', (
                'WhatsApp pela Twilio recolhido: nenhuma clínica envia por ele a partir de agora.'
            )
        elif acao == 'liberar':
            pedido = _pede_codigo_de_novo(request, 'superadmin:operations')
            if pedido is not None:
                return pedido
            if (request.POST.get('confirmacao') or '').strip() != CONFIRMACAO_LIBERAR_WHATSAPP:
                messages.error(
                    request,
                    f'Para liberar, digite {CONFIRMACAO_LIBERAR_WHATSAPP} no campo de '
                    'confirmação. Nada foi alterado.',
                )
                return redirect('superadmin:operations')
            motivo = (request.POST.get('motivo') or '').strip()
            if not motivo:
                messages.error(request, 'Escreva o motivo. Nada foi alterado.')
                return redirect('superadmin:operations')
            config.whatsapp_twilio_liberado = True
            config.whatsapp_twilio_nota = motivo[:255]
            evento, aviso = 'ops.whatsapp_twilio_liberado', (
                'WhatsApp pela Twilio liberado. Cada clínica ainda precisa verificar a conta, '
                'aprovar os modelos e ativar o envio.'
            )
        else:
            raise Http404
        config.updated_by = request.user
        config.save(update_fields=[
            'whatsapp_twilio_liberado', 'whatsapp_twilio_nota', 'updated_by', 'updated_at',
        ])
        record_audit_event(
            request.user, None, evento, object_type='installation', object_id=config.id,
            outcome='success',
            integrity_metadata={
                'liberado': config.whatsapp_twilio_liberado, 'nota': config.whatsapp_twilio_nota,
            },
        )
        messages.success(request, aviso)
        return redirect('superadmin:operations')


class InstallationAIView(SuperAdminView):
    """Troca o provedor e o modelo de IA **padrao** da instalacao.

    O padrao vale para toda clinica que nao configurou o seu -- que e
    toda clinica recem-criada, e era a segunda clinica real desta
    instalacao. Morava so no `.env`, e por isso trocar o modelo era
    editar arquivo, regerar runtime e republicar.

    Isso ja tinha custado caro quando esta tela foi escrita: a NVIDIA
    aposentou `nvidia/llama-3.3-nemotron-super-49b-v1.5` em 2026-08-26,
    passou a responder `410 Gone`, e **quarenta dias** se passaram com a
    IA morta para quem dependia do padrao -- sem alarme, porque a unica
    forma de notar era alguem pedir um resumo e ler "a tarefa nao foi
    concluida".

    A **chave** nao se edita aqui, de proposito: ela e credencial, mora
    em secret, e o processo `app` -- que serve este console -- nao recebe
    nenhuma (§2). Quem pode trocar o modelo nao precisa poder ler a
    chave. Por isso tambem o botao de verificar **enfileira** uma tarefa
    em vez de perguntar ao provedor na hora: daqui nao da para perguntar.
    """

    def post(self, request):
        from ai.providers.catalog import PROVIDERS
        from audit.services import record_audit_event
        from base.models import InstallationSettings

        config = InstallationSettings.carregar()

        if request.POST.get('acao') == 'verificar':
            from ai.tasks import verificar_provedor_da_instalacao

            verificar_provedor_da_instalacao.delay()
            messages.success(
                request,
                'Verificação enfileirada. Ela roda no worker, que é quem tem a chave '
                'e a saída para a internet; recarregue esta página em alguns segundos '
                'para ver o resultado.',
            )
            return redirect('superadmin:operations')

        provedor = (request.POST.get('provedor') or '').strip()
        modelo = (request.POST.get('modelo') or '').strip()
        modelo_pesado = (request.POST.get('modelo_pesado') or '').strip()
        base_url = (request.POST.get('base_url') or '').strip()

        if provedor not in PROVIDERS:
            messages.error(request, 'Escolha um provedor do catálogo. Nada foi alterado.')
            return redirect('superadmin:operations')
        if not modelo:
            messages.error(
                request,
                'Escolha ou informe o modelo. Provedor sem modelo não atende ninguém.',
            )
            return redirect('superadmin:operations')
        if provedor == 'custom' and not base_url:
            messages.error(
                request,
                'Provedor próprio exige o endereço da API. Nada foi alterado.',
            )
            return redirect('superadmin:operations')
        # O endereço vale para **qualquer** provedor (`resolve_base_url`): com
        # `nvidia` e um endereço trocado, o worker mandava a chave da
        # instalação e os prompts de todas as clínicas que usam o padrão a
        # quem o escreveu. A reserva já conferia a lista de liberados e
        # pedia o código; o padrão, não (auditoria externa de 2026-11-20).
        if base_url:
            from ai.providers.catalog import ProviderProbeFailed, assert_endereco_permitido

            try:
                assert_endereco_permitido(base_url)
            except ProviderProbeFailed as exc:
                messages.error(request, f'Endereço da API recusado: {exc} Nada foi alterado.')
                return redirect('superadmin:operations')
            if base_url != (config.ai_base_url or ''):
                pedido = _pede_codigo_de_novo(request, 'superadmin:operations')
                if pedido:
                    return pedido

        antes = config.ia_da_instalacao()
        pesado_antes = config.ai_model_pesado
        # O modelo pesado é do mesmo provedor: trocar de provedor e deixar o
        # campo como estava o esvazia, para não mandar à NVIDIA um
        # identificador da OpenRouter.
        if provedor != antes[0] and modelo_pesado == pesado_antes:
            modelo_pesado = ''
        config.ai_provider = provedor
        config.ai_model = modelo
        config.ai_model_pesado = modelo_pesado
        config.ai_base_url = base_url
        # A verificacao anterior era sobre a escolha anterior: manter o
        # "respondeu, esta ativo" ao lado de um modelo novo seria dizer
        # que se conferiu o que nao se conferiu.
        config.ai_checked_at = None
        config.ai_check_ok = None
        config.ai_check_detail = ''
        if provedor != antes[0]:
            config.ai_available_models = []
        config.updated_by = request.user
        config.full_clean()
        config.save(update_fields=[
            'ai_provider', 'ai_model', 'ai_model_pesado', 'ai_base_url', 'ai_available_models',
            'ai_checked_at', 'ai_check_ok', 'ai_check_detail', 'updated_by', 'updated_at',
        ])
        record_audit_event(
            request.user, None, 'ops.installation_ai_changed',
            object_type='installation', object_id=config.id, outcome='success',
            # Provedor e modelo nao sao segredo nem dado pessoal, e sao
            # exatamente o que se quer poder auditar depois: "desde
            # quando a instalacao fala com este provedor?".
            integrity_metadata={
                'from': {'provider': antes[0], 'model': antes[1], 'base_url': antes[2],
                         'model_pesado': pesado_antes},
                'to': {'provider': provedor, 'model': modelo, 'base_url': base_url,
                       'model_pesado': modelo_pesado},
            },
        )

        from ai.tasks import verificar_provedor_da_instalacao

        verificar_provedor_da_instalacao.delay()
        messages.success(
            request,
            f'Padrão da instalação agora é {provedor} / {modelo}'
            + (f' (tarefas pesadas: {modelo_pesado})' if modelo_pesado else '')
            + '. Vale para toda clínica que não configurou a sua. A verificação foi '
            'enfileirada — recarregue em alguns segundos para ver se o provedor aceita o modelo.',
        )
        return redirect('superadmin:operations')


class InstallationAIReserveView(SuperAdminView):
    """O provedor de IA **reserva** da instalacao: gravar, verificar, ligar.

    A reserva assume sozinha quando a chamada ao principal falha -- so para
    quem usa o padrao da instalacao. Ver `base.models.InstallationSettings`,
    que conta por que ela existe e as tres travas que a cercam.

    Ao contrario do principal, a **chave** da reserva se grava aqui: o
    pedido do proprietario foi configura-la sem editar arquivo no servidor.
    Ela vai cifrada para o banco (`base.crypto`), como a chave de IA de
    cada clinica, e a tela nunca a devolve -- so os ultimos caracteres.

    **Ligar exige a reserva verificada.** Uma reserva ligada sem conferir e
    a armadilha de 2026 com outro nome: aparentemente pronta, e quebrada no
    dia em que for chamada. **Desligar e um clique**, pela mesma regra das
    outras chaves desta tela: parar e a direcao segura.
    """

    def post(self, request):
        from ai.providers.catalog import PROVIDERS, ProviderProbeFailed, assert_endereco_permitido
        from audit.services import record_audit_event
        from base.crypto import encrypt_secret, mask_secret
        from base.models import InstallationSettings

        config = InstallationSettings.carregar()
        acao = request.POST.get('acao') or 'gravar'

        def auditar(acao_trilha, metadados):
            record_audit_event(
                request.user, None, acao_trilha, object_type='installation',
                object_id=config.id, outcome='success', integrity_metadata=metadados,
            )

        def verificar():
            from ai.tasks import verificar_reserva_da_instalacao

            verificar_reserva_da_instalacao.delay()

        if acao == 'verificar':
            if not config.reserva_configurada:
                messages.error(request, 'Configure provedor, modelo e chave da reserva antes de verificar.')
                return redirect('superadmin:operations')
            verificar()
            messages.success(
                request,
                'Verificação da reserva enfileirada. Recarregue em alguns segundos para ver o resultado.',
            )
            return redirect('superadmin:operations')

        if acao == 'desligar':
            if config.ai_reserva_ativa:
                config.ai_reserva_ativa = False
                config.updated_by = request.user
                config.save(update_fields=['ai_reserva_ativa', 'updated_by', 'updated_at'])
                auditar('ops.installation_ai_reserve_disabled', {})
            messages.success(
                request,
                'Reserva desligada. Se o provedor principal falhar, as clínicas que usam o '
                'padrão da instalação voltam a receber o erro — nada troca sozinho.',
            )
            return redirect('superadmin:operations')

        if acao == 'ligar':
            if not config.reserva_configurada:
                messages.error(request, 'A reserva precisa de provedor, modelo e chave antes de ser ligada.')
                return redirect('superadmin:operations')
            if config.ai_reserva_check_ok is not True:
                messages.error(
                    request,
                    'Verifique a reserva antes de ligá-la — e só ligue com a verificação em '
                    'verde. Reserva que nunca respondeu falharia no dia em que fosse chamada.',
                )
                return redirect('superadmin:operations')
            config.ai_reserva_ativa = True
            config.updated_by = request.user
            config.save(update_fields=['ai_reserva_ativa', 'updated_by', 'updated_at'])
            auditar('ops.installation_ai_reserve_enabled', {
                'provider': config.ai_reserva_provider, 'model': config.ai_reserva_model,
            })
            messages.success(
                request,
                f'Reserva ligada: se o provedor principal falhar, {config.ai_reserva_provider} / '
                f'{config.ai_reserva_model} responde pelas clínicas que usam o padrão da instalação.',
            )
            return redirect('superadmin:operations')

        if acao == 'apagar_chave':
            config.ai_reserva_ativa = False
            config.ai_reserva_chave_cifrada = ''
            config.ai_reserva_chave_meta = {}
            config.ai_reserva_chave_dica = ''
            config.ai_reserva_check_ok = None
            config.ai_reserva_checked_at = None
            config.ai_reserva_check_detail = ''
            config.updated_by = request.user
            config.save(update_fields=[
                'ai_reserva_ativa', 'ai_reserva_chave_cifrada', 'ai_reserva_chave_meta',
                'ai_reserva_chave_dica', 'ai_reserva_check_ok', 'ai_reserva_checked_at',
                'ai_reserva_check_detail', 'updated_by', 'updated_at',
            ])
            auditar('ops.installation_ai_reserve_key_removed', {})
            messages.success(request, 'Chave da reserva apagada, e a reserva desligada.')
            return redirect('superadmin:operations')

        # gravar
        provedor = (request.POST.get('provedor') or '').strip()
        modelo = (request.POST.get('modelo') or '').strip()
        base_url = (request.POST.get('base_url') or '').strip()
        chave = (request.POST.get('chave') or '').strip()

        if provedor not in PROVIDERS:
            messages.error(request, 'Escolha um provedor do catálogo para a reserva. Nada foi alterado.')
            return redirect('superadmin:operations')
        if not modelo:
            messages.error(request, 'Informe o modelo da reserva. Nada foi alterado.')
            return redirect('superadmin:operations')
        if provedor == 'custom' and not base_url:
            messages.error(request, 'Provedor próprio exige o endereço da API. Nada foi alterado.')
            return redirect('superadmin:operations')
        if base_url:
            try:
                assert_endereco_permitido(base_url)
            except ProviderProbeFailed as exc:
                messages.error(request, f'Endereço da API recusado: {exc} Nada foi alterado.')
                return redirect('superadmin:operations')
        if not chave and not config.ai_reserva_chave_cifrada:
            messages.error(request, 'Informe a chave de API da reserva. Nada foi alterado.')
            return redirect('superadmin:operations')

        antes = {
            'provider': config.ai_reserva_provider, 'model': config.ai_reserva_model,
            'base_url': config.ai_reserva_base_url,
        }
        trocou_provedor = provedor != config.ai_reserva_provider
        config.ai_reserva_provider = provedor
        config.ai_reserva_model = modelo
        config.ai_reserva_base_url = base_url
        campos = ['ai_reserva_provider', 'ai_reserva_model', 'ai_reserva_base_url']
        if chave:
            cifrada, meta = encrypt_secret(chave)
            config.ai_reserva_chave_cifrada = cifrada
            config.ai_reserva_chave_meta = meta
            config.ai_reserva_chave_dica = mask_secret(chave)
            campos += ['ai_reserva_chave_cifrada', 'ai_reserva_chave_meta', 'ai_reserva_chave_dica']
        # A verificação anterior era sobre a configuração anterior; e a
        # reserva **desliga**: o que se liga é o que foi verificado, e o que
        # está gravado agora ainda não foi.
        config.ai_reserva_checked_at = None
        config.ai_reserva_check_ok = None
        config.ai_reserva_check_detail = ''
        estava_ativa = config.ai_reserva_ativa
        config.ai_reserva_ativa = False
        campos += ['ai_reserva_checked_at', 'ai_reserva_check_ok', 'ai_reserva_check_detail',
                   'ai_reserva_ativa']
        if trocou_provedor:
            config.ai_reserva_modelos = []
            campos.append('ai_reserva_modelos')
        config.updated_by = request.user
        config.save(update_fields=campos + ['updated_by', 'updated_at'])
        auditar('ops.installation_ai_reserve_changed', {
            'from': antes,
            'to': {'provider': provedor, 'model': modelo, 'base_url': base_url},
            # Que a chave mudou, e nunca qual é.
            'key_changed': bool(chave),
        })
        verificar()
        aviso = (
            ' A reserva estava ligada e foi desligada — ligue de novo depois que a '
            'verificação ficar verde.' if estava_ativa else ''
        )
        messages.success(
            request,
            f'Reserva gravada: {provedor} / {modelo}. A verificação foi enfileirada; '
            f'recarregue em alguns segundos.{aviso}',
        )
        return redirect('superadmin:operations')


def _hosts_do_texto(texto):
    """Os hosts da lista como `InstallationSettings.hosts_de_ia` os lê."""
    return {
        linha.strip().lower().rstrip('/')
        for linha in (texto or '').splitlines()
        if linha.strip()
    }


#: Nunca é provedor de IA: os serviços da própria pilha e o próprio
#: servidor. A rede privada continua liberável — é onde mora o Ollama da
#: clínica, o caso de uso desta lista.
_SERVICOS_INTERNOS = frozenset({
    'db', 'redis', 'rabbitmq', 'traefik', 'app', 'celery_worker', 'celery_beat', 'mailpit',
    'localhost',
})


def _host_de_metadados_ou_interno(entrada):
    """O host desta linha é da pilha, do próprio servidor ou de metadados?"""
    import ipaddress
    from urllib.parse import urlsplit

    host = (urlsplit(entrada if '://' in entrada else f'//{entrada}').hostname or '').lower()
    if host in _SERVICOS_INTERNOS or host.startswith('neurodoc_'):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_link_local or ip.is_unspecified


class AIAllowlistView(SuperAdminView):
    """Grava a lista de enderecos de API liberados."""

    def post(self, request):
        from audit.services import record_audit_event
        from base.models import InstallationSettings

        config = InstallationSettings.carregar()
        antes = sorted(config.hosts_de_ia())
        novo = (request.POST.get('allowlist') or '').strip()
        # Ampliar pede o código de novo, e o endereço interno é recusado
        # (auditoria de 2026-11-11). Liberar um host abre caminho para uma
        # clínica mandar prontuário a um endereço qualquer — é a direção que
        # expõe; encolher a lista continua um clique.
        acrescentados = _hosts_do_texto(novo) - set(antes)
        if acrescentados:
            pedido = _pede_codigo_de_novo(request, 'superadmin:operations')
            if pedido is not None:
                return pedido
            proibido = next((h for h in acrescentados if _host_de_metadados_ou_interno(h)), None)
            if proibido:
                messages.error(
                    request,
                    f'O endereço {proibido} é da rede interna do servidor ou de metadados da nuvem, '
                    'e não pode ser liberado.',
                )
                return redirect('superadmin:operations')
        config.ai_base_url_allowlist = novo
        config.updated_by = request.user
        config.full_clean()
        config.save(update_fields=['ai_base_url_allowlist', 'updated_by', 'updated_at'])
        depois = sorted(config.hosts_de_ia())
        record_audit_event(
            request.user, None, 'ops.ai_allowlist_changed',
            object_type='installation', object_id=config.id, outcome='success',
            # Host nao e dado pessoal: e configuracao de rede, e e
            # justamente o que se quer poder auditar depois.
            integrity_metadata={'from': antes, 'to': depois},
        )
        if depois:
            messages.success(
                request,
                f'Lista gravada: {len(depois)} endereço(s) liberado(s) além do catálogo.',
            )
        else:
            messages.success(
                request,
                'Lista limpa: só os provedores do catálogo são alcançáveis.',
            )
        return redirect('superadmin:operations')


#: Palavra que se digita para ligar a receita eletrônica do SNCR.
CONFIRMACAO_LIGAR_SNCR = 'LIGAR'


def sncr_resumo():
    """O que a tela de Operação mostra do SNCR: a chave e os números dela.

    Contagens, nunca conteúdo: quantos pedidos esperam conferência (os
    incertos barram o médico de pedir de novo), quantos blocos e números.
    """
    from sncr.models import (
        Ambiente, BlocoNumeracao, Configuracao, EstadoNumero, EstadoPedido, NumeroSncr, PedidoNumeracao,
    )

    config = Configuracao.carregar()
    numeros = NumeroSncr.objects.filter(ambiente=config.ambiente)
    return {
        'config': config,
        'confirmacao': CONFIRMACAO_LIGAR_SNCR,
        'ambientes': Ambiente.choices,
        'incertos': PedidoNumeracao.objects.filter(estado=EstadoPedido.INCERTO).count(),
        'blocos': BlocoNumeracao.objects.filter(ambiente=config.ambiente).count(),
        'livres': numeros.filter(estado=EstadoNumero.LIVRE, bloco__utilizavel=True).count(),
        'usados': numeros.filter(estado=EstadoNumero.CONSUMIDO).count(),
        'medicos': BlocoNumeracao.objects.filter(ambiente=config.ambiente).values('medico').distinct().count(),
    }


class SncrInstallationView(SuperAdminView):
    """A chave da receita eletrônica do SNCR, o ambiente e o CNPJ da mantenedora.

    **Assimétrico, como a coleta.** Desligar é um clique: a receita
    eletrônica some do formulário e a impressa continua — é a direção
    segura e o freio de emergência. Ligar exige o CNPJ válido (a Anvisa o
    pede em todo pedido de bloco), digitar a palavra e escrever o motivo,
    porque do outro lado há receita que vai à farmácia com número da Anvisa.

    **Ambiente só se troca desligada.** Com ela ligada, mudar de
    homologação para produção no meio do dia deixaria rascunhos montados
    para um ambiente sendo assinados noutro, e a numeração de um não vale
    no outro. Ver `docs/sncr/ATIVACAO.md`.
    """

    def post(self, request):
        from audit.services import record_audit_event
        from base.validators import is_valid_cnpj
        from sncr.models import Ambiente, Configuracao

        config = Configuracao.carregar()
        acao = request.POST.get('acao')
        antes = {'ativo': config.ativo, 'ambiente': config.ambiente, 'cnpj': bool(config.cnpj_mantenedora)}

        if acao == 'desligar':
            config.ativo = False
            evento, aviso = 'ops.sncr_disabled', (
                'Receita eletrônica do SNCR desligada. O formulário volta a oferecer só as impressas.'
            )
        elif acao == 'cnpj':
            cnpj = ''.join(c for c in request.POST.get('cnpj', '') if c.isdigit())
            if cnpj and not is_valid_cnpj(cnpj):
                messages.error(request, 'CNPJ inválido. Confira os quatorze dígitos. Nada foi alterado.')
                return redirect('superadmin:operations')
            if not cnpj and config.ativo:
                messages.error(request, 'Com a integração ligada o CNPJ não pode ficar vazio. Desligue antes.')
                return redirect('superadmin:operations')
            config.cnpj_mantenedora = cnpj
            evento, aviso = 'ops.sncr_cnpj_changed', 'CNPJ da mantenedora gravado.'
        elif acao == 'ambiente':
            ambiente = request.POST.get('ambiente')
            if ambiente not in Ambiente.values:
                raise Http404
            if config.ativo:
                messages.error(request, 'O ambiente só muda com a integração desligada. Nada foi alterado.')
                return redirect('superadmin:operations')
            config.ambiente = ambiente
            evento, aviso = 'ops.sncr_environment_changed', f'Ambiente: {config.get_ambiente_display()}.'
        elif acao == 'ligar':
            pedido = _pede_codigo_de_novo(request, 'superadmin:operations')
            if pedido is not None:
                return pedido
            if not is_valid_cnpj(config.cnpj_mantenedora):
                messages.error(
                    request,
                    'Grave o CNPJ da mantenedora antes de ligar: a Anvisa o exige em todo pedido de '
                    'bloco. Nada foi alterado.',
                )
                return redirect('superadmin:operations')
            if (request.POST.get('confirmacao') or '').strip() != CONFIRMACAO_LIGAR_SNCR:
                messages.error(
                    request,
                    f'Para ligar, digite {CONFIRMACAO_LIGAR_SNCR} no campo de confirmação. Nada foi alterado.',
                )
                return redirect('superadmin:operations')
            motivo = (request.POST.get('motivo') or '').strip()
            if not motivo:
                messages.error(request, 'Escreva o motivo. Nada foi alterado.')
                return redirect('superadmin:operations')
            config.ativo = True
            evento, aviso = 'ops.sncr_enabled', (
                f'Receita eletrônica do SNCR ligada, ambiente {config.get_ambiente_display()}.'
            )
        else:
            raise Http404

        config.full_clean()
        config.save()
        metadados = {'antes': antes, 'ativo': config.ativo, 'ambiente': config.ambiente,
                     'cnpj': bool(config.cnpj_mantenedora)}
        if acao == 'ligar':
            metadados['motivo'] = motivo[:255]
        record_audit_event(
            request.user, None, evento, object_type='sncr_configuracao', object_id=config.id,
            outcome='success', integrity_metadata=metadados,
        )
        messages.success(request, aviso)
        return redirect('superadmin:operations')


#: Palavra que se digita para ligar o faturamento TISS na instalação.
CONFIRMACAO_LIGAR_TISS = 'LIGAR'


def descartaveis_resumo():
    """A lista de e-mail descartável: o estado, sem contar 220 mil linhas."""
    from catalogs import descartaveis
    from catalogs.models import ListaDominiosDescartaveis

    estado = ListaDominiosDescartaveis.objects.filter(singleton=True).first()
    return {
        'estado': estado,
        'fonte': descartaveis.FONTE,
        'url': descartaveis.URL,
        'sempre_liberados': sorted(descartaveis.SEMPRE_LIBERADOS),
    }


class DescartaveisView(SuperAdminView):
    """A lista de e-mail descartável: atualizar agora e os domínios liberados.

    Atualizar é **tarefa do worker**, e não chamada daqui: o processo `app`
    não é quem baixa da internet (CLAUDE.md §2), e a tela não espera os
    segundos do download. Liberar um domínio é o conserto do falso positivo
    — o médico cujo domínio corporativo entrou na lista por engano — e entra
    na trilha com a lista inteira, que não é dado pessoal.
    """

    def post(self, request):
        from audit.services import record_audit_event
        from catalogs import descartaveis
        from catalogs.models import ListaDominiosDescartaveis
        from catalogs.tasks import sincronizar_dominios_descartaveis

        acao = request.POST.get('acao')
        if acao == 'atualizar':
            sincronizar_dominios_descartaveis.delay()
            record_audit_event(
                request.user, None, 'ops.descartaveis_atualizacao_pedida',
                object_type='lista_descartaveis', outcome='success',
            )
            messages.success(
                request,
                'Atualização pedida ao worker. Leva alguns segundos; recarregue a página para ver o resultado.',
            )
            return redirect('superadmin:operations')
        if acao != 'liberados':
            raise Http404

        invalidos, dominios = [], []
        for linha in (request.POST.get('liberados') or '').splitlines():
            linha = linha.strip().lower().rstrip('.')
            if not linha:
                continue
            if linha.startswith('@'):
                linha = linha[1:]
            if descartaveis._DOMINIO_RE.fullmatch(linha):
                if linha not in dominios:
                    dominios.append(linha)
            else:
                invalidos.append(linha)
        if invalidos:
            messages.error(
                request,
                'Não são domínios: ' + ', '.join(invalidos[:5]) + '. Use um domínio por linha, '
                'como clinicaexemplo.com.br. Nada foi alterado.',
            )
            return redirect('superadmin:operations')
        estado = ListaDominiosDescartaveis.carregar()
        antes = sorted(estado.dominios_liberados())
        estado.liberados = '\n'.join(dominios)
        estado.save(update_fields=['liberados', 'updated_at'])
        record_audit_event(
            request.user, None, 'ops.descartaveis_liberados_alterados',
            object_type='lista_descartaveis', object_id=estado.id, outcome='success',
            integrity_metadata={'antes': antes, 'depois': dominios},
        )
        messages.success(request, f'Domínios liberados gravados ({len(dominios)}).')
        return redirect('superadmin:operations')


def tiss_resumo():
    """O que a tela de Operação mostra do TISS: a chave e quantas clínicas o têm.

    "Liberadas" e "efetivas" são contadas à parte de propósito: uma clínica
    liberada que foi rebaixada para o Básico continua liberada, mas não tem
    o módulo — a diferença entre os dois números é exatamente isso.
    """
    from tenancy.models import Tenant
    from tenancy.plans import PLANS
    from tiss import versoes
    from tiss.models import Configuracao

    com_tiss = [codigo for codigo, plano in PLANS.items() if plano.get('tiss')]
    liberadas = Tenant.objects.filter(tiss_liberado=True)
    return {
        'config': Configuracao.carregar(),
        'confirmacao': CONFIRMACAO_LIGAR_TISS,
        'liberadas': liberadas.count(),
        'efetivas': liberadas.filter(plan__in=com_tiss).count(),
        'versoes': len(versoes.VERSOES),
    }


class TissInstallationView(SuperAdminView):
    """A chave do TISS na instalação inteira.

    **Assimétrica, como a do SNCR.** Desligar é um clique: é o freio de
    emergência, e as telas e tarefas do módulo fecham em todas as clínicas
    sem deploy. Ligar exige digitar a palavra e escrever o motivo.
    """

    def post(self, request):
        from audit.services import record_audit_event
        from tiss.models import Configuracao

        config = Configuracao.carregar()
        acao = request.POST.get('acao')
        motivo = ''
        if acao == 'desligar':
            config.ativo = False
            evento, aviso = 'ops.tiss_disabled', 'Faturamento TISS desligado em todas as clínicas.'
        elif acao == 'ligar':
            pedido = _pede_codigo_de_novo(request, 'superadmin:operations')
            if pedido is not None:
                return pedido
            if (request.POST.get('confirmacao') or '').strip() != CONFIRMACAO_LIGAR_TISS:
                messages.error(
                    request,
                    f'Para ligar, digite {CONFIRMACAO_LIGAR_TISS} no campo de confirmação. Nada foi alterado.',
                )
                return redirect('superadmin:operations')
            motivo = (request.POST.get('motivo') or '').strip()
            if not motivo:
                messages.error(request, 'Escreva o motivo. Nada foi alterado.')
                return redirect('superadmin:operations')
            config.ativo = True
            evento, aviso = 'ops.tiss_enabled', (
                'Faturamento TISS ligado. Ele só abre nas clínicas liberadas cujo plano o inclui.'
            )
        else:
            raise Http404
        config.save()
        metadados = {'ativo': config.ativo}
        if motivo:
            metadados['motivo'] = motivo[:255]
        record_audit_event(
            request.user, None, evento, object_type='tiss_configuracao', object_id=config.id,
            outcome='success', integrity_metadata=metadados,
        )
        messages.success(request, aviso)
        return redirect('superadmin:operations')


class TenantTissView(SuperAdminView):
    """Libera ou recolhe o TISS de uma clínica — a liberação gradual.

    Liberar exige motivo e plano que inclua o TISS: liberar uma clínica no
    Básico não abriria nada, e o número "liberadas" passaria a mentir.
    Recolher é um clique e não apaga nada: guias e arquivos continuam no
    banco, só param de abrir.
    """

    def post(self, request, tenant_id):
        from audit.services import record_audit_event
        from tenancy.models import Tenant
        from tenancy.plans import has_tiss

        tenant = get_object_or_404(Tenant, id=tenant_id)
        acao = request.POST.get('acao')
        if acao == 'liberar':
            motivo = (request.POST.get('tiss_nota') or '').strip()
            if not has_tiss(tenant.plan):
                messages.error(
                    request,
                    'O plano desta clínica não inclui o TISS (só Completo e Personalizado). '
                    'Nada foi alterado.',
                )
                return redirect('superadmin:tenants')
            if not motivo:
                messages.error(request, 'Escreva o motivo da liberação. Nada foi alterado.')
                return redirect('superadmin:tenants')
            tenant.tiss_liberado, tenant.tiss_nota = True, motivo[:255]
            evento, aviso = 'tenancy.tiss_released', f'TISS liberado para {tenant.legal_name}.'
        elif acao == 'recolher':
            tenant.tiss_liberado = False
            evento, aviso = 'tenancy.tiss_withdrawn', f'TISS recolhido de {tenant.legal_name}.'
        else:
            raise Http404
        tenant.save(update_fields=['tiss_liberado', 'tiss_nota', 'updated_at'])
        record_audit_event(
            request.user, tenant, evento, object_type='tenant', object_id=tenant.id,
            outcome='success',
            integrity_metadata={'tiss_liberado': tenant.tiss_liberado, 'nota': tenant.tiss_nota},
        )
        messages.success(request, aviso)
        return redirect('superadmin:tenants')


class GarbageCollectionView(SuperAdminView):
    """Liga e desliga o ensaio da coleta de lixo.

    **Assimetrico de proposito.** Voltar ao ensaio -- a direcao segura -- e
    um clique: e o freio de emergencia, e freio que pede confirmacao chega
    tarde. Autorizar o apagamento exige digitar a palavra e escrever o
    motivo, porque e a direcao que destroi arquivo e nao tem volta.
    """

    def post(self, request):
        from audit.services import record_audit_event
        from base.models import InstallationSettings

        config = InstallationSettings.carregar()
        quer_apagar = request.POST.get('acao') == 'apagar'

        if quer_apagar:
            pedido = _pede_codigo_de_novo(request, 'superadmin:operations')
            if pedido is not None:
                return pedido
            if (request.POST.get('confirmacao') or '').strip() != CONFIRMACAO_APAGAR:
                messages.error(
                    request,
                    f'Para autorizar o apagamento, digite {CONFIRMACAO_APAGAR} no campo '
                    f'de confirmação. Nada foi alterado.',
                )
                return redirect('superadmin:operations')
            motivo = (request.POST.get('motivo') or '').strip()
            if not motivo:
                messages.error(
                    request,
                    'Escreva o motivo. É o que responde "por que a coleta está '
                    'apagando?" quando alguém perguntar depois.',
                )
                return redirect('superadmin:operations')
            config.documents_gc_dry_run = False
            config.documents_gc_note = motivo[:255]
        else:
            config.documents_gc_dry_run = True
            config.documents_gc_note = ''

        config.updated_by = request.user
        config.full_clean()
        config.save(update_fields=[
            'documents_gc_dry_run', 'documents_gc_note', 'updated_by', 'updated_at',
        ])
        evento = ('ops.documents_gc_disarmed' if config.documents_gc_dry_run
                  else 'ops.documents_gc_armed')
        record_audit_event(
            request.user, None, evento,
            object_type='installation', object_id=config.id, outcome='success',
            integrity_metadata={'dry_run': config.documents_gc_dry_run,
                                'note': config.documents_gc_note},
        )
        if config.documents_gc_dry_run:
            messages.success(
                request,
                'Coleta de volta ao ensaio: ela conta e registra, e não apaga nada.',
            )
        else:
            messages.success(
                request,
                'Coleta autorizada a apagar. A próxima passagem é domingo, 02h.',
            )
        return redirect('superadmin:operations')


# -------------------------------------------------------------------- usuários

class UsersView(SuperAdminView):
    """Todas as contas da instalação, com os vínculos de cada uma.

    Atravessa organizações de propósito — é o único lugar do sistema que
    atravessa. Sem ele não há como responder "esta pessoa tem acesso a
    quais clínicas?", que é a pergunta que se faz quando alguém sai da
    empresa.
    """

    def get(self, request):
        from accounts.models import User

        termo = (request.GET.get('q') or '').strip()
        usuarios = User.objects.prefetch_related('memberships__tenant').order_by('email')
        if termo:
            usuarios = usuarios.filter(
                Q(email__icontains=termo) | Q(first_name__icontains=termo)
                | Q(last_name__icontains=termo)
            )
        context = _nav('users')
        context.update({
            'rows': list(usuarios[:PAGE_SIZE]),
            'q': termo,
            'truncated': usuarios.count() > PAGE_SIZE,
            'page_size': PAGE_SIZE,
        })
        return render(request, 'ops/superadmin/users.html', context)


# ------------------------------------------------------------------- auditoria

class TelasLentasView(SuperAdminView):
    """As telas que passaram do limite de tempo, por rota (`base/lentidao.py`).

    Só leitura: é a medida real de lentidão em produção, para ser visitada
    de tempos em tempos e decidir o que otimizar (e quando o teste de carga
    passa a valer). Sem paciente, clínica nem pessoa — só o nome da rota.
    """

    PERIODOS = (1, 7, 30)

    def get(self, request):
        from django.conf import settings as dj_settings

        from base.lentidao import RETENCAO_DIAS, resumo

        try:
            dias = int(request.GET.get('dias', 7))
        except ValueError:
            dias = 7
        if dias not in self.PERIODOS:
            dias = 7
        linhas = resumo(dias)
        return render(request, 'ops/superadmin/telas_lentas.html', {
            **_nav('telas-lentas'),
            'linhas': linhas, 'dias': dias, 'periodos': self.PERIODOS,
            'limite': getattr(dj_settings, 'TELAS_LENTAS_MS', 500),
            'retencao': RETENCAO_DIAS,
            'total': sum(linha['ocorrencias'] for linha in linhas),
        })


class AuditView(SuperAdminView):
    """A trilha da instalação inteira, filtrável.

    O filtro por desfecho existe porque `denied` é o que se procura
    primeiro: uma sequência de negações do mesmo ator é tentativa de
    alcançar o que não lhe compete, e ela se perde no meio de milhares de
    `success` se não houver como isolá-la.
    """

    def get(self, request):
        from accounts.models import User
        from audit.models import AuditEvent, AuditOutcome
        from tenancy.models import Tenant

        eventos = AuditEvent.objects.select_related('actor', 'tenant').order_by('-created_at')

        tenant_id = (request.GET.get('tenant') or '').strip()
        actor_id = (request.GET.get('actor') or '').strip()
        outcome = (request.GET.get('outcome') or '').strip()
        action = (request.GET.get('action') or '').strip()
        since = (request.GET.get('since') or '').strip()

        if tenant_id:
            eventos = eventos.filter(tenant_id=tenant_id)
        if actor_id:
            eventos = eventos.filter(actor_id=actor_id)
        if outcome in dict(AuditOutcome.choices):
            eventos = eventos.filter(outcome=outcome)
        if action:
            eventos = eventos.filter(action__icontains=action)
        if since:
            parsed = timezone.datetime.fromisoformat(since) if _is_iso_date(since) else None
            if parsed is not None:
                eventos = eventos.filter(created_at__gte=timezone.make_aware(parsed))

        context = _nav('audit')
        context.update({
            'rows': list(eventos[:PAGE_SIZE]),
            'total': eventos.count(),
            'page_size': PAGE_SIZE,
            'tenants': list(Tenant.objects.order_by('legal_name')),
            'actors': list(
                User.objects.filter(audit_events__isnull=False).distinct().order_by('email')[:200]
            ),
            'outcomes': AuditOutcome.choices,
            'filters': {
                'tenant': tenant_id, 'actor': actor_id, 'outcome': outcome,
                'action': action, 'since': since,
            },
        })
        return render(request, 'ops/superadmin/audit.html', context)


# ------------------------------------------------------------------ convites

class InvitationsView(SuperAdminView):
    """Convites de plataforma: emitir, ver os pendentes, revogar.

    O convite de plataforma e o unico caminho para uma organizacao nascer,
    e agora ele carrega o plano contratado. Emitir era so um comando de
    linha (`issue_platform_invitation`), o que serve a quem esta com uma
    sessao aberta no servidor e nao a quem acabou de fechar uma venda pelo
    telefone.

    **O token aparece uma vez.** Guardamos o hash, nunca o valor: um
    convite legivel na tela depois de emitido seria um convite legivel por
    quem tivesse acesso de leitura ao banco. Perdido o token, revoga-se e
    emite-se outro - que e mais barato do que a alternativa.
    """

    def get(self, request, emitido=None):
        from tenancy.limits import describe_limit, granted_limits
        from tenancy.models import Invitation, InvitationPurpose
        from tenancy.plans import PLANS, PUBLIC_ORDER

        agora = timezone.now()
        from tenancy.plans import PERIODICIDADES

        pendentes = (
            Invitation.objects
            .filter(purpose=InvitationPurpose.PLATFORM, consumed_at__isnull=True,
                    revoked_at__isnull=True, expires_at__gt=agora)
            .select_related('issued_by').order_by('-created_at')
        )
        usados = (
            Invitation.objects
            .filter(purpose=InvitationPurpose.PLATFORM)
            .exclude(consumed_at__isnull=True, revoked_at__isnull=True, expires_at__gt=agora)
            .select_related('issued_by', 'consumed_by').order_by('-created_at')[:25]
        )

        def _linha(invitation):
            pacientes, medicos = granted_limits(
                invitation.plan, invitation.patient_limit_override,
                invitation.doctor_limit_override,
            )
            return {
                'obj': invitation,
                'plan_label': PLANS.get(invitation.plan, {}).get('label', invitation.plan),
                'patients': describe_limit(pacientes),
                'doctors': describe_limit(medicos),
            }

        context = _nav('invitations')
        context.update({
            'pending': [_linha(i) for i in pendentes],
            'history': [_linha(i) for i in usados],
            'plans': [
                {'code': str(code), 'label': PLANS[code]['label'],
                 'patients': describe_limit(PLANS[code]['max_patients']),
                 'doctors': describe_limit(PLANS[code]['max_doctors'])}
                for code in PUBLIC_ORDER
            ],
            'emitido': emitido,
            'periodicidades': [
                {'code': str(c), 'label': c.label, 'desconto': r['desconto'], 'vigencia': r['vigencia']}
                for c, r in PERIODICIDADES.items()
            ],
        })
        return render(request, 'ops/superadmin/invitations.html', context)

    def post(self, request):
        from audit.services import record_audit_event
        from tenancy.invitations import issue_invitation
        from tenancy.models import InvitationPurpose
        from tenancy.plans import PLANS

        plano = request.POST.get('plan', '')
        if plano not in PLANS:
            messages.error(request, 'Escolha um plano.')
            return redirect('superadmin:invitations')

        def _inteiro(campo):
            # Vazio e nulo (usa o plano); zero e zero. Ver `TenantPlanView`.
            bruto = (request.POST.get(campo) or '').strip()
            if not bruto:
                return None
            valor = int(bruto)
            if valor < 0:
                raise ValueError
            return valor

        try:
            pacientes = _inteiro('patient_limit_override')
            medicos = _inteiro('doctor_limit_override')
            dias = int((request.POST.get('ttl_days') or '7').strip())
        except ValueError:
            messages.error(request, 'Limites e prazo devem ser numeros inteiros.')
            return redirect('superadmin:invitations')
        if not 1 <= dias <= 90:
            messages.error(request, 'O prazo deve ficar entre 1 e 90 dias.')
            return redirect('superadmin:invitations')

        from tenancy.plans import Periodicidade

        periodicidade = request.POST.get('periodicidade') or 'anual'
        if periodicidade not in Periodicidade.values:
            messages.error(request, 'Escolha o período contratado.')
            return redirect('superadmin:invitations')
        invitation, raw_token = issue_invitation(
            InvitationPurpose.PLATFORM, issued_by=request.user,
            email_binding=(request.POST.get('email_binding') or '').strip(),
            ttl_days=dias, plan=plano, periodicidade=periodicidade,
            patient_limit_override=pacientes, doctor_limit_override=medicos,
            plan_note=(request.POST.get('plan_note') or '').strip(),
        )
        record_audit_event(
            request.user, None, 'tenancy.platform_invitation_issued',
            object_type='invitation', object_id=invitation.id, outcome='success',
            integrity_metadata={
                'plan': invitation.plan,
                'periodicidade': invitation.periodicidade,
                'patient_limit_override': invitation.patient_limit_override,
                'doctor_limit_override': invitation.doctor_limit_override,
                'email_binding': invitation.email_binding,
            },
        )
        # O token vai para a tela uma vez, pelo `get` abaixo - e nao pela
        # sessao nem por `messages`, que o gravariam em Redis e no cookie.
        return self.get(request, emitido=raw_token)


class InvitationRevokeView(SuperAdminView):
    def post(self, request, invitation_id):
        from audit.services import record_audit_event
        from tenancy.models import Invitation, InvitationPurpose

        invitation = get_object_or_404(
            Invitation, id=invitation_id, purpose=InvitationPurpose.PLATFORM,
        )
        if invitation.consumed_at is not None:
            # Revogar o que ja virou clinica nao desfaz a clinica, e daria a
            # impressao de que desfez. Para mexer no que ja existe, o
            # caminho e a troca de plano em Organizacoes.
            messages.error(
                request,
                'Este convite ja foi usado. Revoga-lo nao altera a organizacao criada - '
                'para isso, mude o plano dela em Organizacoes.',
            )
            return redirect('superadmin:invitations')
        invitation.revoked_at = timezone.now()
        invitation.save(update_fields=['revoked_at', 'updated_at'])
        record_audit_event(
            request.user, None, 'tenancy.platform_invitation_revoked',
            object_type='invitation', object_id=invitation.id, outcome='success',
        )
        messages.success(request, 'Convite revogado.')
        return redirect('superadmin:invitations')


# --------------------------------------------------------------------- leads

class ClinicMessagesView(SuperAdminView):
    """O que as clínicas escreveram: pedidos de ajuda e sugestões.

    Atravessa organizações, como a trilha de auditoria e pela mesma razão:
    quem opera a instalação precisa ver todas. O que ele **não** vê aqui,
    como em todo o console, é prontuário — a tela de quem escreve avisa
    para não colar dado de paciente, e o modelo não tem campo para anexo.

    Só leitura, como o resto. Marcar "respondida" seria uma escrita a mais
    e um estado que ninguém atualiza: quem responde responde do próprio
    e-mail, e a caixa dele é onde o assunto continua.

    `notify_error` aparece na linha porque é o único lugar onde se
    descobre que o aviso não saiu — quem escreveu viu "mensagem enviada",
    e viu certo: ela está aqui.
    """

    def get(self, request):
        from tenancy.models import ClinicMessage, ClinicMessageKind

        tipo = request.GET.get('kind') or ''
        consulta = ClinicMessage.objects.select_related(
            'tenant', 'author__user',
        ).order_by('-created_at')
        if tipo in ClinicMessageKind.values:
            consulta = consulta.filter(kind=tipo)

        context = _nav('clinic-messages')
        context['rows'] = list(consulta[:PAGE_SIZE])
        context['total'] = ClinicMessage.objects.count()
        context['kinds'] = [
            {'value': v, 'label': l, 'selected': v == tipo}
            for v, l in ClinicMessageKind.choices
        ]
        context['kind_atual'] = tipo
        context['sem_aviso'] = ClinicMessage.objects.exclude(notify_error='').count()
        context['novas'] = ClinicMessage.objects.filter(status='new').count()
        return render(request, 'ops/superadmin/clinic_messages.html', context)


class ContractsView(SuperAdminView):
    """Quem aceitou o contrato de adesao, qual versao, e quando vence.

    Tres perguntas que so tem resposta aqui, e cada uma tem um dia em que
    alguem precisa dela:

    - **A clinica tem contrato?** Uma organizacao sem aceite registrado e
      uma clinica usando o sistema sem contrato. A tela mostra essas
      primeiro, porque e o unico item da lista que exige acao.
    - **Ela aceitou o texto que esta no ar?** A versao sozinha nao
      responde: se alguem editar `tenancy/contract.py` sem trocar
      `VERSAO`, todo aceite passado aponta para um texto que ninguem leu.
      Por isso a coluna compara o SHA-256 gravado no aceite com o do texto
      corrente, e diz quando eles divergem.
    - **Quando vence, e ainda cabe arrependimento?** Prazo de contrato nao
      se calcula de cabeca no dia em que o cliente liga pedindo o
      dinheiro de volta.

    So leitura, como o resto do console. Registrar desistencia daqui seria
    escrita, e a desistencia tem consequencia comercial -- ela passa pelo
    `/admin/`, onde ha formulario, confirmacao e registro de quem fez.
    """

    def get(self, request):
        from tenancy import contract
        from tenancy.contracts import sha_do_texto
        from tenancy.models import ContractAcceptance, Tenant
        from tenancy.plans import brl, plan_label

        sha_atual = sha_do_texto()
        agora = timezone.now()

        linhas = []
        consulta = ContractAcceptance.objects.select_related(
            'tenant', 'accepted_by',
        ).order_by('-created_at')
        for aceite in consulta[:PAGE_SIZE]:
            # Tres situacoes, e so uma delas e problema. Comparar todo aceite
            # com o texto em vigor contava como "divergente" cada clinica que
            # aceitou uma versao anterior -- o que e o normal de todo contrato
            # que evolui (clausula 17.4: quem aceitou a anterior fica com
            # ela) -- e o aviso amarelo acendia para seis aceites corretos.
            #
            # - **confere**: versao em vigor, texto em vigor;
            # - **anterior**: outra versao. O texto difere por definicao; o
            #   que se confere e a **propria copia arquivada** contra o hash
            #   gravado no aceite;
            # - **alterado**: mesma versao e texto diferente -- alguem editou
            #   `tenancy/contract.py` sem trocar `VERSAO`. Este e o alerta.
            if aceite.version == contract.VERSAO:
                situacao = 'confere' if aceite.text_sha256 == sha_atual else 'alterado'
            else:
                situacao = 'anterior'
            copia_confere = None
            if aceite.text:
                copia_confere = hashlib.sha256(
                    aceite.text.encode('utf-8'),
                ).hexdigest() == aceite.text_sha256
            linhas.append({
                'situacao': situacao,
                'copia_confere': copia_confere,
                'aceite': aceite,
                'clinica': aceite.tenant.trade_name or aceite.tenant.legal_name,
                'plano': plan_label(aceite.plan),
                'valor': brl(aceite.price_annual_cents) if aceite.price_annual_cents else '',
                'texto_confere': aceite.text_sha256 == sha_atual,
                'versao_atual': aceite.version == contract.VERSAO,
                # A copia arquivada e o que a clausula 2.3 exige, e e a
                # unica coisa que devolve o texto de uma versao que saiu
                # do ar. Sem ela, o aceite prova que houve aceite e nao
                # prova do que.
                'tem_copia': bool(aceite.text),
                'arrependimento_aberto': (
                    aceite.withdrawn_at is None and aceite.withdrawal_deadline > agora
                ),
                'vencido': aceite.expires_at <= agora,
            })

        # Clinicas sem aceite. Sao as que nasceram antes de o contrato
        # existir -- e sao exatamente as que precisam aceitar a proxima
        # versao. Listadas por nome, sem acao: regularizar e conversa
        # comercial, nao botao de console.
        #
        # A contagem e inteira e a lista e curta. Numa instalacao com
        # muitas organizacoes antigas, imprimir todos os nomes vira um
        # paragrafo que ninguem le -- e o numero, que e o que importa,
        # fica perdido no meio dele.
        com_aceite = ContractAcceptance.objects.values_list('tenant_id', flat=True)
        pendentes = Tenant.objects.exclude(id__in=com_aceite).order_by('legal_name')
        sem_contrato = list(pendentes[:NOMES_VISIVEIS])
        sem_contrato_total = pendentes.count()

        context = _nav('contracts')
        context['contrato'] = contract
        context['sha_atual'] = sha_atual
        context['rows'] = linhas
        context['total'] = ContractAcceptance.objects.count()
        context['sem_contrato'] = sem_contrato
        context['sem_contrato_total'] = sem_contrato_total
        context['sem_contrato_ocultos'] = max(0, sem_contrato_total - len(sem_contrato))
        # So conta como falha o envio que foi **tentado** e falhou. Um
        # aceite sem `emailed_at` e sem erro nasceu fora do cadastro (um
        # roteiro, um comando de terminal), e nunca teve via para enviar:
        # contar esses como falha de SMTP manda procurar defeito onde nao
        # ha nenhum.
        context['sem_copia'] = ContractAcceptance.objects.exclude(email_error='').count()
        context['divergentes'] = sum(1 for l in linhas if l['situacao'] == 'alterado')
        context['copias_violadas'] = sum(1 for l in linhas if l['copia_confere'] is False)
        anteriores = {}
        for l in linhas:
            if l['situacao'] == 'anterior':
                anteriores[l['aceite'].version] = anteriores.get(l['aceite'].version, 0) + 1
        context['anteriores'] = sorted(anteriores.items())
        context['anteriores_total'] = sum(anteriores.values())
        context['sem_copia_arquivada'] = ContractAcceptance.objects.filter(text='').count()
        return render(request, 'ops/superadmin/contracts.html', context)


class LeadsView(SuperAdminView):
    """Pedidos de contato vindos da pagina de vendas.

    So leitura, como quase todo o console. Marcar como contatado ou
    descartado seria uma terceira escrita, e ela nao se justifica ainda:
    quem opera esta instalacao responde os leads pelo proprio e-mail, e um
    estado que ninguem atualiza e pior do que estado nenhum -- a tela
    passaria a mentir.

    `notify_error` aparece na linha de proposito. E o unico lugar onde se
    descobre que o e-mail de aviso nao saiu: quem preencheu o formulario
    viu "recebemos", e viu certo, porque o pedido esta aqui.
    """

    def get(self, request):
        from tenancy.models import Lead
        from tenancy.plans import PLANS

        linhas = []
        for lead in Lead.objects.order_by('-created_at')[:PAGE_SIZE]:
            linhas.append({
                'obj': lead,
                'plan_label': PLANS.get(lead.plan, {}).get('label', '') if lead.plan else '',
            })
        context = _nav('leads')
        context['rows'] = linhas
        context['total'] = Lead.objects.count()
        context['sem_aviso'] = Lead.objects.exclude(notify_error='').count()
        return render(request, 'ops/superadmin/leads.html', context)


def _is_iso_date(value):
    try:
        timezone.datetime.fromisoformat(value)
        return True
    except ValueError:
        return False


# ------------------------------------------------------------------ comunicados

class ComunicadosView(SuperAdminView):
    """Comunicados da instalação: escrever, ver quantos recebem, enviar.

    Três passos, e o do meio é o que importa: a prévia mostra quantas
    clínicas, pessoas e aparelhos recebem **antes** do envio, porque não há
    como desfazer uma notificação que já tocou no celular de quinhentas
    pessoas. Enviar pede o código do aplicativo de novo, como as outras
    ações graves do console. Regras e o contrato em
    `notifications/comunicados.py`.
    """

    def _contexto(self, dados=None):
        from notifications import comunicados
        from notifications.models import Comunicado
        from tenancy.models import Role, Tenant, TenantStatus
        from tenancy.plans import CONTRATO_COM_PROPAGANDA, PLANS

        context = _nav('comunicados')
        context.update({
            'dados': dados or {},
            'categorias': Comunicado.Categoria.choices,
            'publicos': Comunicado.Publico.choices,
            'planos': [(c, p['label']) for c, p in PLANS.items()],
            'papeis': Role.choices,
            'clinicas': Tenant.objects.exclude(status=TenantStatus.CLOSED).order_by('legal_name')
            .values_list('id', 'legal_name', 'trade_name'),
            'propaganda_liberada': comunicados.propaganda_liberada(),
            'contrato_propaganda': CONTRATO_COM_PROPAGANDA,
            'titulo_max': comunicados.TITULO_MAX, 'texto_max': comunicados.TEXTO_MAX,
            'historico': Comunicado.objects.select_related('criado_por')[:50],
        })
        return context

    def get(self, request):
        return render(request, 'ops/superadmin/comunicados.html', self._contexto())

    def post(self, request):
        from notifications import comunicados

        dados = request.POST
        if dados.get('acao') == 'enviar':
            volta = _pede_codigo_de_novo(request, 'superadmin:comunicados')
            if volta is not None:
                return volta
            try:
                comunicado = comunicados.criar(request.user, dados)
            except comunicados.ComunicadoRecusado as exc:
                messages.error(request, str(exc))
                return render(request, 'ops/superadmin/comunicados.html', self._contexto(dados))
            messages.success(request, f'Comunicado "{comunicado.titulo}" na fila de envio.')
            return redirect('superadmin:comunicados')
        try:
            campos = comunicados.validar(dados)
        except comunicados.ComunicadoRecusado as exc:
            messages.error(request, str(exc))
            return render(request, 'ops/superadmin/comunicados.html', self._contexto(dados))
        context = self._contexto(dados)
        context['previa'] = comunicados.previa(campos['categoria'], campos['publico'], campos['filtro'])
        return render(request, 'ops/superadmin/comunicados.html', context)
