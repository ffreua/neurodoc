"""O papel e as mensagens por unidade (Entrega 2 de `docs/specs/2026-12-02-unidades.md`).

O que este roteiro tenta quebrar:

1. **O nome ao paciente** (decisão D6): com duas ou mais unidades, o aviso de
   horário, o WhatsApp da recepção e o `{{1}}` do Twilio dizem "Clínica —
   Unidade", e trazem o endereço e o telefone **da unidade do horário**; a
   clínica de uma unidade continua com o nome de sempre.
2. **O que nasce sem horário**: o atendimento aberto fora da agenda e o
   documento emitido sem atendimento ficam na unidade atual de quem os cria;
   o documento de um atendimento fica na unidade dele.
3. **A LME**: o CNES vem da unidade do atendimento, depois da principal.

Tudo numa transação desfeita.
"""
import io
import re
from datetime import timedelta

from django.conf import settings as dj_settings

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from django.db import transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from clinical.models import Encounter
from communications import whatsapp
from communications.models import DeliveryChannel, MessagingSettings
from communications.services import _confirmation_message, _nome_da_clinica
from documents.issuance import create_draft
from documents.lme import valores_iniciais
from documents.models import MedicalDocumentKind
from documents.pdf import render_medical_document_pdf
from patients.models import Patient
from scheduling.models import Appointment, AppointmentStatus
from tenancy import unidades
from tenancy.models import Membership, MembershipStatus, Tenant, Unidade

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
NOME = clinica_a.trade_name or clinica_a.legal_name
medico = next(
    m for m in Membership.objects.filter(
        tenant=clinica_a, status=MembershipStatus.ACTIVE, roles__contains=['doctor'],
    ).select_related('user').order_by('created_at')
    if hasattr(m.user, 'physician_profile')
)
paciente = Patient.objects.filter(tenant=clinica_a).order_by('created_at').first()


def sessao(membro, tenant):
    cliente = Client()
    cliente.force_login(membro.user)
    s = cliente.session
    s['tenant_id'] = str(tenant.id)
    s.save()
    return cliente


try:
    with transaction.atomic():
        MessagingSettings.objects.filter(tenant=clinica_a).update(whatsapp_texto='')
        principal = unidades.principal(clinica_a.id)
        moema = Unidade.objects.create(
            tenant=clinica_a, nome='Moema', address_line='Av. Ibirapuera, 2000', address_district='Moema',
            city='São Paulo', state='SP', postal_code='04029100', phone='(11) 5555-0000', cnes='7654321',
        )
        inicio = timezone.now() + timedelta(days=500)
        horario = Appointment.objects.create(
            tenant=clinica_a, patient=paciente, physician_membership=medico, unidade=moema,
            starts_at=inicio, ends_at=inicio + timedelta(minutes=30),
            occupied_range=(inicio, inicio + timedelta(minutes=30)), status=AppointmentStatus.SCHEDULED,
        )
        horario = Appointment.objects.select_related('tenant', 'patient', 'physician_membership__user').get(id=horario.id)

        print('=== 1. O nome e o lugar nas mensagens ===')
        corpo = _confirmation_message(horario, DeliveryChannel.EMAIL, motivo='booked')
        confere(f'Local .......... {NOME} — Moema'[:16 + 40] in corpo,
                'o Local do aviso diz "Clínica — Moema"', corpo.splitlines()[:8])
        confere('Av. Ibirapuera, 2000' in corpo and '(11) 5555-0000' in corpo,
                'o aviso traz o endereço e o telefone de Moema')
        texto = whatsapp.mensagem(horario)
        confere(f'{NOME} — Moema' in texto and 'Av. Ibirapuera, 2000' in texto,
                'o WhatsApp da recepção diz a unidade e o endereço dela')
        confere(_nome_da_clinica(clinica_a, moema) == f'{NOME} — Moema'[:60], 'o {{1}} do Twilio com a unidade')
        nome_b = clinica_b.trade_name or clinica_b.legal_name
        confere(_nome_da_clinica(clinica_b, unidades.principal(clinica_b.id)) == nome_b[:60]
                and ' — ' not in _nome_da_clinica(clinica_b, unidades.principal(clinica_b.id)),
                'a clínica de uma unidade continua com o nome de sempre')
        horario_b = Appointment.objects.filter(tenant=clinica_b).select_related(
            'tenant', 'patient', 'physician_membership__user').first()
        if horario_b is not None:
            corpo_b = _confirmation_message(horario_b, DeliveryChannel.EMAIL, motivo='booked')
            confere(f'Local .......... {nome_b[:40]}' in corpo_b and f'{nome_b} — ' not in corpo_b,
                    'o aviso da clínica de uma unidade é o de sempre')

        print('=== 2. O que nasce sem horário ===')
        cliente = sessao(medico, clinica_a)
        cliente.post(reverse('tenancy:trocar-unidade'), {'unidade_id': str(moema.id)})
        antes = set(Encounter.objects.filter(patient=paciente).values_list('id', flat=True))
        # O valor do botão de texto livre vem da tabela do próprio sistema: o
        # NeuroDoc chama de `free_text`, o ProntDoc tem só texto livre, em três
        # estruturas (`clinical/estrutura.py::ABERTURAS`).
        from clinical.estrutura import ABERTURAS
        from clinical.models import EncounterKind

        texto_livre = next(valor for valor, (tipo, _) in ABERTURAS.items() if tipo == EncounterKind.FREE_TEXT)
        resposta = cliente.post(reverse('clinical:new', args=[paciente.id]), {'kind': texto_livre})
        novo = Encounter.objects.filter(patient=paciente).exclude(id__in=antes).first()
        confere(resposta.status_code == 302 and novo is not None and novo.unidade_id == moema.id,
                'o atendimento aberto fora da agenda fica na unidade atual', resposta.status_code)
        documento = create_draft(
            clinica_a, paciente, novo, medico, medico.user_id,
            MedicalDocumentKind.REPORT, {'report_text': 'Roteiro do papel por unidade.'},
        )
        confere(documento.unidade_id == moema.id, 'o documento do atendimento fica na unidade dele')
        texto_pdf = re.sub(r'\s+', '', '\n'.join(
            p.extract_text() or '' for p in PdfReader(io.BytesIO(render_medical_document_pdf(documento))).pages))
        confere('Av.Ibirapuera,2000' in texto_pdf, 'e o timbre sai com o endereço de Moema')
        avulso = create_draft(
            clinica_a, paciente, None, medico, medico.user_id,
            MedicalDocumentKind.REPORT, {'report_text': 'Sem atendimento.'}, unidade=moema,
        )
        confere(avulso.unidade_id == moema.id, 'o documento sem atendimento fica na unidade de quem emite')
        sem_nada = create_draft(
            clinica_a, paciente, None, medico, medico.user_id,
            MedicalDocumentKind.REPORT, {'report_text': 'Sem atendimento nem unidade.'},
        )
        confere(sem_nada.unidade_id == principal.id, 'sem nenhuma, a principal')

        print('=== 3. A LME ===')
        Unidade.objects.filter(id=principal.id).update(cnes='1234567')
        confere(valores_iniciais(clinica_a, paciente, medico, encounter=novo)['cnes'] == '7654321',
                'o CNES da unidade do atendimento')
        confere(valores_iniciais(clinica_a, paciente, medico)['cnes'] == '1234567',
                'sem atendimento, o CNES da principal')

        raise Desfazer
except Desfazer:
    pass

print()
if failures:
    print(f'FALHOU: {len(failures)} verificação(ões)')
    for falha in failures:
        print(f'  - {falha}')
    raise SystemExit(1)
print('OK: o papel e as mensagens saem com a unidade certa')
