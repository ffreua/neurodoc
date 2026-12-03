from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views import View

from accounts.services import send_email_verification
from audit.services import record_audit_event
from tenancy.invitations import peek_invitation
from tenancy.models import InvitationPurpose
from tenancy.services import (
    EmailAlreadyRegistered, EmailDescartavel, InvalidInvitation, InvitationEmailMismatch,
    accept_platform_invitation,
)

from .content import (
    ESCALAS_DESTAQUE, escalas_total,
    AUTOR, GESTAO, CODIGO_ABERTO, ESPECIALIDADES, INSTAGRAM, NOVIDADE, NOVIDADES, PRONTDOC, RECURSOS, TRUNFOS, faq,
)
from .help_content import ARTICLES as HELP_ARTICLES, article_by_slug
from .paginas_seo import AREAS as PAGINAS_AREAS, RECURSOS as PAGINAS_RECURSOS
from .forms import InvitationCodeForm, LeadForm, OrganizationSignupForm
from base.net import client_ip
from tenancy.boas_vindas import enviar_boas_vindas
from tenancy.contracts import copia_para_operacao, enviar_copia

#: Os artigos do manual que a pagina de vendas mostra em cartao.
MANUAL_DESTAQUES = ('paciente', 'agenda', 'atendimento', 'exame')


class StartFreePlanView(View):
    """Plano Gratuito sem passar por ninguém.

    O caminho antigo era o mesmo dos planos pagos: preencher o formulário,
    esperar alguém ler, receber um código de convite por e-mail. Para quem
    vai pagar, essa conversa faz sentido e é onde o negócio acontece. Para
    quem quer experimentar cinquenta pacientes de graça, ela é só uma
    porta entre a vontade de testar e o teste — e quem desiste ali desiste
    em silêncio, sem nunca aparecer como lead.

    Aqui o convite é emitido na hora e a pessoa cai direto na tela de
    criação da clínica. O convite é o mesmo objeto de sempre
    (`tenancy.invitations`), com o mesmo consumo atômico e o mesmo plano
    gravado: nada neste caminho cria organização por fora das regras.

    **POST, e não link.** Um `GET` que cria convite é acionado por
    qualquer imagem apontada para cá numa página de terceiro, e cada
    visitante daquela página emitiria um. Com POST e CSRF, o pedido tem de
    nascer de um formulário desta página.
    """

    #: Convites por IP na janela. Três é generoso para quem legitimamente
    #: recomeça (fechou a aba, errou o e-mail, quis outra clínica) e curto
    #: para quem automatiza.
    LIMITE_POR_IP = 3
    JANELA_SEGUNDOS = 3600

    #: Dois dias. O convite existe para atravessar a distância entre o
    #: clique e o cadastro, não para ficar guardado: quem clicou está
    #: olhando a tela agora, e um token de semanas é um token que vaza de
    #: um histórico de navegador.
    TTL_DIAS = 2

    #: O que esta porta emite. A degustação (`StartTrialView`) muda só isto.
    PLANO = None
    DEGUSTACAO = False
    EVENTO = 'tenancy.free_plan_invitation_issued'
    CHAVE_DO_LIMITE = 'plano-gratis'
    NOME_NO_LIMITE = 'do plano Gratuito'

    def get(self, request):
        """Sem POST não há convite — mas também não há erro na cara.

        Alguém chega aqui pelo histórico do navegador ou por um link
        colado. Mandar de volta para os planos é o que essa pessoa queria.
        """
        return redirect(f"{reverse('onboarding:landing')}#planos")

    def post(self, request):
        from tenancy.invitations import issue_invitation
        from tenancy.models import InvitationPurpose
        from tenancy.plans import PlanCode

        # Campo-armadilha, o mesmo do formulário de contato: invisível na
        # tela, preenchido por robô que preenche tudo. Quem cai nele volta
        # para a página sem convite e sem saber que foi barrado.
        if (request.POST.get('website') or '').strip():
            return redirect(f"{reverse('onboarding:landing')}#planos")

        if self._excedeu_o_limite(request):
            # Para o formulário de contato, e não para uma página de erro:
            # quem estourou o limite pode ser uma clínica inteira atrás do
            # mesmo IP, e essa pessoa precisa de um caminho — não de um
            # "tente mais tarde".
            messages.info(
                request,
                'Já emitimos alguns acessos a partir desta conexão agora há pouco. '
                f'Deixe seu contato que devolvemos o código {self.NOME_NO_LIMITE}.',
            )
            return redirect(f"{reverse('onboarding:landing')}#contato")

        invitation, raw_token = issue_invitation(
            purpose=InvitationPurpose.PLATFORM,
            plan=self.PLANO or PlanCode.FREE,
            ttl_days=self.TTL_DIAS,
            degustacao=self.DEGUSTACAO,
        )
        # `issued_by` fica nulo de propósito: não houve pessoa emitindo.
        # A trilha registra a origem, que é o que distingue este convite
        # de um emitido no console pelo superadministrador.
        record_audit_event(
            None, None, self.EVENTO,
            object_type='invitation', object_id=invitation.id, outcome='success',
            origin_ip=client_ip(request),
            integrity_metadata={'plan': invitation.plan, 'origem': 'landing'},
        )
        return redirect('onboarding:signup', token=raw_token)

    def _excedeu_o_limite(self, request):
        """Conta convites por IP. Falha **fechada**, ao contrário do lead.

        O formulário de contato falha aberto de propósito: com o Redis
        fora, o pior caso é um lead de robô no banco, e fechar ali
        transformaria uma indisponibilidade em página de vendas que não
        recebe contato.

        Aqui o pior caso é outro. Este botão cria organização, e sem
        contagem não há nada entre um script e um banco cheio de clínicas
        vazias. Então, quando não dá para contar, este caminho fecha e a
        pessoa vai para o formulário — que continua funcionando.
        """
        from django.core.cache import cache

        chave = f'{self.CHAVE_DO_LIMITE}:{client_ip(request)}'
        try:
            cache.get_or_set(chave, 0, self.JANELA_SEGUNDOS)
            return cache.incr(chave) > self.LIMITE_POR_IP
        except Exception:                                   # noqa: BLE001
            return True


class StartTrialView(StartFreePlanView):
    """A degustação de sete dias do Completo, pela mesma porta do Gratuito.

    Herda tudo de `StartFreePlanView` — POST com CSRF, campo-armadilha,
    teto por IP que falha fechado, convite de dois dias — e muda só o que o
    convite carrega. A contagem por IP é separada da do Gratuito: quem
    testou o Gratuito e voltou para provar o Completo não deve encontrar a
    porta fechada pelo próprio clique anterior. O mecanismo da degustação
    está em `tenancy/degustacao.py`.
    """

    PLANO = 'complete'
    DEGUSTACAO = True
    EVENTO = 'tenancy.trial_invitation_issued'
    CHAVE_DO_LIMITE = 'degustacao'
    NOME_NO_LIMITE = 'da degustação'


def _degustacao_na_vitrine():
    """O que o cartão do Completo diz da degustação, lido de onde é cobrado."""
    from tenancy import degustacao

    return {'plano': degustacao.PLANO_DEGUSTADO, 'dias': degustacao.DIAS}


class LandingView(View):
    """A pagina de vendas, em `/`.

    Faz tres coisas que antes estavam em telas diferentes ou em lugar
    nenhum: apresenta o produto, mostra os planos com os limites reais
    lidos de `tenancy.plans`, e recebe pedido de contato.

    Os limites vem do catalogo, e nao escritos no template, para a pagina
    publica e o que o sistema cumpre nao poderem divergir: anunciar "ate
    500 pacientes" enquanto o servidor corta em 400 seria descoberto pelo
    cliente, no dia em que ele batesse o limite.

    O campo do convite continua aqui, embaixo: quem ja fechou negocio
    chega com um codigo, e mandar essa pessoa procurar outra tela seria
    trabalho para o cliente que ja pagou.
    """

    def _context(self, **overrides):
        from tenancy.plans import (
            PERIODICIDADE_PADRAO, PERIODICIDADES, PROMOCAO_INICIO_DE_CARREIRA, parcelas_no_cartao,
            preco_inicio_de_carreira, public_plans,
        )

        from contratacao.views import checkout_ligado, plano_contratavel

        planos = public_plans()
        # O checkout da Asaas (1.46): ligado no console, o plano pago de
        # tabela ganha o botão de contratar; desligado, nada muda na página.
        checkout = checkout_ligado()
        for plano in planos:
            plano['carreira'] = preco_inicio_de_carreira(plano['code'])
            plano['contratavel'] = checkout and plano_contratavel(plano['code'])
        context = {
            'form': InvitationCodeForm(),
            'lead_form': LeadForm(),
            'plans': planos,
            # Só se **há** promoção, e não de quanto ela é.
            #
            # Era `desconto_promocional`, um percentual único que a prosa
            # acima dos cartões anunciava. Desde 2026-10-02 cada plano tem o
            # seu acréscimo de tabela (Básico 30%, Completo 40%, descontos
            # reais de 23% e 28%), e um número só ali passaria a discordar
            # dos cartões logo abaixo dele — que é exatamente o defeito que
            # ter o percentual na view, e não escrito no template, evitava.
            #
            # O número de cada plano continua vindo de `pricing()`, no selo
            # do próprio cartão, onde o leitor o vê ao lado dos dois preços
            # a que ele se refere.
            'ha_promocao': any(p['price'].get('promo') for p in planos),
            # As formas de pagamento do seletor, com o desconto de cada uma
            # ao lado do nome — lidas de `tenancy.plans`, como os preços.
            'periodicidades': [
                {'code': str(c), 'label': c.label, 'desconto': r['desconto'],
                 'parcelas': parcelas_no_cartao(c)}
                for c, r in PERIODICIDADES.items()
            ],
            'periodo_padrao': str(PERIODICIDADE_PADRAO),
            'desconto_lancamento': next(
                (r['desconto'] for r in PERIODICIDADES.values() if r['lancamento']), 0),
            # A promoção de início de carreira (residentes e recém-formados),
            # com o preço de cada plano lido de `tenancy.plans` como os demais.
            'promo_carreira': PROMOCAO_INICIO_DE_CARREIRA,
            'degustacao': _degustacao_na_vitrine(),
            'checkout_ativo': checkout,
            'promo_carreira_precos': [
                preco_inicio_de_carreira(c) for c in PROMOCAO_INICIO_DE_CARREIRA['planos']
            ],
            # O número e os nomes das escalas saem da lista curada, conferida
            # contra o catálogo por `check_escalas_catalogo` (nada escrito à mão).
            'escalas_total': escalas_total(),
            'escalas_destaque': ESCALAS_DESTAQUE,
            'novidades': NOVIDADES,
            'autor': AUTOR,
            'novidade': NOVIDADE,
            'codigo_aberto': CODIGO_ABERTO,
            'instagram': INSTAGRAM,
            'recursos': RECURSOS,
            # O que vem em todos os planos (2026-12-02): a seção da gestão e
            # a faixa acima dos cartões de plano.
            'gestao': GESTAO,
            # Para quem o NeuroDoc e (as areas da neurologia) e para onde
            # vai quem nao e (o ProntDoc). Do catalogo, como o resto do texto.
            'especialidades': ESPECIALIDADES,
            'trunfos': TRUNFOS,
            'prontdoc': PRONTDOC,
            # As paginas de entrada da busca (`base/paginas_seo.py`): a faixa,
            # os cartoes das areas e os links "em detalhe" levam a elas.
            'areas': PAGINAS_AREAS,
            'recursos_paginas': PAGINAS_RECURSOS,
            'faq': faq(),
            # Quatro artigos do manual, para a pagina mostrar que ele existe
            # sem virar um indice dentro da pagina de vendas. Por slug, e nao
            # por posicao: era `[1:5]`, e o "Primeiros passos" entrando no
            # topo da lista trocaria em silencio os cartoes desta pagina.
            'manual_destaques': [a for a in HELP_ARTICLES if a['slug'] in MANUAL_DESTAQUES],
            'primeiros_passos': article_by_slug('primeiros-passos'),
            'leads_email': settings.LEADS_EMAIL,
            'enviado': False,
        }
        context.update(overrides)
        return context

    def get(self, request):
        return render(request, 'onboarding/landing.html', self._context())

    def post(self, request):
        # Duas acoes na mesma pagina, distinguidas por um campo oculto.
        # Sem ele, o formulario de contato e o do convite disputariam o
        # mesmo POST, e o erro de um apareceria no outro.
        if request.POST.get('action') == 'lead':
            return self._contato(request)

        form = InvitationCodeForm(request.POST)
        if not form.is_valid():
            return render(request, 'onboarding/landing.html', self._context(form=form))
        code = form.cleaned_data['code'].strip()
        invitation = peek_invitation(code)
        if invitation is None or invitation.purpose != InvitationPurpose.PLATFORM:
            form.add_error('code', 'Convite invalido, expirado ou ja utilizado.')
            return render(request, 'onboarding/landing.html', self._context(form=form))
        return redirect('onboarding:signup', token=code)

    def _contato(self, request):
        from tenancy import leads as leads_service
        from tenancy.models import Lead

        lead_form = LeadForm(request.POST)
        if leads_service.rate_limited(request):
            lead_form.add_error(
                None,
                'Recebemos varios pedidos deste endereco nos ultimos minutos. '
                f'Se for urgente, escreva direto para {settings.LEADS_EMAIL}.',
            )
            return render(request, 'onboarding/landing.html',
                          self._context(lead_form=lead_form), status=429)
        if not lead_form.is_valid():
            return render(request, 'onboarding/landing.html',
                          self._context(lead_form=lead_form), status=400)

        dados = lead_form.cleaned_data
        # Grava primeiro, avisa depois. Com o envio antes, o SMTP fora
        # significaria lead perdido -- e e a unica falha desta tela que
        # ninguem percebe, porque quem preencheu ve a mesma mensagem de
        # sucesso de sempre.
        lead = Lead.objects.create(
            name=dados['name'], email=dados['email'].lower(),
            phone=leads_service.normalize_phone(dados.get('phone')),
            clinic_name=(dados.get('clinic_name') or '').strip(),
            plan=dados.get('plan') or '',
            message=(dados.get('message') or '').strip(),
            source_ip=client_ip(request) or None,
            privacy_notice_version=leads_service.PRIVACY_NOTICE_VERSION,
        )
        record_audit_event(
            None, None, 'tenancy.lead_received', object_type='lead',
            object_id=lead.id, outcome='success',
            integrity_metadata={'plan': lead.plan},
        )
        leads_service.notify(lead)
        # Sucesso mesmo quando o aviso falha: do ponto de vista de quem
        # preencheu, o pedido **foi** recebido -- esta no banco. Dizer
        # "erro, tente de novo" faria a pessoa reenviar o que ja chegou.
        return render(request, 'onboarding/landing.html',
                      self._context(enviado=True, lead_nome=lead.name))


class ContractView(View):
    """O contrato de adesão em vigor, público.

    Sem login e sem convite de propósito. Três pessoas precisam deste
    endereço e nenhuma delas tem conta no momento em que precisa: quem
    está avaliando o produto, o advogado a quem ela vai mandar o texto, e
    quem já aderiu e quer reler o que assinou antes de entrar.

    Mostra sempre a versão corrente. Quem aceitou uma versão anterior tem
    a via no e-mail, com o hash do texto — e o console da instalação sabe
    qual versão cada clínica aceitou.
    """

    def get(self, request):
        from tenancy import contract

        return render(request, 'onboarding/contrato.html', {'contrato': contract})


class TermoTeleconsultaView(View):
    """O termo de consentimento do teleatendimento, público.

    Sem login e sem convite de propósito: o paciente recebe o link por e-mail,
    com o aviso de que participar da teleconsulta implica concordar com este
    termo, e precisa poder lê-lo antes do atendimento. É um termo **genérico**
    (sem nome de paciente, de clínica ou do médico) — a página é aberta, e o
    aceite é por participação, não por assinatura. A redação é da Dra. Karina
    Albuquerque Freua (OAB/SP nº 450.476); correção de texto passa por ela.
    """

    def get(self, request):
        return render(request, 'onboarding/termo_teleconsulta.html')


class OrganizationSignupView(View):
    def _invitation_or_none(self, token):
        invitation = peek_invitation(token)
        if invitation is None or invitation.purpose != InvitationPurpose.PLATFORM:
            return None
        return invitation

    def _plano_do_convite(self, invitation):
        """O que esta clínica vai ser, dito antes de ela existir.

        Passou a importar quando o cartão do plano Gratuito virou um botão
        que traz direto para cá: quem clicou escolheu um plano na tela
        anterior e precisa reconhecer a escolha aqui, ou a sensação é de
        ter sido levado para outro lugar. Vale igual para quem chega com
        um código combinado por telefone — ver o plano escrito é a
        confirmação de que o código é o certo.
        """
        from tenancy.limits import describe_limit
        from tenancy.plans import max_doctors, max_patients, plan_label

        if invitation.degustacao:
            from tenancy import degustacao

            plano = degustacao.PLANO_DEGUSTADO
            return {
                'degustacao': True,
                'rotulo': plan_label(plano),
                'pacientes': describe_limit(max_patients(plano)),
                'medicos': describe_limit(max_doctors(plano)),
                'dias': degustacao.DIAS,
                'teto_ia': degustacao.TETO_IA,
                'teto_sms': degustacao.TETO_SMS,
                'depois': plan_label(degustacao.PLANO_DEPOIS),
            }
        return {
            'rotulo': plan_label(invitation.plan),
            'pacientes': describe_limit(max_patients(invitation.plan)),
            'medicos': describe_limit(max_doctors(invitation.plan)),
        }

    def _contexto(self, invitation, form):
        """O que a tela precisa: o formulário, o plano e o contrato.

        O contrato vai **inteiro** na página, e não atrás de um link. Uma
        caixa de aceite que aponta para outro lugar é a forma clássica de
        um contrato de adesão ser considerado não informado (CDC, art.
        46): a pessoa clica em "aceito" sem que o texto lhe tenha sido
        apresentado. Rolar uma caixa é diferente de abrir outra aba.
        """
        from tenancy import contract

        return {
            'form': form,
            'plano': self._plano_do_convite(invitation) if invitation else None,
            'contrato': contract,
        }

    def get(self, request, token):
        invitation = self._invitation_or_none(token)
        if invitation is None:
            return render(request, 'onboarding/invitation_invalid.html', status=400)
        from tenancy import contract

        return render(request, 'onboarding/signup.html', self._contexto(
            invitation, OrganizationSignupForm(initial={'contract_version': contract.VERSAO}),
        ))

    #: Tentativas de cadastro por IP e por hora (revisão de 2026-11-02, S8).
    #: O convite do plano Gratuito é aberto, e sem teto ele servia para
    #: testar e-mails e documentos em série. Vinte é muito mais do que uma
    #: clínica erra preenchendo — e atrás de um NAT a conta é por prédio.
    LIMITE_POR_IP = 20

    def _excedeu_o_limite(self, request):
        from django.core.cache import cache

        chave = f'cadastro:{client_ip(request)}'
        try:
            cache.get_or_set(chave, 0, 3600)
            return cache.incr(chave) > self.LIMITE_POR_IP
        except Exception:                                   # noqa: BLE001
            return False

    def post(self, request, token):
        if self._invitation_or_none(token) is None:
            return render(request, 'onboarding/invitation_invalid.html', status=400)
        form = OrganizationSignupForm(request.POST)
        if self._excedeu_o_limite(request):
            form.is_valid()
            form.errors.clear()
            form.add_error(None, 'Muitas tentativas de cadastro a partir desta rede. Aguarde uma hora '
                                 'e tente de novo, ou fale conosco pelo formulário da página inicial.')
            return render(request, 'onboarding/signup.html', self._contexto(
                self._invitation_or_none(token), form,
            ), status=429)
        if not form.is_valid():
            from tenancy.views import registrar_email_descartavel

            registrar_email_descartavel(request, form, 'cadastro de clínica')
            return render(request, 'onboarding/signup.html', self._contexto(
                self._invitation_or_none(token), form,
            ))
        try:
            user, tenant, membership, aceite = accept_platform_invitation(
                token,
                email=form.cleaned_data['email'],
                password=form.cleaned_data['password'],
                legal_name=form.cleaned_data['legal_name'],
                trade_name=form.cleaned_data['trade_name'],
                documento=form.cleaned_data['documento'],
                # Quem aceitou, de onde e com qual navegador. É a prova do
                # aceite eletrônico, e ela só existe se for colhida no
                # instante — depois não há onde buscar.
                contract_ip=client_ip(request) if client_ip(request) != 'desconhecido' else None,
                contract_user_agent=request.META.get('HTTP_USER_AGENT', ''),
                contract_powers=form.cleaned_data['declare_powers'],
            )
        except InvalidInvitation:
            form.add_error(None, 'Convite inválido, expirado ou já utilizado.')
            return render(request, 'onboarding/signup.html', self._contexto(None, form))
        except InvitationEmailMismatch:
            form.add_error('email', 'Este convite foi emitido para outro e-mail. Use o mesmo e-mail '
                                    'informado na contratação.')
            return render(request, 'onboarding/signup.html', self._contexto(
                self._invitation_or_none(token), form,
            ))
        except EmailAlreadyRegistered:
            form.add_error('email', 'Este e-mail já possui conta. Faça login para vincular uma organização.')
            return render(request, 'onboarding/signup.html', self._contexto(
                self._invitation_or_none(token), form,
            ))
        except EmailDescartavel:
            from catalogs.descartaveis import MENSAGEM_RECUSA

            form.add_error('email', MENSAGEM_RECUSA)
            return render(request, 'onboarding/signup.html', self._contexto(
                self._invitation_or_none(token), form,
            ))
        except (ValidationError, IntegrityError):
            # O formulário já conferiu documento e e-mail; o que chega aqui
            # é a corrida (dois envios com o mesmo CNPJ/CPF ao mesmo tempo)
            # ou uma recusa do modelo que o formulário não antecipa. A
            # transação do serviço já foi desfeita e o convite não foi
            # gasto — antes, isto era erro 500.
            form.add_error(None, 'Não foi possível concluir o cadastro com estes dados. Confira o '
                                 'CNPJ ou CPF e o e-mail e tente de novo; se persistir, fale conosco.')
            return render(request, 'onboarding/signup.html', self._contexto(
                self._invitation_or_none(token), form,
            ))
        record_audit_event(
            user, tenant, 'tenancy.organization_created',
            object_type='tenant', object_id=tenant.id, outcome='success',
        )
        # A trilha guarda que houve aceite, de qual versão e de qual
        # texto. Não guarda o contrato: ele está em `tenancy/contract.py`,
        # versionado, e o hash daqui diz qual texto foi aceito.
        record_audit_event(
            user, tenant, 'tenancy.contract_accepted',
            object_type='contract_acceptance', object_id=aceite.id, outcome='success',
            integrity_metadata={'version': aceite.version, 'sha256': aceite.text_sha256},
        )
        # Fora da transação, de propósito: a criação da clínica não espera
        # o SMTP responder, e uma falha de e-mail não desfaz o aceite --
        # ela fica registrada em `email_error` e aparece no console.
        enviar_copia(aceite)
        copia_para_operacao(aceite)
        # Boas-vindas com o aviso que a clínica nova precisa ler primeiro:
        # ela nasce só com o responsável, e sem um usuário médico o
        # prontuário não abre. Mesma regra das duas cópias acima — falhar
        # não desfaz o cadastro.
        enviar_boas_vindas(tenant, user)
        auth_login(request, user)
        send_email_verification(user, request)
        return render(request, 'accounts/email_verification_sent.html')


class TematicaView(View):
    """Página de entrada da busca: uma área da neurologia ou um recurso.

    O conteúdo e o SEO saem de `base/paginas_seo.py` (via `base/seo.py`); a
    view só escolhe o item e as outras páginas do mesmo tipo, para os links
    internos — é por eles que o rastreador chega a todas, e o leitor que
    caiu numa área descobre as outras. Trazida do ProntDoc (lá, por
    especialidade); aqui, por área da neurologia.
    """

    tipo = 'area'

    def get(self, request, slug):
        from django.http import Http404

        from .paginas_seo import AREAS, RECURSOS, area, recurso

        item = area(slug) if self.tipo == 'area' else recurso(slug)
        if item is None:
            raise Http404
        return render(request, 'onboarding/tematica.html', {
            'item': item,
            'tipo': self.tipo,
            'areas': [p for p in AREAS if p['slug'] != slug],
            'recursos': [p for p in RECURSOS if p['slug'] != slug],
        })
