"""A agenda por unidade (Entrega 2 de `docs/specs/2026-12-02-unidades.md`).

O que este roteiro tenta quebrar, com um médico que atende em duas unidades:

1. **A grade de cada unidade**: só as regras dela; a célula diz de que
   unidade é; sem unidade, a grade de antes, inteira.
2. **Publicar**: a grade que cruza a de outra unidade é recusada dizendo
   qual (o médico não está em dois lugares); "Substituir" numa unidade
   **não** encerra a grade da outra; a grade nasce na unidade escolhida.
3. **Marcar**: a célula decide o lugar; o encaixe fora da grade fica na
   unidade de quem marca; remarcar para a célula de outra unidade troca o
   lugar.
4. **Incluir e excluir horário** gravam a unidade da célula.
5. **As telas**: a semana e o dia com o seletor e o nome da unidade em
   "todas"; a unidade escolhida fica na sessão; o balcão de uma unidade só
   lista os dela; a lista de médicos segue a atuação; a configuração de
   horários pede a unidade; a clínica de uma unidade não vê nada disso.
6. **Os feriados** sugeridos pelas cidades das unidades em que o médico
   tem grade.

Tudo numa transação desfeita.
"""
from datetime import datetime, time, timedelta
from types import SimpleNamespace

from django.conf import settings as dj_settings

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from patients.models import Patient
from scheduling import publishing, services
from scheduling.availability import day_grid
from scheduling.models import (
    AppointmentType, AvailabilityRule, Holiday, HolidayScope, ScheduleBlock, ScheduleBlockKind,
)
from tenancy import unidades
from tenancy.models import AtuacaoNaUnidade, Membership, MembershipStatus, Tenant, Unidade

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
hoje = timezone.localdate()


def vinculo(tenant, papel):
    return (
        Membership.objects.filter(tenant=tenant, status=MembershipStatus.ACTIVE, roles__contains=[papel])
        .select_related('user').order_by('created_at').first()
    )


medico = next(
    m for m in Membership.objects.filter(
        tenant=clinica_a, status=MembershipStatus.ACTIVE, roles__contains=['doctor'],
    ).order_by('created_at')
    if AvailabilityRule.objects.filter(physician_membership=m, ends_on__isnull=True).exists()
)
outro_medico = (
    Membership.objects.filter(tenant=clinica_a, status=MembershipStatus.ACTIVE, roles__contains=['doctor'])
    .exclude(id=medico.id).select_related('user').first()
)
secretaria = vinculo(clinica_a, 'secretary')
contexto = SimpleNamespace(tenant_id=clinica_a.id, user_id=secretaria.user_id)
pacientes = list(Patient.objects.filter(tenant=clinica_a).order_by('created_at')[:2])


def sessao(membro, tenant):
    cliente = Client()
    cliente.force_login(membro.user)
    s = cliente.session
    s['tenant_id'] = str(tenant.id)
    s.save()
    return cliente


def proximo(dia_da_semana, a_partir):
    dia = a_partir
    while dia.weekday() != dia_da_semana:
        dia += timedelta(days=1)
    return dia


def as_(dia, hora, minuto=0):
    return timezone.make_aware(datetime.combine(dia, time(hora, minuto)))


try:
    with transaction.atomic():
        principal = unidades.principal(clinica_a.id)
        moema = Unidade.objects.create(
            tenant=clinica_a, nome='Moema', address_line='Av. Ibirapuera, 2000',
            city='Santos', state='SP', phone='(13) 3333-0000',
        )
        regra = AvailabilityRule.objects.filter(physician_membership=medico, ends_on__isnull=True).first()
        ocupados = set(
            AvailabilityRule.objects.filter(physician_membership=medico)
            .filter(publishing.models_ends_on_ok(hoje)).values_list('weekday', flat=True)
        )
        livre = next(d for d in range(5) if d not in ocupados)
        dia_principal = proximo(regra.weekday, hoje + timedelta(days=21))
        dia_moema = proximo(livre, hoje + timedelta(days=21))

        print('=== 1. Publicar em Moema, e a grade de cada unidade ===')
        base = {
            'weekdays': [str(livre)], 'starts_on': hoje, 'ends_on': None,
            'local_start': time(9, 0), 'local_end': time(12, 0), 'slot_minutes': 30,
            'buffer_minutes': 0, 'replace_existing': False, 'pausas': [], 'unidade': moema,
        }
        criadas = publishing.publish_weekly_schedule(contexto, medico, base)['created']
        confere(len(criadas) == 1 and criadas[0].unidade_id == moema.id, 'a grade nasce na unidade escolhida')
        celulas = day_grid(medico.id, dia_moema)
        confere(celulas and all(c['unidade_id'] == moema.id for c in celulas),
                'cada célula diz que é de Moema')
        confere(day_grid(medico.id, dia_moema, unidade_id=principal.id) == [],
                'a grade da principal não tem as células de Moema')
        confere(day_grid(medico.id, dia_principal, unidade_id=moema.id) == [],
                'a grade de Moema não tem as células da principal')
        confere(day_grid(medico.id, dia_principal), 'sem unidade, a grade de antes (a principal continua)')

        print('=== 2. Sobreposição e substituir ===')
        try:
            with transaction.atomic():
                publishing.publish_weekly_schedule(contexto, medico, dict(
                    base, weekdays=[str(regra.weekday)], local_start=regra.local_start,
                    local_end=(datetime.combine(hoje, regra.local_start) + timedelta(hours=1)).time(),
                ))
            confere(False, 'grade que cruza a de outra unidade é recusada')
        except publishing.RegraSobreposta as exc:
            confere(f'unidade {principal.nome}' in str(exc) and 'duas unidades' in str(exc),
                    'grade que cruza a de outra unidade é recusada, dizendo qual', str(exc))
        fim = regra.local_end
        publishing.publish_weekly_schedule(contexto, medico, dict(
            base, weekdays=[str(regra.weekday)], local_start=fim,
            local_end=time(min(fim.hour + 1, 23), 0), replace_existing=True,
        ))
        regra.refresh_from_db()
        confere(regra.ends_on is None, '"Substituir" em Moema não encerrou a grade da principal', regra.ends_on)

        print('=== 3. Marcar e remarcar ===')
        celula_moema = next(c for c in day_grid(medico.id, dia_moema) if c['status'] == 'free')
        em_moema = services.reserve_from_grid(
            contexto, pacientes[0], medico, celula_moema['start'], AppointmentType.FOLLOW_UP,
        )
        confere(em_moema.unidade_id == moema.id, 'marcar na célula de Moema grava Moema')
        celula_p = next(c for c in day_grid(medico.id, dia_principal, unidade_id=principal.id)
                        if c['status'] == 'free')
        na_principal = services.reserve_from_grid(
            contexto, pacientes[1], medico, celula_p['start'], AppointmentType.FOLLOW_UP, unidade=moema,
        )
        confere(na_principal.unidade_id == principal.id,
                'a célula vence a unidade de quem marca (marcou na grade da principal)')
        encaixe = services.reserve_from_grid(
            contexto, pacientes[1], medico, as_(dia_moema, 21), AppointmentType.FOLLOW_UP,
            is_overbook=True, override_reason='Roteiro', override_by=secretaria, unidade=moema,
        )
        confere(encaixe.unidade_id == moema.id, 'o encaixe fora da grade fica na unidade de quem marca')
        livres_moema = [c for c in day_grid(medico.id, dia_moema) if c['status'] == 'free']
        alvo = livres_moema[-1]
        remarcado = services.reschedule_appointment(
            contexto, na_principal, alvo['start'], alvo['start'] + timedelta(minutes=30),
            secretaria.user_id, conferir_grade=False,
        )
        confere(remarcado.unidade_id == moema.id, 'remarcar para a célula de Moema troca o lugar')

        print('=== 4. Incluir e excluir horário ===')
        extra = services.include_extra_hours(contexto, medico, dia_moema, time(14, 0), 2, unidade=moema)
        confere(extra is not None and extra.unidade_id == moema.id, 'o horário incluído fica em Moema')
        livre_para_excluir = next(c for c in day_grid(medico.id, dia_moema) if c['status'] == 'free')
        excluido = services.remove_free_slot(contexto, medico, livre_para_excluir['start'])
        confere(excluido is not None and excluido.unidade_id == livre_para_excluir['unidade_id'],
                'o horário excluído leva a unidade da célula')
        ferias = services.create_block(
            contexto, medico, ScheduleBlockKind.VACATION, as_(dia_moema + timedelta(days=60), 0),
            as_(dia_moema + timedelta(days=61), 0), unidade=moema,
        )
        confere(ferias.unidade_id is None, 'férias continuam do médico, mesmo pedindo uma unidade')

        print('=== 5. As telas ===')
        cliente = sessao(secretaria, clinica_a)
        url = reverse('scheduling:week')
        r = cliente.get(url, {'physician': str(medico.id), 'date': dia_moema.isoformat(), 'unidade': str(moema.id)})
        confere(r.status_code == 200 and cliente.session.get(unidades.CHAVE_DA_SESSAO) == str(moema.id),
                'escolher a unidade na barra a deixa na sessão')
        corpo = r.content.decode()
        confere('id="unidade-picker"' in corpo and 'Todas as unidades' in corpo, 'a barra tem o seletor')
        r = cliente.get(url, {'physician': str(medico.id), 'date': dia_moema.isoformat(), 'unidade': 'todas'})
        corpo = r.content.decode()
        confere('<option value="todas" selected>' in corpo, '"todas" fica marcado')
        confere(corpo.count('>Moema</span>') >= 1, 'em "todas", a célula diz a unidade')
        dia = cliente.get(reverse('scheduling:day'), {'physician': str(medico.id), 'date': dia_moema.isoformat(),
                                                       'unidade': 'todas'}).content.decode()
        confere('Moema' in dia, 'o dia em "todas" também diz a unidade')
        confere(f'unidade=todas' in corpo, 'a navegação preserva o "todas"')

        balcao = cliente.get(reverse('scheduling:desk'), {'date': dia_moema.isoformat(),
                                                           'unidade': str(principal.id)}).content.decode()
        # Pelo id do horário, e não pelo nome: o nome pode estar no sino do
        # cabeçalho (um aviso de entrega), e a pergunta é a lista do balcão.
        confere(str(em_moema.id) not in balcao, 'o balcão da principal não lista o horário de Moema')
        balcao = cliente.get(reverse('scheduling:desk'), {'date': dia_moema.isoformat(),
                                                           'unidade': str(moema.id)}).content.decode()
        confere(str(em_moema.id) in balcao, 'o balcão de Moema lista o horário de Moema')
        balcao = cliente.get(reverse('scheduling:desk'), {'date': dia_moema.isoformat(),
                                                           'unidade': 'todas'}).content.decode()
        confere(str(em_moema.id) in balcao and 'Moema' in balcao, 'o balcão de todas lista e diz onde')

        if outro_medico is not None:
            AtuacaoNaUnidade.objects.create(tenant=clinica_a, membership=outro_medico, unidade=principal)
            pagina = cliente.get(url, {'unidade': str(moema.id)}).content.decode()
            confere(f'value="{outro_medico.id}"' not in pagina,
                    'o médico que atua só na principal não aparece na agenda de Moema')
            pagina = cliente.get(url, {'unidade': str(principal.id)}).content.decode()
            confere(f'value="{outro_medico.id}"' in pagina, 'e aparece na da principal')

        config = cliente.get(reverse('scheduling:settings'), {'physician': str(medico.id)}).content.decode()
        confere('id="grade-unidade"' in config and '>Moema</span>' in config,
                'Configurar horários pede a unidade e diz a de cada grade')
        r = cliente.post(reverse('scheduling:publish-schedule', args=[medico.id]), {
            'weekdays': [str(livre)], 'local_start': '15:00', 'local_end': '16:00', 'slot_minutes': '30',
            'buffer_minutes': '0', 'starts_on': hoje.isoformat(), 'horizon': '', 'unidade': str(moema.id),
        })
        confere(r.status_code == 302 and AvailabilityRule.objects.filter(
            physician_membership=medico, weekday=livre, local_start=time(15, 0), unidade=moema).exists(),
            'publicar pela tela grava a unidade escolhida', r.status_code)

        b_membro = vinculo(clinica_b, 'secretary') or vinculo(clinica_b, 'owner')
        pagina_b = sessao(b_membro, clinica_b).get(url).content.decode()
        confere('unidade-picker' not in pagina_b and 'grade-unidade' not in pagina_b,
                'a clínica de uma unidade não vê seletor de unidade')

        print('=== 6. Os feriados ===')
        Holiday.objects.create(
            tenant=clinica_a, date=dia_moema, name='Aniversário de Santos (roteiro)',
            scope=HolidayScope.MUNICIPAL, city='Santos', recurring=False, source='manual',
        )
        nomes = [h['name'] for h in publishing.holidays_to_review(contexto, medico, dia_moema, dia_moema)]
        confere('Aniversário de Santos (roteiro)' in nomes,
                'o feriado da cidade de Moema é sugerido a quem tem grade em Moema', nomes)

        raise Desfazer
except Desfazer:
    pass

print()
if failures:
    print(f'FALHOU: {len(failures)} verificação(ões)')
    for falha in failures:
        print(f'  - {falha}')
    raise SystemExit(1)
print('OK: a agenda por unidade se sustenta')
