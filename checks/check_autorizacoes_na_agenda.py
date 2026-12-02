"""As caixas de autorização por canal no modal de marcar (2026-12-01).

Pedido da recepção: ao marcar, a secretária pergunta ao paciente se ele
aceita mensagens por WhatsApp, e-mail e SMS, e marca uma caixa para cada —
no pré-cadastro e no paciente já cadastrado —, e o paciente já fica apto
(ou não) a receber as mensagens do consultório.

O roteiro tenta quebrar:

1. o pré-cadastro: WhatsApp com data e procedência (quem e quando), só com
   telefone; e-mail e SMS como sempre (ligados e conferidos no check-in);
   tudo desmarcado não autoriza nada; o modal antigo (sem as caixas)
   continua valendo pela caixa única;
2. o paciente já cadastrado: o estado vem do servidor **sem** telefone nem
   e-mail na resposta, outra clínica em 404; marcar aplica no contato do
   próprio paciente (WhatsApp com procedência, e-mail e SMS conferidos),
   desmarcar o WhatsApp revoga e **preserva** a data do aceite, a trilha
   sem dado pessoal; sem `autorizacoes_carregadas` do mesmo paciente nada
   muda (a busca que falhou não desliga canal de ninguém); horário recusado
   não muda autorização; o contato de um parente não é tocado; paciente
   sem contato próprio marca sem erro;
3. o efeito: o contato autorizado entra no WhatsApp da entrega
   (`_channels_for`) no lugar do SMS.

Tudo dentro de uma transação desfeita no fim.
"""
import datetime
import json
import uuid

from django.conf import settings as dj_settings

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from communications.models import DeliveryChannel
from communications.services import _channels_for
from patients.contacts import SELF_RELATIONSHIP
from patients.models import Patient, PatientContact, PatientStatus, RegistrationStage
from scheduling.models import Appointment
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


_minuto = [0]


def horario():
    """Um encaixe amanhã, um minuto diferente a cada marcação."""
    _minuto[0] += 7
    amanha = timezone.localtime() + datetime.timedelta(days=1)
    return amanha.replace(hour=6, minute=0, second=0, microsecond=0) + datetime.timedelta(minutes=_minuto[0])


def marcar(cliente, dados, encaixe=True):
    quando = horario()
    corpo = {
        'starts_at': quando.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'appointment_type': 'follow_up', 'date': quando.date().isoformat(),
        'return_to': reverse('scheduling:week'),
    }
    if encaixe:
        corpo.update({'is_overbook': 'on', 'override_reason': 'Roteiro de verificacao'})
    corpo.update(dados)
    return cliente.post(reverse('scheduling:quick-book', args=[medico.id]), corpo)


def ultimo_paciente(nome):
    return Patient.objects.filter(tenant=tenant, full_name__startswith=nome).order_by('-created_at').first()


def proprio(p):
    return p.contacts.filter(relationship=SELF_RELATIONSHIP).order_by('created_at').first()


try:
    with transaction.atomic():
        sec = Client()
        sec.force_login(secretaria.user)
        sessao = sec.session
        sessao['tenant_id'] = str(tenant.id)
        sessao.save()
        nome_secretaria = secretaria.user.get_full_name()
        v2 = {'autorizacoes_v2': '1'}

        print('\n1. Pré-cadastro')
        nome = f'ROTEIRO AUT TODOS {uuid.uuid4().hex[:5].upper()}'
        marcar(sec, {**v2, 'new_name': nome, 'new_phone': '(11) 98888-1234', 'new_email': 'aut@example.com',
                     'aceita_whatsapp': '1', 'aceita_email': '1', 'aceita_sms': '1'})
        p = ultimo_paciente(nome)
        c = proprio(p) if p else None
        conferir('o pré-cadastro foi marcado', p is not None and Appointment.objects.filter(patient=p).exists(), True)
        conferir('WhatsApp aceito com data', bool(c and c.whatsapp_opt_in_at and not c.whatsapp_opt_out_at), True)
        conferir('com a procedência: agenda, dia e quem registrou',
                 bool(c and 'agenda' in c.whatsapp_opt_in_evidence
                      and timezone.localdate().strftime('%d/%m/%Y') in c.whatsapp_opt_in_evidence
                      and (nome_secretaria or 'recepção') in c.whatsapp_opt_in_evidence), True)
        conferir('e-mail e SMS ligados, documentos autorizados',
                 c and (c.email_enabled, c.sms_enabled, c.authorized_for_documents), (True, True, True))
        conferir('e-mail e SMS conferidos no check-in, como sempre',
                 c and (c.verified_email_at, c.verified_phone_at), (None, None))
        conferir('o WhatsApp já vale (o aceite é a conferência)', bool(c and c.aceita_whatsapp), True)

        nome = f'ROTEIRO AUT SO EMAIL {uuid.uuid4().hex[:5].upper()}'
        marcar(sec, {**v2, 'new_name': nome, 'new_email': 'soemail@example.com',
                     'aceita_whatsapp': '1', 'aceita_email': '1', 'aceita_sms': '1'})
        c = proprio(ultimo_paciente(nome))
        conferir('WhatsApp sem telefone não vira aceite', c and (c.whatsapp_opt_in_at, c.sms_enabled), (None, False))

        nome = f'ROTEIRO AUT NADA {uuid.uuid4().hex[:5].upper()}'
        marcar(sec, {**v2, 'new_name': nome, 'new_phone': '11977776666', 'new_email': 'nada@example.com'})
        c = proprio(ultimo_paciente(nome))
        conferir('tudo desmarcado não autoriza nada',
                 c and (c.whatsapp_opt_in_at, c.email_enabled, c.sms_enabled, c.authorized_for_documents),
                 (None, False, False, False))

        nome = f'ROTEIRO AUT MODAL ANTIGO {uuid.uuid4().hex[:5].upper()}'
        marcar(sec, {'new_name': nome, 'new_phone': '11955554444', 'contact_accepts_messages': '1'})
        c = proprio(ultimo_paciente(nome))
        conferir('o modal antigo continua valendo pela caixa única',
                 c and (c.sms_enabled, c.authorized_for_documents, c.whatsapp_opt_in_at), (True, True, None))

        print('\n2. Paciente já cadastrado')
        p = Patient.objects.create(
            tenant=tenant, full_name=f'ROTEIRO AUT FICHA {uuid.uuid4().hex[:5].upper()}',
            birth_date=datetime.date(1960, 1, 1), registration_stage=RegistrationStage.COMPLETE,
            status=PatientStatus.ACTIVE,
        )
        c = PatientContact.objects.create(
            tenant=tenant, patient=p, name=p.full_name, relationship=SELF_RELATIONSHIP,
            phone='11944443333', email='ficha@example.com', sms_enabled=True, email_enabled=False,
        )
        parente = PatientContact.objects.create(
            tenant=tenant, patient=p, name='PARENTE DO ROTEIRO', relationship='Filha',
            phone='11933332222', sms_enabled=False,
        )
        url = reverse('scheduling:paciente-autorizacoes', args=[p.id])
        r = sec.get(url)
        corpo = r.content.decode()
        estado = json.loads(corpo) if r.status_code == 200 else {}
        conferir('o estado vem do servidor', estado, {
            'contato': True, 'telefone': True, 'email': True,
            'whatsapp': False, 'aceita_email': False, 'aceita_sms': True,
        })
        conferir('sem telefone nem e-mail na resposta', '44443333' in corpo or 'ficha@' in corpo, False)
        if outra is not None:
            alheio = Client()
            dono = so_da_outra()
            if dono is not None:
                alheio.force_login(dono.user)
                s2 = alheio.session
                s2['tenant_id'] = str(outra.id)
                s2.save()
                conferir('outra clínica em 404', alheio.get(url).status_code, 404)

        antes = timezone.now()
        marcar(sec, {**v2, 'patient_id': str(p.id), 'autorizacoes_carregadas': str(p.id),
                     'aceita_whatsapp': '1', 'aceita_email': '1', 'aceita_sms': '1'})
        c.refresh_from_db()
        conferir('marcado, com WhatsApp aceito pela agenda',
                 bool(c.whatsapp_opt_in_at and c.whatsapp_opt_in_at >= antes and 'agenda' in c.whatsapp_opt_in_evidence),
                 True)
        conferir('e-mail ligado e conferido', (c.email_enabled, c.verified_email_at is not None), (True, True))
        conferir('SMS conferido', c.verified_phone_at is not None, True)
        parente.refresh_from_db()
        conferir('o contato do parente não é tocado', (parente.whatsapp_opt_in_at, parente.sms_enabled), (None, False))
        trilha = AuditEvent.objects.filter(action='patients.contact_consents_updated', object_id=c.id).first()
        conferir('a trilha registra, com os sim/não', trilha and trilha.integrity_metadata.get('whatsapp'), True)
        conferir('sem telefone nem e-mail na trilha',
                 trilha is not None and '44443333' not in str(trilha.integrity_metadata)
                 and 'ficha@' not in str(trilha.integrity_metadata), True)
        aceite = c.whatsapp_opt_in_at

        marcar(sec, {**v2, 'patient_id': str(p.id), 'autorizacoes_carregadas': str(p.id),
                     'aceita_email': '1', 'aceita_sms': '1'})
        c.refresh_from_db()
        conferir('desmarcar o WhatsApp revoga e preserva a data do aceite',
                 (c.whatsapp_opt_out_at is not None, c.whatsapp_opt_in_at == aceite, c.aceita_whatsapp),
                 (True, True, False))

        n_trilha = AuditEvent.objects.filter(action='patients.contact_consents_updated', object_id=c.id).count()
        marcar(sec, {**v2, 'patient_id': str(p.id), 'autorizacoes_carregadas': str(p.id),
                     'aceita_email': '1', 'aceita_sms': '1'})
        conferir('nada mudou, nada na trilha',
                 AuditEvent.objects.filter(action='patients.contact_consents_updated', object_id=c.id).count(),
                 n_trilha)

        marcar(sec, {**v2, 'patient_id': str(p.id)})
        c.refresh_from_db()
        conferir('sem o estado carregado, as caixas não valem', (c.email_enabled, c.sms_enabled), (True, True))
        marcar(sec, {**v2, 'patient_id': str(p.id), 'autorizacoes_carregadas': str(uuid.uuid4())})
        c.refresh_from_db()
        conferir('estado carregado de outro paciente não vale', (c.email_enabled, c.sms_enabled), (True, True))

        marcar(sec, {**v2, 'patient_id': str(p.id), 'autorizacoes_carregadas': str(p.id),
                     'aceita_whatsapp': '1'}, encaixe=False)
        c.refresh_from_db()
        conferir('horário recusado (fora da grade) não muda autorização',
                 (c.aceita_whatsapp, c.email_enabled, c.sms_enabled), (False, True, True))

        sem = Patient.objects.create(
            tenant=tenant, full_name=f'ROTEIRO AUT SEM CONTATO {uuid.uuid4().hex[:5].upper()}',
            birth_date=datetime.date(1960, 1, 1), registration_stage=RegistrationStage.COMPLETE,
            status=PatientStatus.ACTIVE,
        )
        conferir('sem contato próprio: o estado diz', json.loads(
            sec.get(reverse('scheduling:paciente-autorizacoes', args=[sem.id])).content)['contato'], False)
        r = marcar(sec, {**v2, 'patient_id': str(sem.id), 'autorizacoes_carregadas': str(sem.id),
                         'aceita_whatsapp': '1'})
        conferir('e marcar funciona sem erro',
                 (r.status_code, Appointment.objects.filter(patient=sem).exists()), (302, True))

        print('\n3. O efeito na entrega')
        marcar(sec, {**v2, 'patient_id': str(p.id), 'autorizacoes_carregadas': str(p.id),
                     'aceita_whatsapp': '1', 'aceita_email': '1', 'aceita_sms': '1'})
        c.refresh_from_db()
        canais = _channels_for(c, whatsapp=True)
        conferir('com o WhatsApp ligado na clínica, ele substitui o SMS',
                 (DeliveryChannel.WHATSAPP in canais, DeliveryChannel.SMS in canais), (True, False))

        print('\n4. A tela')
        semana = sec.get(reverse('scheduling:week') + f'?physician={medico.id}').content.decode()
        conferir('as três caixas no modal',
                 all(f'name="{n}"' in semana for n in ('aceita_whatsapp', 'aceita_email', 'aceita_sms',
                                                         'autorizacoes_v2', 'autorizacoes_carregadas')), True)
        js = open('static/scheduling/agenda.js', encoding='utf-8').read()
        conferir('o JS só dá as caixas ao paciente depois de carregar',
                 'autCarregadas.value = id;' in js and "'/autorizacoes/'" in js, True)

        raise Desfazer
except Desfazer:
    pass

if falhas:
    for item in falhas:
        print('FALHA:', item)
    raise SystemExit(1)
print('\nOK: cada canal com a sua caixa, o WhatsApp com procedência, e as caixas só')
print('    valem para o paciente cujo estado a tela mostrou.')
