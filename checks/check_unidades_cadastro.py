"""O cadastro das unidades (Entrega 2 de `docs/specs/2026-12-02-unidades.md`).

O que este roteiro tenta quebrar:

1. **A tela**: só o responsável abre; a secretária leva 404; o item no menu.
2. **Criar**: o nome repetido (em outra caixa), o CNPJ de outra empresa (outra
   raiz), o CNES torto — recusados no campo, sem gravar; a trilha sem o valor.
3. **O limite do plano** (decisão D1): três no Completo, uma no Básico; a
   quarta recusada pela tela e pelo serviço; arquivar libera a vaga e
   reativar acima do limite é recusado; o desvio negociado vence o plano.
4. **A principal**: trocar move o endereço da identidade da clínica junto
   (escrita dupla); a principal não se arquiva; a unidade com grade ou
   horário futuro não se arquiva, e a recusa diz o que falta.
5. **Onde atua**: gravar uma, todas (é o mesmo que nenhuma), unidade de outra
   clínica recusada; e a atuação **não** restringe acesso (D2).
6. **A unidade atual**: o seletor só com duas ou mais; trocar por POST, nunca
   por GET; id de outra clínica ignorado; a troca de clínica a esquece; o
   padrão de quem atua numa só.
7. **O nome ao paciente** (D6): "Clínica — Unidade" só com duas ou mais.

Tudo numa transação desfeita.
"""
from types import SimpleNamespace

from django.conf import settings as dj_settings

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from tenancy import unidades
from tenancy.limits import PlanLimitReached, unidade_status
from tenancy.models import AtuacaoNaUnidade, ClinicProfile, Membership, MembershipStatus, Tenant, Unidade

failures = []


def confere(condicao, descricao, detalhe=''):
    print(f'  {"ok  " if condicao else "FALHA"}  {descricao}'
          + (f'  [{detalhe}]' if detalhe and not condicao else ''))
    if not condicao:
        failures.append(descricao)


class Desfazer(Exception):
    pass


clinica_a = Tenant.objects.get(slug='demo-clinica-a')
clinica_b = Tenant.objects.get(slug='demo-clinica-b')


def vinculo(tenant, papel):
    return (
        Membership.objects.filter(tenant=tenant, status=MembershipStatus.ACTIVE, roles__contains=[papel])
        .select_related('user').order_by('created_at').first()
    )


dono = vinculo(clinica_a, 'owner')
secretaria = vinculo(clinica_a, 'secretary')
contexto = SimpleNamespace(tenant_id=clinica_a.id, user_id=dono.user_id)


def sessao(membro, tenant):
    cliente = Client()
    cliente.force_login(membro.user)
    s = cliente.session
    s['tenant_id'] = str(tenant.id)
    s.save()
    return cliente


DADOS = {
    'nome': 'Moema', 'address_line': 'Av. Ibirapuera, 2000', 'address_district': 'Moema',
    'city': 'São Paulo', 'state': 'sp', 'postal_code': '04029100',
    'phone': '(11) 5555-0000', 'email': 'moema@clinica-exemplo.com.br', 'cnpj': '', 'cnes': '',
}

try:
    with transaction.atomic():
        clinica_a.plan = 'complete'
        clinica_a.unidade_limit_override = None
        clinica_a.save(update_fields=['plan', 'unidade_limit_override'])
        principal = unidades.principal(clinica_a.id)
        cliente = sessao(dono, clinica_a)

        print('=== 1. A tela ===')
        resposta = cliente.get(reverse('tenancy:unidades'))
        confere(resposta.status_code == 200 and principal.nome in resposta.content.decode(),
                'o responsável abre e vê a principal', resposta.status_code)
        confere(reverse('tenancy:unidades') in cliente.get(reverse('tenancy:team')).content.decode(),
                'o item Unidades no menu de Organização')
        confere(sessao(secretaria, clinica_a).get(reverse('tenancy:unidades')).status_code == 404,
                'a secretária leva 404')

        print('=== 2. Criar ===')
        resposta = cliente.post(reverse('tenancy:unidades'), DADOS)
        moema = Unidade.objects.filter(tenant=clinica_a, nome='Moema').first()
        confere(resposta.status_code == 302 and moema is not None, 'criada pela tela', resposta.status_code)
        confere(moema is not None and moema.state == 'SP' and not moema.principal,
                'a UF em maiúsculas, e não nasce principal')
        trilha = AuditEvent.objects.filter(action='tenancy.unidade_criada', object_id=moema.id).first()
        confere(trilha is not None and 'Ibirapuera' not in str(trilha.integrity_metadata),
                'a trilha registra a criação sem o endereço')
        resposta = cliente.post(reverse('tenancy:unidades'), dict(DADOS, nome='MOEMA'))
        confere(resposta.status_code == 200 and 'Já existe uma unidade com este nome' in resposta.content.decode(),
                'nome repetido em outra caixa recusado no formulário')
        resposta = cliente.post(reverse('tenancy:unidades'), dict(DADOS, nome='Outra empresa', cnpj='11.222.333/0001-81'))
        confere(resposta.status_code == 200 and 'O CNPJ da unidade precisa ter a mesma raiz' in resposta.content.decode()
                and not Unidade.objects.filter(tenant=clinica_a, nome='Outra empresa').exists(),
                'CNPJ de outra raiz recusado, sem gravar')
        resposta = cliente.post(reverse('tenancy:unidades'), dict(DADOS, nome='Cnes torto', cnes='123'))
        confere(resposta.status_code == 200 and 'sete dígitos' in resposta.content.decode(),
                'CNES com menos de sete dígitos recusado')
        # Pela tela, com máscara, como se digita: a mesma raiz da clínica.
        resposta = cliente.post(reverse('tenancy:unidades'), dict(DADOS, nome='Filial', cnpj='11.444.777/0002-42'))
        filial = Unidade.objects.filter(tenant=clinica_a, nome='Filial').first()
        confere(resposta.status_code == 302 and filial is not None and filial.cnpj == '11444777000242',
                'CNPJ de filial com a mesma raiz aceito com máscara, gravado sem ela', resposta.status_code)
        if filial is not None:
            unidades.arquivar(contexto, filial)

        print('=== 3. O limite do plano ===')
        confere(unidade_status(clinica_a).limit == 3, 'o Completo permite três', unidade_status(clinica_a).limit)
        terceira = unidades.criar(contexto, dict(DADOS, nome='Terceira', address_line='Rua 3'))
        resposta = cliente.post(reverse('tenancy:unidades'), dict(DADOS, nome='Quarta'))
        confere(resposta.status_code == 200 and 'permite até 3' in resposta.content.decode()
                and not Unidade.objects.filter(tenant=clinica_a, nome='Quarta').exists(),
                'a quarta recusada pela tela, sem gravar')
        try:
            unidades.criar(contexto, dict(DADOS, nome='Quarta'))
            confere(False, 'a quarta recusada pelo serviço')
        except PlanLimitReached:
            confere(True, 'a quarta recusada pelo serviço')
        unidades.arquivar(contexto, terceira)
        quarta = unidades.criar(contexto, dict(DADOS, nome='Quarta'))
        confere(quarta.ativa, 'arquivar libera a vaga')
        try:
            unidades.reativar(contexto, Unidade.objects.get(id=terceira.id))
            confere(False, 'reativar acima do limite recusado')
        except PlanLimitReached:
            confere(True, 'reativar acima do limite recusado')
        clinica_a.unidade_limit_override = 5
        clinica_a.save(update_fields=['unidade_limit_override'])
        confere(unidade_status(clinica_a).limit == 5, 'o desvio negociado vence o plano')
        unidades.reativar(contexto, Unidade.objects.get(id=terceira.id))
        confere(Unidade.objects.get(id=terceira.id).ativa, 'com o desvio, reativa')
        confere(unidade_status(clinica_b).limit == 1, 'o Básico permite uma')
        try:
            unidades.criar(SimpleNamespace(tenant_id=clinica_b.id, user_id=dono.user_id), dict(DADOS))
            confere(False, 'a segunda do Básico recusada')
        except PlanLimitReached as exc:
            confere('unidades' in str(exc), 'a segunda do Básico recusada, dizendo "unidades"', str(exc))

        print('=== 4. A principal ===')
        resposta = cliente.post(reverse('tenancy:unidade-acao', args=[moema.id, 'principal']))
        moema.refresh_from_db()
        principal.refresh_from_db()
        confere(moema.principal and not principal.principal, 'Moema passa a ser a principal')
        identidade = cliente.get(reverse('tenancy:clinic')).content.decode()
        confere('Av. Ibirapuera, 2000' in identidade and '(11) 5555-0000' in identidade,
                'a tela de Identidade passa a mostrar o endereço da nova principal')
        resposta = cliente.post(reverse('tenancy:unidade-acao', args=[moema.id, 'arquivar']), follow=True)
        confere('principal não se arquiva' in resposta.content.decode() and Unidade.objects.get(id=moema.id).ativa,
                'a principal não se arquiva, e a tela diz por quê')
        resposta = cliente.post(reverse('tenancy:unidade-acao', args=[principal.id, 'arquivar']), follow=True)
        corpo = resposta.content.decode()
        confere('ainda tem' in corpo and Unidade.objects.get(id=principal.id).ativa,
                'a unidade com grade e horário não se arquiva, e a recusa diz o que falta')
        confere(cliente.get(reverse('tenancy:unidade-acao', args=[moema.id, 'principal'])).status_code in (404, 405),
                'as ações não aceitam GET')
        cliente.post(reverse('tenancy:unidade-acao', args=[principal.id, 'principal']))
        resposta = cliente.post(reverse('tenancy:unidade-editar', args=[principal.id]),
                                dict(DADOS, nome=principal.nome, address_line='Rua Nova, 10', phone='(11) 4000-0000'))
        identidade = cliente.get(reverse('tenancy:clinic')).content.decode()
        confere(resposta.status_code == 302 and 'Rua Nova, 10' in identidade
                and '(11) 4000-0000' in identidade,
                'editar a principal pela tela de Unidades aparece na tela de Identidade')
        outra = Unidade.objects.filter(tenant=clinica_b).first()
        confere(cliente.get(reverse('tenancy:unidade-editar', args=[outra.id])).status_code == 404,
                'a unidade de outra clínica em 404')

        print('=== 5. Onde atua ===')
        url = reverse('tenancy:atuacao', args=[secretaria.id])
        cliente.post(url, {'unidades': [str(moema.id)]})
        confere(list(AtuacaoNaUnidade.objects.filter(membership=secretaria).values_list('unidade_id', flat=True))
                == [moema.id], 'gravada uma unidade')
        todas = [str(u.id) for u in unidades.ordenadas(clinica_a.id)]
        cliente.post(url, {'unidades': todas})
        confere(not AtuacaoNaUnidade.objects.filter(membership=secretaria).exists(),
                'marcar todas é o mesmo que nenhuma (não grava)')
        resposta = cliente.post(url, {'unidades': [str(outra.id)]}, follow=True)
        confere('Unidade desconhecida' in resposta.content.decode()
                and not AtuacaoNaUnidade.objects.filter(membership=secretaria).exists(),
                'unidade de outra clínica recusada')
        cliente.post(url, {'unidades': [str(moema.id)]})
        cliente_sec = sessao(secretaria, clinica_a)
        confere(cliente_sec.get(reverse('scheduling:week')).status_code == 200,
                'a secretária de Moema continua abrindo a agenda (D2: não restringe)')

        print('=== 6. A unidade atual ===')
        pagina = cliente_sec.get(reverse('scheduling:desk')).content.decode()
        confere('Unidade atual' in pagina, 'o seletor aparece com duas ou mais')
        confere('<option value="%s" selected>' % moema.id in pagina,
                'quem atua só em Moema abre em Moema')
        r = cliente_sec.post(reverse('tenancy:trocar-unidade'), {'unidade_id': str(principal.id), 'next': '/app/scheduling/desk/'})
        confere(r.status_code == 302 and cliente_sec.session.get(unidades.CHAVE_DA_SESSAO) == str(principal.id),
                'trocar por POST grava na sessão e volta para onde estava', r.status_code)
        confere(cliente_sec.get(reverse('tenancy:trocar-unidade')).status_code == 404, 'trocar por GET não existe')
        cliente_sec.post(reverse('tenancy:trocar-unidade'), {'unidade_id': str(outra.id)})
        confere(cliente_sec.session.get(unidades.CHAVE_DA_SESSAO) == str(principal.id),
                'id de outra clínica ignorado')
        r = cliente_sec.post(reverse('tenancy:trocar-unidade'), {'unidade_id': str(moema.id), 'next': 'https://evil.example/'})
        confere(r.status_code == 302 and 'evil.example' not in r['Location'], 'o next de fora do site é ignorado')
        b_sec = vinculo(clinica_b, 'secretary') or vinculo(clinica_b, 'owner')
        confere('Unidade atual' not in sessao(b_sec, clinica_b).get(reverse('scheduling:desk')).content.decode(),
                'a clínica de uma unidade não vê seletor')
        from accounts.services import switch_tenant

        requisicao = SimpleNamespace(session={'tenant_id': str(clinica_a.id), unidades.CHAVE_DA_SESSAO: str(moema.id)},
                                     user=secretaria.user)
        if Membership.objects.filter(user=secretaria.user, tenant=clinica_b, status=MembershipStatus.ACTIVE).exists():
            switch_tenant(requisicao, str(clinica_b.id))
            confere(unidades.CHAVE_DA_SESSAO not in requisicao.session, 'trocar de clínica esquece a unidade')
        else:
            print('  --    a secretária não atende na clínica B; a troca de clínica é conferida pelo código')

        print('=== 7. O nome ao paciente (D6) ===')
        nome = clinica_a.trade_name or clinica_a.legal_name
        confere(unidades.nome_para_paciente(clinica_a, moema) == f'{nome} — Moema', 'com várias: "Clínica — Unidade"')
        confere(unidades.nome_para_paciente(clinica_a, moema, 10) == nome[:10], 'o corte come a unidade primeiro')
        nome_b = clinica_b.trade_name or clinica_b.legal_name
        confere(unidades.nome_para_paciente(clinica_b, unidades.principal(clinica_b.id)) == nome_b,
                'com uma: o nome de sempre')

        raise Desfazer
except Desfazer:
    pass

print()
if failures:
    print(f'FALHOU: {len(failures)} verificação(ões)')
    for falha in failures:
        print(f'  - {falha}')
    raise SystemExit(1)
print('OK: o cadastro das unidades se sustenta')
