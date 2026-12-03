"""A clínica com uma unidade só não vê diferença nenhuma (UN-01).

Escrito em 2026-12-02 **antes** da Entrega 1 das unidades
(`docs/specs/2026-12-02-unidades.md`) e rodado sobre o código de então: o que
ele afirma é o comportamento daquele dia. Cada entrega o roda de novo, e
qualquer diferença no papel ou na mensagem de uma clínica com uma unidade
reprova — é a regra zero ("nada que funciona quebra") escrita como roteiro.

Cobre toda saída que leva o endereço e o telefone da clínica para fora, nos
dois estados que existem em produção (identidade preenchida e vazia):

- o timbre do PDF — inclusive a clínica que **nunca abriu** a identidade, cujo
  timbre sai sem o bloco da clínica (o nome só aparece se o perfil existe);
- o quadro do emitente da receita do SNCR (o da clínica, senão o do médico);
- o aviso de horário por e-mail e por SMS ("Local", "Como chegar", telefone);
- o botão WhatsApp da recepção (`{endereco}`, `{telefone_clinica}`);
- o nome que vai no `{{1}}` do WhatsApp pela Twilio;
- a declaração de comparecimento.

Tudo dentro de uma transação desfeita: nada fica no banco.
"""
import io
import re
from urllib.parse import quote_plus

from django.conf import settings as dj_settings

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from django.db import transaction
from django.test import Client
from django.urls import reverse
from pypdf import PdfReader

from communications import whatsapp
from communications.models import DeliveryChannel, MessagingSettings
from communications.services import _confirmation_message, _nome_da_clinica
from documents.issuance import create_draft
from documents.models import MedicalDocument, MedicalDocumentKind
from documents.pdf import render_medical_document_pdf
from scheduling.models import Appointment, AppointmentStatus
from sncr.pdf_oficial import _emitente
from tenancy.models import ClinicProfile, Membership, MembershipStatus, Tenant

failures = []


def confere(condicao, descricao, detalhe=''):
    print(f'  {"ok  " if condicao else "FALHA"}  {descricao}'
          + (f'  [{detalhe}]' if detalhe and not condicao else ''))
    if not condicao:
        failures.append(descricao)


def sem_espaco(texto):
    # O PDF quebra a linha onde a coluna acaba; a comparação é do texto, não
    # da quebra.
    return re.sub(r'\s+', '', texto or '')


class Desfazer(Exception):
    pass


ENDERECO = 'Rua Cubatão, 86 — Cj 409'
BAIRRO = 'Vila Mariana'
CIDADE = 'São Paulo'
UF = 'SP'
CEP = '04013000'
FONE = '(11) 3287-3247'
EMAIL = 'contato@clinica-exemplo.com.br'
SITE = 'https://clinica-exemplo.com.br'
LINHA = f'{ENDERECO} — {BAIRRO} — {CIDADE}/{UF} — 04013-000'

tenant = Tenant.objects.get(slug='demo-clinica-a')
NOME = tenant.trade_name or tenant.legal_name


def vinculo(papel):
    return (
        Membership.objects.filter(tenant=tenant, status=MembershipStatus.ACTIVE, roles__contains=[papel])
        .select_related('user').order_by('created_at').first()
    )


medico = next(
    (m for m in Membership.objects.filter(
        tenant=tenant, status=MembershipStatus.ACTIVE, roles__contains=['doctor'],
    ).select_related('user').order_by('created_at')
     if hasattr(m.user, 'physician_profile')),
    None,
)
secretaria = vinculo('secretary')
consulta = (
    Appointment.objects.filter(tenant=tenant)
    .exclude(status=AppointmentStatus.CANCELLED)
    .select_related('tenant', 'patient', 'physician_membership__user')
    .order_by('starts_at').first()
)
if medico is None or secretaria is None or consulta is None:
    print('FALTA DADO: a demonstração precisa de médico com CRM, secretária e um horário')
    raise SystemExit(1)


def identidade(preenchida):
    """Põe a identidade da clínica num dos dois estados de produção."""
    if preenchida:
        valores = dict(
            address_line=ENDERECO, address_district=BAIRRO, city=CIDADE, state=UF,
            postal_code=CEP, phone=FONE, email=EMAIL, website=SITE,
        )
    else:
        valores = dict(
            address_line='', address_district='', city='', state='',
            postal_code='', phone='', email='', website='',
        )
    # Como a tela de Identidade grava desde a Entrega 4: o site no perfil, o
    # lugar na unidade principal (a tela em si é de `check_g3` e de
    # `check_unidades_endurecimento`).
    perfil, _ = ClinicProfile.objects.get_or_create(tenant=tenant)
    perfil.website = valores.pop('website')
    perfil.save()
    from tenancy.unidades import principal as _principal
    lugar = _principal(tenant.id)
    for campo, valor in valores.items():
        setattr(lugar, campo, valor)
    lugar.save()


def texto_do_pdf(documento):
    # Relido do banco, como numa requisição nova: o objeto guarda a unidade
    # em cache, e o roteiro muda o endereço entre uma seção e outra.
    documento = MedicalDocument.objects.get(id=documento.id)
    leitor = PdfReader(io.BytesIO(render_medical_document_pdf(documento)))
    return '\n'.join(pagina.extract_text() or '' for pagina in leitor.pages)


def horario():
    return Appointment.objects.select_related(
        'tenant', 'patient', 'physician_membership__user',
    ).get(id=consulta.id)


def sessao(membro):
    cliente = Client()
    cliente.force_login(membro.user)
    s = cliente.session
    s['tenant_id'] = str(tenant.id)
    s.save()
    return cliente


try:
    with transaction.atomic():
        # O texto do WhatsApp da recepção é o padrão do sistema neste roteiro:
        # o que se confere é o endereço que entra nele, não o texto da clínica.
        MessagingSettings.objects.filter(tenant=tenant).update(whatsapp_texto='')

        documento = create_draft(
            tenant, consulta.patient, None, medico, medico.user_id,
            MedicalDocumentKind.REPORT, {'report_text': 'Texto do roteiro de regressão.'},
        )
        perfil_medico = medico.user.physician_profile

        print('=== 1. Identidade preenchida ===')
        identidade(True)
        pdf = sem_espaco(texto_do_pdf(documento))
        confere(sem_espaco(NOME) in pdf, 'timbre: o nome da clínica')
        confere(sem_espaco(LINHA) in pdf, 'timbre: o endereço em uma linha, com bairro, cidade/UF e CEP')
        confere(sem_espaco(f'{FONE} · {EMAIL} · {SITE}') in pdf,
                'timbre: telefone · e-mail · site, nessa ordem')

        emitente = _emitente(MedicalDocument.objects.get(id=documento.id))
        confere(emitente[2] == LINHA, 'SNCR: o endereço do emitente é o da clínica', emitente[2])
        confere(emitente[3] == FONE, 'SNCR: o telefone do emitente é o da clínica', emitente[3])

        corpo = _confirmation_message(horario(), DeliveryChannel.EMAIL, motivo='booked')
        confere(f'Local .......... {NOME[:40]}' in corpo, 'aviso por e-mail: o Local com o nome')
        confere(LINHA in corpo, 'aviso por e-mail: o endereço')
        confere(quote_plus(LINHA) in corpo, 'aviso por e-mail: o "Como chegar" com o endereço')
        confere(FONE in corpo, 'aviso por e-mail: o telefone')
        sms = _confirmation_message(horario(), DeliveryChannel.SMS, motivo='booked')
        confere(FONE in sms, 'aviso por SMS: o telefone')
        confere(ENDERECO not in sms, 'aviso por SMS: sem endereço (um segmento)')

        dados = whatsapp._dados_da_clinica(tenant)
        confere(dados == {'clinica': NOME, 'endereco': LINHA, 'telefone_clinica': FONE},
                'WhatsApp da recepção: clínica, endereço e telefone', dados)
        texto_wa = whatsapp.mensagem(horario())
        # O padrão leva o endereço e não o telefone: a conversa já é com a
        # clínica.
        confere(f'Endereço: {LINHA}' in texto_wa, 'WhatsApp da recepção: o texto padrão com o endereço')

        confere(_nome_da_clinica(tenant) == NOME[:60], 'Twilio: {{1}} é o nome da clínica')

        cliente = sessao(secretaria)
        resposta = cliente.get(reverse('scheduling:declaracao', args=[consulta.id]))
        html = resposta.content.decode()
        confere(resposta.status_code == 200, 'declaração abre', resposta.status_code)
        confere(f'{ENDERECO} — {CIDADE}/{UF}' in html,
                'declaração: endereço e cidade/UF (sem bairro e CEP, como sempre foi)')
        confere(FONE in html and EMAIL in html, 'declaração: telefone e e-mail')
        confere(f'{CIDADE}, ' in html, 'declaração: a cidade na linha da data')

        print('=== 2. Identidade vazia (perfil existe, sem nada) ===')
        identidade(False)
        pdf = sem_espaco(texto_do_pdf(documento))
        confere(sem_espaco(NOME) in pdf, 'timbre: o nome continua (o perfil existe)')
        confere(sem_espaco(ENDERECO) not in pdf and sem_espaco(FONE) not in pdf,
                'timbre: sem endereço nem telefone')

        emitente = _emitente(MedicalDocument.objects.get(id=documento.id))
        confere(emitente[2] == (perfil_medico.professional_address or ''),
                'SNCR: sem endereço da clínica, o do médico', emitente[2])
        confere(emitente[3] == (perfil_medico.professional_phone or ''),
                'SNCR: sem telefone da clínica, o do médico', emitente[3])

        corpo = _confirmation_message(horario(), DeliveryChannel.EMAIL, motivo='booked')
        confere(ENDERECO not in corpo and FONE not in corpo and 'google.com/maps' not in corpo,
                'aviso por e-mail: sem endereço, sem mapa, sem telefone')
        confere(f'Local .......... {NOME[:40]}' in corpo, 'aviso por e-mail: o Local com o nome')

        dados = whatsapp._dados_da_clinica(tenant)
        confere(dados == {'clinica': NOME, 'endereco': '', 'telefone_clinica': ''},
                'WhatsApp da recepção: só o nome', dados)
        confere(whatsapp.padrao_da_clinica(tenant) == whatsapp.TEXTO_PADRAO_SEM_ENDERECO,
                'WhatsApp da recepção: o padrão sem endereço')

        html = cliente.get(reverse('scheduling:declaracao', args=[consulta.id])).content.decode()
        confere(ENDERECO not in html and FONE not in html, 'declaração: sem endereço nem telefone')

        print('=== 3. Clínica que nunca abriu a identidade (sem perfil) ===')
        ClinicProfile.objects.filter(tenant=tenant).delete()
        pdf = sem_espaco(texto_do_pdf(documento))
        confere(sem_espaco(NOME) not in pdf,
                'timbre: sem o bloco da clínica, nem o nome (como sempre foi)')
        confere(sem_espaco(perfil_medico.professional_name) in pdf, 'timbre: o médico continua')
        corpo = _confirmation_message(horario(), DeliveryChannel.EMAIL, motivo='booked')
        confere(ENDERECO not in corpo and FONE not in corpo, 'aviso por e-mail: sem endereço nem telefone')
        html = cliente.get(reverse('scheduling:declaracao', args=[consulta.id])).content.decode()
        confere(resposta.status_code == 200 and NOME in html, 'declaração: abre, com o nome da clínica')

        raise Desfazer
except Desfazer:
    pass

print()
if failures:
    print(f'FALHOU: {len(failures)} verificação(ões)')
    for falha in failures:
        print(f'  - {falha}')
    raise SystemExit(1)
print('OK: a clínica com uma unidade vê o mesmo papel e as mesmas mensagens')
