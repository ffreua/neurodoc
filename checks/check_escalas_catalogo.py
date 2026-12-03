"""O catálogo de escalas (`docs/specs/2026-12-03-escalas.md`), conferido com casos à mão.

1. **O catálogo**: toda escala ativa tem subárea e fonte; faixa só com fonte;
   o máximo declarado é a soma dos itens (média nos lados, uma alternativa,
   sem os itens sem pontos); as protegidas por direitos autorais estão fora
   (MEEM, Epworth, Pfeffer, MG-ADL, FOUR, RASS) e não gravam mais.
2. **As contas**, com casos calculados à mão: ALSFRS-R (domínios, 5a/5b),
   SARA (média dos lados), CHA₂DS₂-VASc, CHA₂DS₂-VA, HAS-BLED, ABCD², PHQ-9
   (pergunta de dificuldade fora do total), GDS-15 (respostas invertidas),
   Fahn-Tolosa-Marín (partes), AIMS (sem soma), TUG (número com limites).
3. **EDSS**: a sugestão em cada regra do formulário de Kurtzke, o grau 1
   cerebral fora do cálculo, a marcha definindo de 4,5 em diante, o alerta, e
   o passo registrado sendo o escolhido pelo médico.
4. **O registro**: guarda a versão e o texto de cada opção escolhida.
5. **O gráfico**: escala do roteiro (Glasgow pelo caminho do nó) entra; escala
   de decisão pontual (CHA₂DS₂-VASc) não.
6. **A tela**: a gaveta com busca e subáreas, sem as retiradas; o registro
   antigo de escala retirada continua visível; a sugestão do EDSS responde.

Roda dentro de uma transação desfeita.

    docker compose exec -T app python manage.py shell < checks/check_escalas_catalogo.py
"""
import uuid
from types import SimpleNamespace

from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from clinical.models import Encounter, EncounterKind, EncounterStatus, ExaminationFinding
from exams.edss import sugerir
from exams.loader import load_scales
from exams.models import ExamScale
from exams.recording import ValorInvalido, extract_scale
from exams.scoring import score
from patients.models import Patient, RegistrationStage
from tenancy.models import Membership, MembershipStatus, Tenant

failures = []


def confere(condicao, descricao, detalhe=''):
    print(f'  {"ok  " if condicao else "FALHA"}  {descricao}'
          + (f'  [{detalhe}]' if detalhe != '' and not condicao else ''))
    if not condicao:
        failures.append(descricao)


class Desfazer(Exception):
    pass


clinica = Tenant.objects.get(slug='demo-clinica-a')
medico = (
    Membership.objects.filter(tenant=clinica, status=MembershipStatus.ACTIVE, roles__contains=['doctor'])
    .select_related('user').order_by('created_at').first()
)
RETIRADAS = {'meem', 'epworth', 'pfeffer', 'mg_adl', 'four', 'rass'}


def escala(code):
    return ExamScale.objects.prefetch_related('items').get(tenant=clinica, code=code)


def resultado(code, valores):
    s = escala(code)
    return score(s, list(s.items.all()), {k: str(v) for k, v in valores.items()})


def grava(code, valores):
    s = escala(code)
    return extract_scale(s, {f'escala__{code}__{k}': str(v) for k, v in valores.items()}, f'escala__{code}')


try:
    with transaction.atomic():
        load_scales(clinica.id)

        print('=== 1. O catálogo ===')
        ativas = list(ExamScale.objects.filter(tenant=clinica, active=True).prefetch_related('items'))
        confere(len(ativas) >= 20, 'o catálogo tem as escalas novas', len(ativas))
        confere(all(s.area for s in ativas), 'toda escala ativa tem subárea',
                [s.code for s in ativas if not s.area])
        confere(all(s.source_note for s in ativas), 'toda escala ativa cita a fonte')
        sem_fonte = [s.code for s in ativas if s.bands and not s.band_source and s.code not in {'barthel', 'nihss'}]
        confere(not sem_fonte, 'faixa de interpretação só com fonte', sem_fonte)
        codigos_ativos = {s.code for s in ativas}
        confere(not (RETIRADAS & codigos_ativos), 'as protegidas estão fora do catálogo', RETIRADAS & codigos_ativos)
        confere(ExamScale.objects.filter(tenant=clinica, code__in=RETIRADAS).count() == len(RETIRADAS),
                'as retiradas continuam no banco (registros antigos legíveis)')
        for s in ativas:
            if s.calculo != 'soma' or s.max_score is None:
                continue
            grupos, alternativas = {}, set()
            for item in s.items.all():
                if item.sem_pontos:
                    continue
                if item.exclusive_group:
                    if item.exclusive_group in alternativas:
                        continue
                    alternativas.add(item.exclusive_group)
                if not item.options:
                    continue
                grupos.setdefault(item.score_group or item.code, []).append(max(float(o['value']) for o in item.options))
            soma = sum(sum(v) / len(v) for v in grupos.values())
            if grupos and abs(soma - s.max_score) > 1e-9:
                confere(False, f'{s.code}: máximo declarado é a soma dos itens', (s.max_score, soma))

        print('=== 2. As contas ===')
        normal = {i.code: 4 for i in escala('alsfrs_r').items.all() if i.code != 'talheres_gastrostomia'}
        r = resultado('alsfrs_r', normal)
        confere(r['total'] == 48 and r['complete'], 'ALSFRS-R normal = 48, completa só com o 5a', r)
        confere(r['dominios'] == {'bulbar': 12, 'fino': 12, 'grosso': 12, 'respiratorio': 12},
                'ALSFRS-R: quatro domínios de 12', r['dominios'])
        confere(r['band'] is None, 'ALSFRS-R sem faixa de gravidade inventada')
        com_gtt = dict(normal)
        com_gtt.pop('talheres')
        com_gtt['talheres_gastrostomia'] = 2
        r = resultado('alsfrs_r', com_gtt)
        confere(r['total'] == 46 and r['complete'], 'ALSFRS-R com o 5b no lugar do 5a = 46', r)
        try:
            grava('alsfrs_r', dict(normal, talheres_gastrostomia=4))
            confere(False, 'ALSFRS-R recusa 5a e 5b juntos')
        except ValorInvalido as exc:
            confere('alternativas' in str(exc), 'ALSFRS-R recusa 5a e 5b juntos, dizendo por quê', str(exc))

        sara = {i.code: 0 for i in escala('sara').items.all()}
        sara.update(perseguicao_dir=2, perseguicao_esq=1)
        confere(resultado('sara', sara)['total'] == 1.5, 'SARA: média dos lados (2 e 1 = 1,5)')

        # Mulher de 72 anos, hipertensa e diabética: 1 (65–74) + 1 (H) + 1 (D) + 1 (sexo) = 4.
        cha = {'ic': 0, 'has': 1, 'idade': 1, 'dm': 1, 'avc': 0, 'vascular': 0, 'sexo': 1}
        confere(resultado('cha2ds2_vasc', cha)['total'] == 4, 'CHA₂DS₂-VASc: mulher, 72, HAS, DM = 4')
        sem_sexo = {k: v for k, v in cha.items() if k != 'sexo'}
        r = resultado('cha2ds2_va', sem_sexo)
        confere(r['total'] == 3 and r['band'] == 'Anticoagulação recomendada', 'CHA₂DS₂-VA = 3, anticoagular', r)
        confere(resultado('cha2ds2_va', dict(sem_sexo, has=0, dm=0))['band'] == 'Considerar anticoagulação',
                'CHA₂DS₂-VA = 1, considerar')
        hb = {i.code: 0 for i in escala('has_bled').items.all()}
        confere(resultado('has_bled', hb)['band'] is None, 'HAS-BLED 0: sem faixa de alto risco')
        hb.update(hipertensao=1, idoso=1, farmacos=1)
        confere(resultado('has_bled', hb)['band'] == 'Alto risco de sangramento', 'HAS-BLED 3: alto risco')
        r = resultado('abcd2', {'idade': 1, 'pressao': 1, 'clinica': 2, 'duracao': 2, 'diabetes': 0})
        confere(r['total'] == 6 and r['band'].startswith('Alto risco'), 'ABCD²: 6 = alto risco (8,1%)', r)

        phq = {i.code: 0 for i in escala('phq9').items.all()}
        phq.update(interesse=3, deprimido=3, sono=2, cansaco=2, dificuldade=3)
        r = resultado('phq9', phq)
        confere(r['total'] == 10 and r['band'] == 'Moderada', 'PHQ-9 = 10 (moderada); a dificuldade fora do total', r)
        confere(r['expected'] == 9, 'PHQ-9 tem 9 itens que pontuam', r['expected'])
        gds = {i.code: 0 for i in escala('gds15').items.all()}
        confere(resultado('gds15', gds)['total'] == 0, 'GDS-15 tudo no valor 0')
        gds['satisfeito'] = 1  # "Não" à pergunta 1 pontua
        confere(resultado('gds15', gds)['total'] == 1, 'GDS-15: "Não" na pergunta 1 vale 1 ponto')
        opcao_nao = [o for o in escala('gds15').items.get(code='satisfeito').options if o['value'] == 1][0]
        confere(opcao_nao['label'].startswith('Não'), 'GDS-15: na pergunta 1 quem pontua é o "Não"', opcao_nao)

        ftm = {i.code: 4 for i in escala('ftm').items.all()}
        r = resultado('ftm', ftm)
        confere(r['total'] == 144 and r['dominios'] == {'a': 80, 'b': 36, 'c': 28}, 'FTM máximo 144 (A 80, B 36, C 28)', r)

        aims = {i.code: 0 for i in escala('aims').items.all()}
        aims.update(labios=3, gravidade_global=3, dentes=1)
        r = resultado('aims', aims)
        confere(r['total'] is None and r['principal'] == 3, 'AIMS não soma; o gráfico acompanha a gravidade global', r)
        confere(r['expected'] == 10, 'AIMS: os itens dentários não contam', r['expected'])

        achado = grava('tug', {'segundos': '12,5'})
        confere(achado['numeric_value'] == 12.5, 'TUG aceita "12,5" segundos', achado['numeric_value'])
        for ruim in ('-1', '9999', 'abc'):
            try:
                grava('tug', {'segundos': ruim})
                confere(False, f'TUG recusa "{ruim}"')
            except ValorInvalido:
                confere(True, f'TUG recusa "{ruim}"')

        print('=== 3. EDSS ===')
        zero = {'sf_piramidal': 0, 'sf_cerebelar': 0, 'sf_tronco': 0, 'sf_sensitivo': 0,
                'sf_intestino_bexiga': 0, 'sf_visual': 0, 'sf_cerebral': 0, 'deambulacao': 0}

        def passo(**mudancas):
            s = sugerir(dict(zero, **mudancas))
            return s['passo'] if s else None

        confere(passo() == 0.0, 'EDSS: tudo 0 e marcha livre = 0')
        confere(passo(sf_piramidal=1) == 1.0, 'EDSS: um SF grau 1 = 1,0')
        confere(passo(sf_piramidal=1, sf_sensitivo=1) == 1.5, 'EDSS: dois SF grau 1 = 1,5')
        confere(passo(sf_cerebral=1) == 0.0, 'EDSS: grau 1 cerebral (humor) não conta')
        confere(passo(sf_piramidal=2) == 2.0, 'EDSS: um SF grau 2 = 2,0')
        confere(passo(sf_piramidal=2, sf_cerebelar=2) == 2.5, 'EDSS: dois SF grau 2 = 2,5')
        confere(passo(sf_piramidal=2, sf_cerebelar=2, sf_tronco=2) == 3.0, 'EDSS: três SF grau 2 = 3,0')
        confere(passo(sf_piramidal=3) == 3.0, 'EDSS: um SF grau 3 = 3,0')
        confere(passo(sf_piramidal=3, sf_sensitivo=2) == 3.5, 'EDSS: um grau 3 e um grau 2 = 3,5')
        confere(passo(sf_piramidal=3, sf_sensitivo=3) == 3.5, 'EDSS: dois SF grau 3 = 3,5')
        cinco = dict(sf_piramidal=2, sf_cerebelar=2, sf_tronco=2, sf_sensitivo=2, sf_visual=2)
        confere(passo(**cinco) == 3.5, 'EDSS: cinco SF grau 2 = 3,5')
        confere(passo(sf_piramidal=4) == 4.0, 'EDSS: um SF grau 4 = 4,0')
        confere(passo(deambulacao=1) == 4.5, 'EDSS: cerca de 300 m = 4,5')
        confere(passo(deambulacao=2) == 5.0, 'EDSS: cerca de 200 m = 5,0')
        confere(passo(deambulacao=4) == 6.0, 'EDSS: apoio unilateral = 6,0')
        confere(passo(deambulacao=6) == 7.0, 'EDSS: cadeira de rodas, transfere-se só = 7,0')
        confere(passo(deambulacao=12) == 10.0, 'EDSS: óbito = 10')
        alerta = sugerir(dict(zero, sf_piramidal=5))
        confere(alerta['passo'] == 4.0 and alerta['alertas'], 'EDSS: grau 5 com marcha livre avisa', alerta)
        confere(sugerir({k: v for k, v in zero.items() if k != 'sf_visual'}) is None,
                'EDSS: sem todos os SF não há sugestão')
        achado = grava('edss', dict(zero, sf_piramidal=3, edss=3.5))
        confere(achado['numeric_value'] == 3.5 and achado['value_json']['sugestao']['passo'] == 3.0,
                'EDSS: registra o passo escolhido (3,5) e guarda a sugestão (3,0)', achado['value_json'].get('sugestao'))

        print('=== 4. O registro ===')
        achado = grava('alsfrs_r', normal)
        dados = achado['value_json']
        confere(dados['versao'] == escala('alsfrs_r').version == 2, 'o registro guarda a versão da escala', dados.get('versao'))
        confere(dados['rotulos'].get('fala', '').startswith('4 — Processo normal'),
                'o registro guarda o texto da opção escolhida', dados['rotulos'].get('fala'))

        print('=== 5. O gráfico ===')
        paciente = Patient.objects.create(
            tenant=clinica, full_name=f'PACIENTE ESCALAS {uuid.uuid4().hex[:6]}',
            registration_stage=RegistrationStage.COMPLETE, birth_date_unknown_reason='Roteiro.',
        )
        ontem = Encounter.objects.create(
            tenant=clinica, patient=paciente, physician_membership=medico, kind=EncounterKind.FREE_TEXT,
            occurred_at=timezone.now() - timezone.timedelta(days=30), status=EncounterStatus.FINALIZED,
            free_text='Primeira.',
        )
        hoje = Encounter.objects.create(
            tenant=clinica, patient=paciente, physician_membership=medico, kind=EncounterKind.FREE_TEXT,
            occurred_at=timezone.now(), status=EncounterStatus.IN_PROGRESS, free_text='Retorno.',
        )
        for enc, valor in ((ontem, 15), (hoje, 13)):
            ExaminationFinding.objects.create(
                tenant=clinica, encounter=enc, domain='consciencia', item_code='consciencia.escalas.glasgow',
                numeric_value=valor, qualifier=f'{valor}/15',
                value_json={'scale': 'glasgow', 'total': valor, 'complete': True, 'scores': {}},
            )
            dados_cha = grava('cha2ds2_vasc', cha)
            ExaminationFinding.objects.create(
                tenant=clinica, encounter=enc, domain='escalas', item_code='escala.cha2ds2_vasc',
                numeric_value=dados_cha['numeric_value'], qualifier=dados_cha['qualifier'],
                value_json=dados_cha['value_json'],
            )
        from clinical.series import _escalas

        series = _escalas(SimpleNamespace(tenant_id=clinica.id), paciente)
        confere('escala:glasgow' in series and len(series['escala:glasgow']['pontos']) == 2,
                'Glasgow aplicada pelo roteiro entra no gráfico', list(series))
        confere(series.get('escala:glasgow', {}).get('maior_pior') is False, 'o gráfico sabe que na Glasgow subir é melhor')
        confere('escala:cha2ds2_vasc' not in series, 'CHA₂DS₂-VASc (decisão pontual) fica fora do gráfico')

        print('=== 6. A tela ===')
        cliente = Client(SERVER_NAME='localhost')
        cliente.force_login(medico.user)
        sessao = cliente.session
        sessao['tenant_id'] = str(clinica.id)
        sessao.save()
        ExaminationFinding.objects.create(
            tenant=clinica, encounter=hoje, domain='escalas', item_code='escala.meem',
            numeric_value=27, qualifier='27/30', value_json={'scale': 'meem', 'name': 'MEEM', 'total': 27, 'complete': True},
        )
        html = cliente.get(reverse('clinical:detail', args=[hoje.id])).content.decode()
        confere('id="nd-escalas"' in html and 'data-nd-escala-busca' in html, 'a gaveta com a busca')
        confere('Distúrbios do movimento' in html and 'Neuroimunologia' in html, 'as subáreas na gaveta')
        confere('Fahn-Tolosa-Marín' in html and 'CHA₂DS₂-VASc' in html, 'as escalas novas na gaveta')
        confere('id="scale-meem"' not in html and 'id="scale-epworth"' not in html, 'as retiradas não se aplicam')
        confere('27/30' in html and 'retirada do catálogo' in html, 'o MEEM antigo continua visível no atendimento')
        confere('Anterior: 15/15' in html, 'o cartão da Glasgow mostra a aplicação anterior (seguimento)')
        r = cliente.post(reverse('clinical:record-scale', args=[hoje.id, 'meem']), {'escala__meem__orientacao_temporal': '5'})
        confere(r.status_code == 404, 'gravar escala retirada: 404', r.status_code)
        r = cliente.get(reverse('clinical:edss-sugestao') + '?' + '&'.join(f'{k}={v}' for k, v in dict(zero, sf_piramidal=2).items()))
        confere(r.status_code == 200 and r.json()['sugestao']['passo'] == 2.0, 'a sugestão do EDSS responde à tela', r.content[:120])
        anonimo = Client(SERVER_NAME='localhost').get(reverse('clinical:edss-sugestao'))
        confere(anonimo.status_code in (302, 403, 404), 'a sugestão exige login', anonimo.status_code)

        raise Desfazer
except Desfazer:
    pass

print('\n== a vitrine diz o que o catálogo tem ==')
import yaml as _yaml
from pathlib import Path as _Path
from django.conf import settings as _settings
from base import content as _content
_dados = _yaml.safe_load((_Path(_settings.BASE_DIR) / 'exams' / 'data' / 'escalas.yaml').read_text(encoding='utf-8'))
_lista = _dados['scales'] if isinstance(_dados, dict) and 'scales' in _dados else _dados
_ativas = {e['code'] for e in _lista if e.get('active', True)}
confere(_content.escalas_codigos() == _ativas, 'a lista da vitrine é exatamente a das escalas ativas',
        f'sobra {sorted(_content.escalas_codigos() - _ativas)}, falta {sorted(_ativas - _content.escalas_codigos())}')
confere(_content.escalas_total() == len(_ativas), 'o número anunciado é o do catálogo', _content.escalas_total())
_nomes = set(_content.escalas_nomes())
confere(all(n in _nomes for n in _content.ESCALAS_DESTAQUE), 'os selos de destaque estão na lista')
_vitrine = Client(SERVER_NAME='localhost').get('/').content.decode()
_recurso = Client(SERVER_NAME='localhost').get('/recursos/escalas-neurologicas/').content.decode()
for _texto, _onde in ((_vitrine, 'a página de vendas'), (_recurso, 'a página das escalas')):
    confere(f'{len(_ativas)} escalas' in _texto or f'>{len(_ativas)}<' in _texto, f'{_onde} com o número do catálogo')
    for _fora in ('MEEM', 'Epworth', 'Pfeffer', 'MG-ADL', 'RASS', 'Mini-exame', '14 escalas', 'Catorze', 'Quatorze'):
        confere(_fora not in _texto, f'{_onde} sem "{_fora}"')
confere('Fahn-Tolosa-Marín' in _recurso and 'EDSS' in _recurso, 'a página das escalas lista as novas')

if failures:
    print(f'\nFALHA: {len(failures)} verificação(ões): ' + '; '.join(failures))
    raise SystemExit(1)
print('\nOK: o catálogo só com escalas livres, as contas conferem com os casos à mão, o EDSS sugere\n'
      '    pelo formulário de Kurtzke e registra o passo do médico, e o gráfico e a tela seguem.')
