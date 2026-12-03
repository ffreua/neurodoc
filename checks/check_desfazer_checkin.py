"""Desfazer o check-in feito por engano (2026-12-01).

O caso real: a paciente pré-cadastrada como primeira vez já tinha ficha, a
secretária fez o check-in, e o horário ficou preso — depois da chegada não
se cancela, não se troca o paciente nem o tipo, porque a cobrança já nasceu.

O roteiro tenta quebrar o desfazer:

1. o caminho feliz: volta a "Agendado", a cobrança da chegada **sai** (não
   fica cancelada presa ao horário), a trilha registra sem nome, e depois
   dá para trocar o paciente, trocar o tipo, fazer o check-in de novo — com
   a cobrança **recalculada** — e cancelar;
2. as recusas, sem mudar nada: pagamento lançado (e a tela levando à
   cobrança), ajuste, repasse, nota fiscal, atendimento aberto no
   prontuário, "em atendimento", agendado;
3. a ação `unconfirm` não serve de atalho para voltar do check-in (a volta
   não entrou em `ALLOWED_TRANSITIONS`);
4. a recusa de cancelar quem chegou diz o caminho, em português;
5. a rota: só POST, outra clínica em 404, o botão no balcão e no modal.

Tudo dentro de uma transação desfeita no fim.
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

from audit.models import AuditEvent
from clinical.models import Encounter, EncounterKind, EncounterStatus
from finance.models import FeeSchedule, FinancialAdjustment, Payment, PaymentCategory, Receivable
from finance.payments import record_payment
from patients.models import Patient, PatientStatus, RegistrationStage
from scheduling import services
from scheduling.models import ALLOWED_TRANSITIONS, Appointment, AppointmentStatus, AppointmentType
from tenancy.models import Membership, MembershipStatus, Tenant

falhas = []


def conferir(rotulo, obtido, esperado):
    ok = obtido == esperado
    print(f'  {"ok " if ok else "FALHA"}  {rotulo:66} -> {obtido}')
    if not ok:
        falhas.append(f'{rotulo}: esperado {esperado}, obtido {obtido}')


class Desfazer(Exception):
    pass


tenant = Tenant.objects.get(slug='demo-clinica-a')
outra = Tenant.objects.exclude(id=tenant.id).filter(slug__startswith='demo-').first()
hoje = timezone.localdate()


def vinculo_de(t, papel):
    return Membership.objects.filter(
        tenant=t, status=MembershipStatus.ACTIVE, roles__contains=[papel],
    ).select_related('user').order_by('user__email').first()


medico = vinculo_de(tenant, 'doctor')
secretaria = vinculo_de(tenant, 'secretary')


def so_da_outra():
    """Um vínculo ativo na outra clínica. Pode ser a mesma pessoa (a secretária
    da demonstração atende nas duas): o que separa as clínicas é a clínica
    aberta na sessão, e a sessão abre a outra."""
    if outra is None:
        return None
    return Membership.objects.filter(
        tenant=outra, status=MembershipStatus.ACTIVE,
    ).select_related('user').order_by('user__email').first()


def paciente(nome):
    return Patient.objects.create(
        tenant=tenant, full_name=f'{nome} {uuid.uuid4().hex[:6]}',
        birth_date=datetime.date(1970, 5, 5), registration_stage=RegistrationStage.COMPLETE,
        status=PatientStatus.ACTIVE,
    )


_minuto = [0]


def marcar(pac, tipo=AppointmentType.FIRST_VISIT, status=AppointmentStatus.SCHEDULED):
    # Encaixe, para não depender da grade; um minuto diferente por horário.
    _minuto[0] += 1
    inicio = timezone.now().replace(second=0, microsecond=0) + datetime.timedelta(minutes=_minuto[0])
    fim = inicio + datetime.timedelta(minutes=30)
    return Appointment.objects.create(
        tenant=tenant, patient=pac, physician_membership=medico,
        starts_at=inicio, ends_at=fim, occupied_range=(inicio, fim),
        status=status, type=tipo, is_overbook=True, override_reason='Roteiro de verificacao',
        override_by=medico,
    )


def chegou(pac, tipo=AppointmentType.FIRST_VISIT):
    a = marcar(pac, tipo)
    services.check_in(a, secretaria.user_id)
    a.refresh_from_db()
    return a


def cobrancas(a):
    return list(Receivable.objects.filter(tenant=tenant, appointment=a))


def recusa(a):
    """Tenta desfazer; devolve a mensagem da recusa, ou '' se desfez."""
    try:
        with transaction.atomic():
            services.undo_check_in(a, secretaria.user_id)
    except services.CheckInNaoDesfeito as exc:
        return str(exc)
    return ''


try:
    with transaction.atomic():
        # Preços próprios por tipo, para o check-in refeito provar que a
        # cobrança é recalculada (e não reaproveitada).
        for tipo, valor in ((AppointmentType.FIRST_VISIT, '700.00'), (AppointmentType.FOLLOW_UP, '450.00')):
            FeeSchedule.objects.create(
                tenant=tenant, physician=medico, payment_category=PaymentCategory.PRIVATE,
                appointment_type=tipo, gross_amount=Decimal(valor), doctor_share_amount=Decimal('100.00'),
                # Até amanhã: os horários nascem minutos depois de agora, e perto
                # da meia-noite de Brasília já caem no dia seguinte.
                effective_from=hoje, effective_to=hoje + datetime.timedelta(days=1),
            )

        print('\n1. O caminho feliz: o check-in some e o horário volta a se mexer')
        duplicado = paciente('ROTEIRO PRE CADASTRO DUPLICADO')
        verdadeiro = paciente('ROTEIRO FICHA VERDADEIRA')
        a = chegou(duplicado)
        antes = cobrancas(a)
        conferir('o check-in criou uma cobrança de 700', [str(c.charged_amount) for c in antes], ['700.00'])
        versao = a.row_version
        services.undo_check_in(a, secretaria.user_id)
        a.refresh_from_db()
        conferir('volta a agendado', a.status, AppointmentStatus.SCHEDULED)
        conferir('a versão do horário anda', a.row_version, versao + 1)
        conferir('a cobrança da chegada saiu do banco', Receivable.objects.filter(id=antes[0].id).exists(), False)
        trilha = AuditEvent.objects.filter(action='scheduling.appointment_check_in_undone', object_id=a.id).first()
        conferir('a trilha registra o desfazer', trilha is not None, True)
        conferir('a trilha aponta a cobrança apagada',
                 trilha and trilha.integrity_metadata.get('receivable_ids'), [str(antes[0].id)])
        fin = AuditEvent.objects.filter(action='finance.receivable_deleted_by_check_in_undo',
                                        object_id=antes[0].id).first()
        conferir('a trilha do financeiro guarda valor e situação',
                 fin and (fin.integrity_metadata.get('charged_amount'), fin.integrity_metadata.get('status')),
                 ('700.00', 'pending'))
        conferir('nenhum nome de paciente na trilha',
                 'ROTEIRO' in str(trilha.integrity_metadata) + str(fin.integrity_metadata), False)

        a = services.change_appointment_patient(
            type('Ctx', (), {'tenant_id': tenant.id})(), a, verdadeiro, 'Pré-cadastro duplicado', secretaria.user_id,
        )
        conferir('depois dá para trocar o paciente', a.patient_id, verdadeiro.id)
        a = services.change_appointment_type(
            type('Ctx', (), {'tenant_id': tenant.id})(), a, AppointmentType.FOLLOW_UP, secretaria.user_id,
        )
        conferir('e o tipo', a.type, AppointmentType.FOLLOW_UP)
        services.check_in(a, secretaria.user_id)
        depois = cobrancas(a)
        conferir('o check-in refeito cobra de novo, uma vez', len(depois), 1)
        conferir('pelo tipo e paciente novos (450, do seguimento)',
                 depois and (str(depois[0].charged_amount), depois[0].patient_id), ('450.00', verdadeiro.id))
        conferir('a cobrança nova não é a antiga', depois and depois[0].id != antes[0].id, True)

        b = chegou(paciente('ROTEIRO CANCELA'))
        services.undo_check_in(b, secretaria.user_id)
        services.cancel_appointment(b, secretaria.user_id, reason='Marcado por engano')
        b.refresh_from_db()
        conferir('e cancelar libera o horário', b.status, AppointmentStatus.CANCELLED)

        z = marcar(paciente('ROTEIRO ZERO'))
        FeeSchedule.objects.filter(tenant=tenant, physician=medico, effective_from=hoje,
                                   appointment_type=AppointmentType.FIRST_VISIT).update(gross_amount=0)
        services.check_in(z, secretaria.user_id)
        conferir('a cobrança de valor zero nasce quitada', [c.status for c in cobrancas(z)], ['paid'])
        conferir('e mesmo assim se desfaz (não há pagamento)', recusa(z), '')
        FeeSchedule.objects.filter(tenant=tenant, physician=medico, effective_from=hoje,
                                   appointment_type=AppointmentType.FIRST_VISIT).update(gross_amount=700)

        print('\n2. As recusas não mudam nada')
        p = chegou(paciente('ROTEIRO PAGO'))
        record_payment(cobrancas(p)[0], Decimal('700.00'), 'PIX', secretaria.user_id)
        msg = recusa(p)
        conferir('pagamento lançado recusa', 'pagamento lançado (R$ 700,00)' in msg, True)
        p.refresh_from_db()
        conferir('e o horário continua com check-in', p.status, AppointmentStatus.CHECKED_IN)
        conferir('e a cobrança e o pagamento ficam',
                 (len(cobrancas(p)), Payment.objects.filter(receivable__appointment=p).count()), (1, 1))

        aj = chegou(paciente('ROTEIRO AJUSTE'))
        FinancialAdjustment.objects.create(
            tenant=tenant, receivable=cobrancas(aj)[0], type='discount', amount=Decimal('10.00'),
            reason='Roteiro', approved_by=secretaria,
        )
        conferir('desconto lançado recusa', 'desconto' in recusa(aj), True)

        rp = chegou(paciente('ROTEIRO REPASSE'))
        Receivable.objects.filter(appointment=rp).update(doctor_share_paid_at=timezone.now())
        conferir('repasse feito recusa', 'repasse' in recusa(rp), True)

        nf = chegou(paciente('ROTEIRO NOTA'))
        Receivable.objects.filter(appointment=nf).update(fiscal_document_number='123')
        conferir('nota fiscal recusa', 'nota fiscal' in recusa(nf), True)

        at = chegou(paciente('ROTEIRO ATENDIDO'))
        Encounter.objects.create(
            tenant=tenant, patient=at.patient, physician_membership=medico, appointment=at,
            occurred_at=at.starts_at, kind=EncounterKind.FREE_TEXT, status=EncounterStatus.DRAFT,
        )
        conferir('atendimento aberto no prontuário recusa', 'prontuário' in recusa(at), True)
        at.refresh_from_db()
        conferir('e a cobrança fica', len(cobrancas(at)), 1)

        em = chegou(paciente('ROTEIRO EM ATENDIMENTO'))
        services.start_appointment(em, medico.user_id)
        conferir('"em atendimento" recusa', 'só o check-in' in recusa(em), True)
        ag = marcar(paciente('ROTEIRO AGENDADO'))
        conferir('"agendado" recusa', 'só o check-in' in recusa(ag), True)

        print('\n3. A ação de desfazer a confirmação não é atalho')
        conferir('check-in continua só com a ida para o atendimento',
                 ALLOWED_TRANSITIONS[AppointmentStatus.CHECKED_IN], {AppointmentStatus.IN_PROGRESS})
        ch = chegou(paciente('ROTEIRO ATALHO'))
        try:
            services.transition_appointment(ch, AppointmentStatus.SCHEDULED, secretaria.user_id)
            atalho = 'passou'
        except services.IllegalTransition:
            atalho = 'recusado'
        conferir('unconfirm num check-in é recusado', atalho, 'recusado')
        conferir('e a cobrança fica', len(cobrancas(ch)), 1)

        print('\n4. Cancelar quem chegou: a recusa ensina o caminho')
        try:
            services.cancel_appointment(ch, secretaria.user_id)
            texto = ''
        except services.IllegalTransition as exc:
            texto = str(exc)
        conferir('em português, pelos rótulos', '"check-in feito"' in texto and 'checked_in' not in texto, True)
        conferir('e aponta o desfazer', 'Desfazer o check-in' in texto, True)

        print('\n5. A rota e as telas')
        sec = Client()
        sec.force_login(secretaria.user)
        sessao = sec.session
        sessao['tenant_id'] = str(tenant.id)
        sessao.save()
        tela = chegou(paciente('ROTEIRO TELA'))
        rota = reverse('scheduling:action', args=[tela.id, 'desfazer-check-in'])
        conferir('GET não desfaz', sec.get(rota).status_code in (404, 405), True)
        tela.refresh_from_db()
        conferir('e o horário continua com check-in', tela.status, AppointmentStatus.CHECKED_IN)
        r = sec.post(rota, {'return_to': reverse('scheduling:desk')})
        tela.refresh_from_db()
        conferir('POST desfaz e volta à agenda', (r.status_code, tela.status), (302, AppointmentStatus.SCHEDULED))

        pago = chegou(paciente('ROTEIRO TELA PAGO'))
        cobranca = cobrancas(pago)[0]
        record_payment(cobranca, Decimal('700.00'), 'PIX', secretaria.user_id)
        r = sec.post(reverse('scheduling:action', args=[pago.id, 'desfazer-check-in']),
                     {'return_to': reverse('scheduling:desk')})
        conferir('com pagamento, a tela leva à cobrança',
                 r.status_code == 302 and str(cobranca.id) in r['Location'], True)

        if outra is not None:
            alheio = Client()
            sec_outra = so_da_outra()
            if sec_outra is not None:
                alheio.force_login(sec_outra.user)
                s2 = alheio.session
                s2['tenant_id'] = str(outra.id)
                s2.save()
                ch2 = chegou(paciente('ROTEIRO OUTRA CLINICA'))
                r = alheio.post(reverse('scheduling:action', args=[ch2.id, 'desfazer-check-in']))
                ch2.refresh_from_db()
                conferir('outra clínica em 404, sem desfazer',
                         (r.status_code, ch2.status), (404, AppointmentStatus.CHECKED_IN))

        balcao = chegou(paciente('ROTEIRO BALCAO'))
        # O dia do próprio horário, e não `hoje`: ele nasce minutos depois de
        # agora, e às 23h59 de Brasília já é amanhã (o roteiro reprovou assim
        # em 2026-12-02, sem nada mudar no balcão).
        dia_do_balcao = timezone.localtime(balcao.starts_at).date()
        pagina = sec.get(reverse('scheduling:desk') + f'?date={dia_do_balcao:%Y-%m-%d}').content.decode()
        conferir('o balcão oferece desfazer, com a pergunta',
                 reverse('scheduling:action', args=[balcao.id, 'desfazer-check-in']) in pagina
                 and 'Desfazer o check-in de' in pagina, True)
        semana = sec.get(reverse('scheduling:week') + f'?physician={medico.id}&date={dia_do_balcao:%Y-%m-%d}').content.decode()
        conferir('o modal tem o formulário escondido, com a pergunta',
                 'id="slot-undo-checkin-form" hidden' in semana and 'Desfazer o check-in deste horário?' in semana,
                 True)
        js = open('static/scheduling/agenda.js', encoding='utf-8').read()
        conferir('o JS mostra só em quem chegou e esconde cancelar/trocar',
                 "undoCheckinForm.hidden = status !== 'checked_in'" in js
                 and 'cancelOpen.hidden = !antesDaChegada' in js, True)

        raise Desfazer
except Desfazer:
    pass

if falhas:
    for item in falhas:
        print('FALHA:', item)
    raise SystemExit(1)
print('\nOK: o check-in se desfaz só quando ainda é agenda, a cobrança sai para ser')
print('    recalculada, e as recusas deixam tudo como estava.')
