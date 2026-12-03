"""Financeiro, relatórios, TISS e exames por unidade (Entrega 3 de `docs/specs/2026-12-02-unidades.md`).

O que este roteiro tenta quebrar:

1. **O filtro do financeiro** (E3-2): sem nada, a clínica inteira; com a
   unidade, só as cobranças e os pagamentos dela; o id de outra clínica ou
   ilegível vira "todas"; e olhar uma unidade não troca a unidade atual de
   ninguém (a sessão fica como estava).
2. **As planilhas**: recortadas pela unidade, com a coluna "Unidade" no fim.
3. **Os Indicadores**: dinheiro, atendidos e atendimentos da unidade; a
   carteira ativa da clínica (E3-5); o aviso da tela.
4. **O Dashboard**: a carteira de uma unidade é quem passou por ela; a
   unidade de outra clínica é ignorada; o mailing não muda com a unidade.
5. **O acervo**: a unidade em cada atendimento, só com duas ou mais.
6. **O TISS**: o credenciamento do prestador da unidade; o de qualquer
   unidade quando não há o dela; o de **outra** unidade nunca sozinho; a guia
   sem unidade como antes; e o formulário só com as unidades desta clínica.
7. **A agenda de exames**: a unidade no cadastro do equipamento.
8. **Uma unidade, nada muda** (E3-1): sem seletor, sem coluna nova.

Tudo em duas clínicas criadas aqui, numa transação desfeita.
"""
import datetime
import uuid
from decimal import Decimal

from django.conf import settings as dj_settings

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice

from accounts.models import User
from agenda_exames.forms import RecursoForm
from clinical.models import Encounter, EncounterKind, EncounterStatus
from finance.models import ChargeKind, Payment, Receivable, ReceivableStatus
from patients.models import HealthPlan, Insurer, Patient, PatientCoverage, PatientStatus, RegistrationStage
from reporting import acervo, operations, painel, patients as rp
from scheduling.models import Appointment, AppointmentStatus, AppointmentType
from tenancy import unidades
from tenancy.context import AccessContext
from tenancy.models import Membership, MembershipStatus, Role, Tenant, Unidade
from tenancy.permissions import capabilities_for
from tiss.forms import PrestadorForm
from tiss.guias import _credenciamento_para
from tiss.models import Credenciamento, Prestador

falhas = []


def conferir(rotulo, ok, detalhe=''):
    print(f'  {"ok   " if ok else "FALHA"} {rotulo}{(" — " + str(detalhe)) if detalhe and not ok else ""}')
    if not ok:
        falhas.append(rotulo + (f' ({detalhe})' if detalhe else ''))


class Desfazer(Exception):
    pass


hoje = timezone.localdate()
inicio = hoje.replace(day=1)


def nova_clinica(nome):
    return Tenant.objects.create(legal_name=nome, slug=f'unr-{uuid.uuid4().hex[:10]}',
                                 cpf=str(uuid.uuid4().int)[:11])


def nova_pessoa(rotulo, tenant, papeis):
    user = User.objects.create_user(email=f'{rotulo}-{uuid.uuid4().hex[:6]}@example.com',
                                    password='Roteiro#2026-unr', first_name=rotulo.capitalize())
    user.email_verified_at = timezone.now()
    user.save(update_fields=['email_verified_at'])
    TOTPDevice.objects.create(user=user, confirmed=True, name='roteiro')
    vinculo = Membership.objects.create(tenant=tenant, user=user, roles=papeis,
                                        status=MembershipStatus.ACTIVE, activated_at=timezone.now())
    return user, vinculo


def paciente(tenant, nome):
    return Patient.objects.create(
        tenant=tenant, full_name=nome, birth_date_unknown_reason='Roteiro de verificação.',
        status=PatientStatus.ACTIVE, registration_stage=RegistrationStage.COMPLETE,
    )


_slot = [0]


def horario(tenant, pac, vinculo, unidade):
    _slot[0] += 1
    ini = timezone.make_aware(datetime.datetime.combine(hoje, datetime.time(7, 0))) + datetime.timedelta(minutes=31 * _slot[0])
    fim = ini + datetime.timedelta(minutes=30)
    return Appointment.objects.create(
        tenant=tenant, patient=pac, physician_membership=vinculo, unidade=unidade, starts_at=ini,
        ends_at=fim, occupied_range=(ini, fim), status=AppointmentStatus.CHECKED_IN,
        type=AppointmentType.FIRST_VISIT,
    )


def cobranca(tenant, pac, valor, appointment):
    return Receivable.objects.create(
        tenant=tenant, patient=pac, appointment=appointment, charge_kind=ChargeKind.CONSULTATION,
        fee_snapshot={'payment_category': 'private'},
        expected_amount=Decimal(valor), charged_amount=Decimal(valor),
        due_date=hoje, competence_date=hoje, status=ReceivableStatus.PAID,
    )


def sessao(user, tenant):
    c = Client()
    c.force_login(user)
    s = c.session
    s['tenant_id'] = str(tenant.id)
    s.save()
    return c


def escopo_de(vinculo, **params):
    ctx = AccessContext(
        user_id=vinculo.user_id, tenant_id=vinculo.tenant_id, membership_id=vinculo.id,
        permissions=frozenset(vinculo.roles), request_id=uuid.uuid4(),
        capabilities=capabilities_for(vinculo.roles, clinically_enabled=True, ai_contracted=False),
    )
    return painel.resolver_escopo(ctx, params)


try:
    with transaction.atomic():
        A = nova_clinica('Clínica das Unidades nos Relatórios')
        B = nova_clinica('Outra Clínica de Uma Unidade')
        dona, v_dona = nova_pessoa('donaunr', A, [Role.OWNER, Role.DOCTOR])
        dono_b, v_b = nova_pessoa('donobunr', B, [Role.OWNER, Role.DOCTOR])
        principal = unidades.principal(A.id)
        principal_b = unidades.principal(B.id)
        moema = Unidade.objects.create(tenant=A, nome='Moema', city='São Paulo', state='SP')
        p1 = paciente(A, 'PACIENTE UNR CENTRO')
        p2 = paciente(A, 'PACIENTE UNR MOEMA')
        pb = paciente(B, 'PACIENTE UNR OUTRA')
        h1 = horario(A, p1, v_dona, principal)
        h2 = horario(A, p2, v_dona, moema)
        hb = horario(B, pb, v_b, principal_b)
        r1 = cobranca(A, p1, '100.00', h1)
        r2 = cobranca(A, p2, '250.00', h2)
        rb = cobranca(B, pb, '777.00', hb)
        agora = timezone.now()
        for r in (r1, r2, rb):
            Payment.objects.create(tenant=r.tenant, receivable=r, amount=r.charged_amount,
                                   paid_at=agora, method='Pix')
        for pac, onde, h in ((p1, principal, h1), (p2, moema, h2)):
            Encounter.objects.create(
                tenant=A, patient=pac, physician_membership=v_dona, appointment=h, unidade=onde,
                occurred_at=h.starts_at, status=EncounterStatus.FINALIZED,
                kind=EncounterKind.FREE_TEXT, free_text='Roteiro das unidades nos relatórios.',
            )

        print('=== 0. a cobrança nasce com a unidade da origem ===')
        conferir('a do centro na principal', Receivable.objects.get(id=r1.id).unidade_id == principal.id)
        conferir('a de Moema em Moema', Receivable.objects.get(id=r2.id).unidade_id == moema.id)

        print('=== 1. o filtro do financeiro ===')
        c = sessao(dona, A)
        url = reverse('finance:overview')
        todas = c.get(url).content.decode()
        conferir('sem filtro, as duas unidades', 'PACIENTE UNR CENTRO' in todas and 'PACIENTE UNR MOEMA' in todas)
        conferir('o seletor aparece com "Todas as unidades"', 'name="unidade"' in todas and 'Todas as unidades' in todas)
        conferir('e diz de qual unidade é cada cobrança', '>Moema</span>' in todas)
        so_moema = c.get(url, {'unidade': str(moema.id)}).content.decode()
        conferir('com Moema, só a cobrança de Moema',
                 'PACIENTE UNR MOEMA' in so_moema and 'PACIENTE UNR CENTRO' not in so_moema)
        conferir('e o link da planilha leva a unidade', f'unidade={moema.id}' in so_moema)
        for rotulo, valor in (('de outra clínica', str(principal_b.id)), ('ilegível', 'lixo'),
                              ('vazio', '')):
            pagina = c.get(url, {'unidade': valor}).content.decode()
            conferir(f'id {rotulo} vira "todas"',
                     'PACIENTE UNR CENTRO' in pagina and 'PACIENTE UNR MOEMA' in pagina)
        conferir('nada da outra clínica', 'PACIENTE UNR OUTRA' not in todas and '777,00' not in todas)
        conferir('olhar Moema não troca a unidade atual',
                 c.session.get(unidades.CHAVE_DA_SESSAO) != str(moema.id),
                 c.session.get(unidades.CHAVE_DA_SESSAO))
        detalhe = c.get(reverse('finance:receivable-detail', args=[r2.id])).content.decode()
        conferir('o detalhe da cobrança diz a unidade', 'Unidade: <strong class="text-dark">Moema</strong>' in detalhe)

        print('=== 2. as planilhas ===')
        for nome in ('finance:export-competence', 'finance:export-cash'):
            csv_todas = c.get(reverse(nome)).content.decode('utf-8-sig')
            csv_moema = c.get(reverse(nome), {'unidade': str(moema.id)}).content.decode('utf-8-sig')
            cabecalho = csv_todas.splitlines()[0].split(';')
            conferir(f'{nome}: "Unidade" é a última coluna', cabecalho[-1] == 'Unidade', cabecalho)
            conferir(f'{nome}: com Moema, só Moema',
                     'PACIENTE UNR MOEMA' in csv_moema and 'PACIENTE UNR CENTRO' not in csv_moema)
            linha = next((l for l in csv_moema.splitlines() if 'PACIENTE UNR MOEMA' in l), '')
            conferir(f'{nome}: a linha termina com a unidade', linha.endswith(';Moema'), linha)

        print('=== 3. os Indicadores ===')
        conferir('receita: clínica 350, Moema 250',
                 (operations.revenue_by_competence(A, inicio, hoje),
                  operations.revenue_by_competence(A, inicio, hoje, unidade=moema))
                 == (Decimal('350.00'), Decimal('250.00')))
        conferir('caixa: clínica 350, principal 100',
                 (operations.cash_received(A, inicio, hoje),
                  operations.cash_received(A, inicio, hoje, unidade=principal))
                 == (Decimal('350.00'), Decimal('100.00')))
        conferir('atendidos por tipo: 2 na clínica, 1 em Moema',
                 (operations.atendidos_por_tipo(A, inicio, hoje)['first_visit'],
                  operations.atendidos_por_tipo(A, inicio, hoje, unidade=moema)['first_visit']) == (2, 1))
        conferir('pacientes atendidos: 2 na clínica, 1 em Moema',
                 (rp.patients_seen(A, inicio, hoje), rp.patients_seen(A, inicio, hoje, unidade=moema)) == (2, 1))
        conferir('receita por tipo em Moema fecha com a receita de Moema',
                 operations.receita_por_tipo(A, inicio, hoje, unidade=moema)['total'] == Decimal('250.00'))
        falta = rp.no_show_rate(A, inicio, hoje, unidade=moema)
        conferir('a taxa de falta de Moema conta só o horário de Moema', falta['completed'] == 1, falta)
        tela = c.get('/app/reporting/', {'start': inicio.isoformat(), 'end': hoje.isoformat(),
                                         'unidade': str(moema.id)}).content.decode()
        conferir('a tela diz a unidade e que a carteira é da clínica',
                 'unidade <strong>Moema</strong>' in tela and 'carteira ativa e a idade são da clínica inteira' in tela)
        conferir('a carteira ativa continua da clínica (2)', 'counter">2<' in tela)

        print('=== 4. o Dashboard ===')
        e_todas = escopo_de(v_dona)
        e_moema = escopo_de(v_dona, unidade=str(moema.id))
        e_forjado = escopo_de(v_dona, unidade=str(principal_b.id))
        conferir('o escopo traz a unidade e as opções', e_moema.unidade == moema and len(e_moema.unidades) == 2)
        conferir('a unidade de outra clínica é ignorada', e_forjado.unidade is None)
        conferir('a carteira de Moema é quem passou por ela',
                 set(painel.carteira(e_moema).values_list('id', flat=True)) == {p2.id})
        conferir('e a da clínica, os dois', painel.carteira(e_todas).count() == 2)
        conferir('atendimentos e novos de Moema',
                 painel.resumo(e_moema)['carteira'] == 1)
        e_med_moema = escopo_de(v_dona, unidade=str(moema.id), medico=str(v_dona.id))
        e_med = escopo_de(v_dona, medico=str(v_dona.id))
        conferir('o mailing não muda com a unidade',
                 painel.contatos_com_consentimento(e_med_moema).count()
                 == painel.contatos_com_consentimento(e_med).count())
        pagina = c.get(reverse('reporting:painel'), {'unidade': str(moema.id)}).content.decode()
        conferir('a tela tem o seletor e diz a unidade',
                 'id="nd-painel-unidade"' in pagina and 'unidade <strong>Moema</strong>' in pagina)

        print('=== 5. o acervo ===')
        linhas_a = {l['paciente']: l for l in acervo.atendimentos_rows(A.id)}
        conferir('cada atendimento diz a unidade',
                 linhas_a['PACIENTE UNR MOEMA'].get('unidade') == 'Moema'
                 and linhas_a['PACIENTE UNR CENTRO'].get('unidade') == principal.nome, linhas_a.keys())
        md = acervo.atendimentos_markdown(acervo.atendimentos_rows(A.id))
        md = md if isinstance(md, str) else (md.decode() if isinstance(md, bytes) else ''.join(md))
        conferir('o Markdown diz a unidade', '· Moema*' in md)

        print('=== 6. o TISS ===')
        operadora = Insurer.objects.create(tenant=A, name='OPERADORA ROTEIRO UNR', ans_registration='368253')
        plano = HealthPlan.objects.create(tenant=A, insurer=operadora, name='PLANO ROTEIRO UNR')
        cobertura = PatientCoverage.objects.create(tenant=A, patient=p1, plan=plano, member_number='0182D0001',
                                                   starts_on=datetime.date(2020, 1, 1))
        geral = Prestador.objects.create(tenant=A, nome='CLINICA GERAL UNR', cnpj='69887146000105', cnes='1111111')
        de_moema = Prestador.objects.create(tenant=A, nome='CLINICA MOEMA UNR', cnpj='69887146000105',
                                            cnes='2222222', unidade=moema)
        c_geral = Credenciamento.objects.create(tenant=A, prestador=geral, operadora=operadora,
                                                codigo_na_operadora='0001', versao='4.03.00')
        c_moema = Credenciamento.objects.create(tenant=A, prestador=de_moema, operadora=operadora,
                                                codigo_na_operadora='0002', versao='4.03.00')
        escolhe = lambda u: _credenciamento_para(A.id, cobertura, hoje, unidade_id=u)  # noqa: E731
        conferir('horário de Moema: o credenciamento de Moema', escolhe(moema.id) == c_moema)
        conferir('horário da principal: o de qualquer unidade', escolhe(principal.id) == c_geral)
        conferir('guia sem unidade com dois: pendência, como antes', escolhe(None) is None)
        Credenciamento.objects.filter(id=c_geral.id).update(ativo=False)
        conferir('só o de Moema ativo: a principal fica com a pendência (CNES de outro endereço)',
                 escolhe(principal.id) is None)
        conferir('e Moema continua com o dela', escolhe(moema.id) == c_moema)
        conferir('e a guia sem unidade usa o único, como antes', escolhe(None) == c_moema)
        form_a = PrestadorForm(tenant_id=A.id)
        conferir('o prestador pergunta a unidade, só desta clínica',
                 'unidade' in form_a.fields
                 and set(form_a.fields['unidade'].queryset.values_list('id', flat=True)) == {principal.id, moema.id})
        forjado = PrestadorForm({'nome': 'X', 'tipo_pessoa': 'PJ', 'cnpj': '69887146000105', 'cnes': '',
                                 'unidade': str(principal_b.id), 'ativo': 'on'}, tenant_id=A.id)
        conferir('unidade de outra clínica recusada no formulário',
                 not forjado.is_valid() and 'unidade' in forjado.errors, forjado.errors)
        conferir('a clínica de uma unidade não vê o campo', 'unidade' not in PrestadorForm(tenant_id=B.id).fields)
        inicio_tiss = c.get(reverse('tiss:inicio'))
        if inicio_tiss.status_code == 200:
            conferir('a lista de prestadores diz a unidade', '>Moema</span>' in inicio_tiss.content.decode())

        print('=== 7. a agenda de exames ===')
        form_r = RecursoForm(tenant_id=A.id)
        conferir('o equipamento pergunta a unidade, obrigatória, a principal sugerida',
                 'unidade' in form_r.fields and form_r.fields['unidade'].required
                 and form_r.fields['unidade'].initial == principal.id)
        conferir('a clínica de uma unidade não vê o campo', 'unidade' not in RecursoForm(tenant_id=B.id).fields)

        print('=== 8. uma unidade, nada muda ===')
        cb = sessao(dono_b, B)
        fin_b = cb.get(url).content.decode()
        conferir('financeiro sem seletor', 'name="unidade"' not in fin_b and 'PACIENTE UNR OUTRA' in fin_b)
        for nome in ('finance:export-competence', 'finance:export-cash'):
            cab = cb.get(reverse(nome)).content.decode('utf-8-sig').splitlines()[0]
            conferir(f'{nome}: sem a coluna Unidade', 'Unidade' not in cab, cab)
        ind_b = cb.get('/app/reporting/').content.decode()
        conferir('Indicadores sem seletor e com o aviso de sempre',
                 'name="unidade"' not in ind_b and 'todos os valores são desta clínica apenas' in ind_b)
        conferir('Dashboard sem seletor', 'nd-painel-unidade' not in cb.get(reverse('reporting:painel')).content.decode())
        conferir('acervo sem a chave da unidade', all('unidade' not in l for l in acervo.atendimentos_rows(B.id)))
        conferir('o escopo sem opções', escopo_de(v_b).unidades == ())

        raise Desfazer
except Desfazer:
    pass

print('---')
if falhas:
    for f in falhas:
        print('FALHA:', f)
    print(f'{len(falhas)} FALHA(S):')
    raise SystemExit(1)
print('OK: financeiro, planilhas, Indicadores, Dashboard, acervo, TISS e exames por unidade;')
print('    e a clínica de uma unidade sem nada novo.')
