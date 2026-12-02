"""A fundação das unidades (Entrega 1 de `docs/specs/2026-12-02-unidades.md`).

O que este roteiro tenta quebrar:

1. **A migração**: toda clínica com exatamente uma principal, com o lugar
   copiado da identidade (ou em branco, se ela nunca a abriu), e nenhuma
   linha que precisa de unidade ficando sem ela.
2. **O banco**: segunda principal, principal arquivada e nome repetido
   recusados; e a chave composta recusando, em cada uma das dez tabelas,
   uma unidade de **outra clínica** — mesmo por `UPDATE` direto, que pula a
   aplicação.
3. **O carimbo do `save()`**: o horário, a regra, o documento, a cobrança, o
   atendimento e o recurso que nascem sem unidade ganham a certa — a do
   horário, a do atendimento, a do original na retificação —, e férias e
   bloqueio continuam do médico (nulos).
4. **A principal que falta e o espelho**: clínica nova ganha a sua na primeira
   leitura, uma só; gravar a identidade copia o lugar para a principal, e
   gravar só o logotipo não copia nada.
5. **Os leitores pela unidade**: com uma segunda unidade, o horário dela sai
   com o endereço dela no aviso, no WhatsApp, na declaração e no papel — e o
   da principal continua com o da principal.
6. **O feriado local**, que nunca valia: pela cidade da unidade.
7. **A grade sobreposta**, que sumia com metade das células: recusada, com o
   caminho em português; substituir e o horário que não cruza continuam.

Tudo numa transação desfeita.
"""
import io
import re
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from django.conf import settings as dj_settings

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from django.db import IntegrityError, transaction
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from agenda_exames.models import Recurso
from clinical.models import Encounter
from communications import whatsapp
from communications.models import DeliveryChannel, MessagingSettings
from communications.services import _confirmation_message
from documents.issuance import create_draft
from documents.models import MedicalDocument, MedicalDocumentKind
from documents.pdf import render_medical_document_pdf
from finance.models import Receivable
from scheduling import publishing
from scheduling.models import (
    Appointment, AppointmentStatus, AvailabilityRule, Holiday, HolidayScope, PacienteEmEspera,
    RecurringBreak, ScheduleBlock, ScheduleBlockKind,
)
from sncr.pdf_oficial import _emitente
from tenancy import unidades
from tenancy.models import ClinicProfile, Membership, MembershipStatus, Tenant, Unidade
from tiss.models import Prestador

failures = []


def confere(condicao, descricao, detalhe=''):
    print(f'  {"ok  " if condicao else "FALHA"}  {descricao}'
          + (f'  [{detalhe}]' if detalhe and not condicao else ''))
    if not condicao:
        failures.append(descricao)


def recusa_no_banco(acao):
    try:
        with transaction.atomic():
            acao()
    except IntegrityError:
        return True
    return False


def sem_espaco(texto):
    return re.sub(r'\s+', '', texto or '')


class Desfazer(Exception):
    pass


clinica_a = Tenant.objects.get(slug='demo-clinica-a')
clinica_b = Tenant.objects.get(slug='demo-clinica-b')
medico = next(
    m for m in Membership.objects.filter(
        tenant=clinica_a, status=MembershipStatus.ACTIVE, roles__contains=['doctor'],
    ).select_related('user').order_by('created_at')
    if hasattr(m.user, 'physician_profile')
)
secretaria = Membership.objects.filter(
    tenant=clinica_a, status=MembershipStatus.ACTIVE, roles__contains=['secretary'],
).select_related('user').first()
contexto = SimpleNamespace(tenant_id=clinica_a.id, user_id=medico.user_id)

try:
    with transaction.atomic():
        print('=== 1. A migração ===')
        for tenant in Tenant.objects.all():
            principais = Unidade.objects.filter(tenant=tenant, principal=True)
            if principais.count() != 1:
                confere(False, f'{tenant.slug}: exatamente uma principal', principais.count())
                continue
            p = principais.get()
            perfil = ClinicProfile.objects.filter(tenant=tenant).first()
            esperado = (
                (perfil.address_line, perfil.city, perfil.state, perfil.postal_code, perfil.phone, perfil.email)
                if perfil else ('', '', '', '', '', '')
            )
            obtido = (p.address_line, p.city, p.state, p.postal_code, p.phone, p.email)
            if obtido != esperado:
                confere(False, f'{tenant.slug}: a principal com o lugar da identidade', (obtido, esperado))
        confere(True, 'toda clínica com uma principal, com o lugar da identidade')

        nulos = {
            'horário': Appointment.objects.filter(unidade__isnull=True).count(),
            'regra': AvailabilityRule.objects.filter(unidade__isnull=True).count(),
            'pausa': RecurringBreak.objects.filter(unidade__isnull=True).count(),
            'documento': MedicalDocument.objects.filter(unidade__isnull=True).count(),
            'atendimento': Encounter.objects.filter(unidade__isnull=True).count(),
            'cobrança': Receivable.objects.filter(unidade__isnull=True).count(),
            'recurso de exame': Recurso.objects.filter(unidade__isnull=True).count(),
            'horário incluído ou excluído': ScheduleBlock.objects.filter(
                kind__in=ScheduleBlock.TIPOS_DO_LUGAR, unidade__isnull=True,
            ).count(),
        }
        confere(not any(nulos.values()), 'nenhuma linha que precisa de unidade sem ela', nulos)
        confere(
            not ScheduleBlock.objects.exclude(kind__in=ScheduleBlock.TIPOS_DO_LUGAR)
            .filter(unidade__isnull=False).exists(),
            'férias, bloqueio e feriado continuam do médico (sem unidade)',
        )

        print('=== 2. O banco ===')
        principal_a = unidades.principal(clinica_a.id)
        principal_b = unidades.principal(clinica_b.id)
        confere(recusa_no_banco(lambda: Unidade.objects.create(
            tenant=clinica_a, nome='Outra principal', principal=True,
        )), 'segunda principal recusada')
        confere(recusa_no_banco(lambda: Unidade.objects.filter(id=principal_a.id).update(ativa=False)),
                'principal arquivada recusada')
        confere(recusa_no_banco(lambda: Unidade.objects.create(
            tenant=clinica_a, nome=principal_a.nome.upper(),
        )), 'nome repetido (outra caixa) recusado')
        moema = Unidade.objects.create(
            tenant=clinica_a, nome='Moema', address_line='Av. Ibirapuera, 2000',
            address_district='Moema', city='São Paulo', state='SP', postal_code='04029100',
            phone='(11) 5555-0000', email='moema@clinica-exemplo.com.br',
        )
        confere(recusa_no_banco(lambda: Unidade.objects.create(tenant=clinica_b, nome='Moema')) is False,
                'o mesmo nome em outra clínica é aceito')

        for modelo in (Appointment, AvailabilityRule, RecurringBreak, ScheduleBlock, PacienteEmEspera,
                       Encounter, MedicalDocument, Receivable, Recurso, Prestador):
            linha = modelo.objects.filter(tenant=clinica_a).first()
            if linha is None:
                print(f'  --    {modelo.__name__}: sem linha na demonstração (a chave é conferida no '
                      'catálogo abaixo)')
                continue
            confere(
                recusa_no_banco(lambda: modelo.objects.filter(id=linha.id).update(unidade_id=principal_b.id)),
                f'{modelo.__name__}: unidade de outra clínica recusada pelo banco',
            )
        from django.db import connection

        # Os nomes exatos, e não um padrão: a Entrega 2 acrescentou a atuação
        # (`tenancy_atuacao_unidade_tenant_fk`), e um `LIKE` passaria a contar
        # onze sem dizer qual faltava.
        esperadas = {
            f'{tabela}_unidade_tenant_fk' for tabela in (
                'scheduling_appointment', 'scheduling_availabilityrule', 'scheduling_recurringbreak',
                'scheduling_scheduleblock', 'scheduling_pacienteemespera', 'clinical_encounter',
                'documents_medicaldocument', 'finance_receivable', 'agenda_exames_recurso', 'tiss_prestador',
            )
        }
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT conname FROM pg_constraint WHERE contype = 'f' AND conname = ANY(%s)", [list(esperadas)],
            )
            achadas = {linha[0] for linha in cursor.fetchall()}
        confere(achadas == esperadas, 'as dez chaves compostas existem no catálogo', esperadas - achadas)

        print('=== 3. O carimbo do save() ===')
        consulta = (
            Appointment.objects.filter(tenant=clinica_a, physician_membership=medico)
            .exclude(status=AppointmentStatus.CANCELLED).select_related('patient').first()
        )
        paciente = consulta.patient
        inicio = timezone.now() + timedelta(days=400)
        novo = Appointment.objects.create(
            tenant=clinica_a, patient=paciente, physician_membership=medico,
            starts_at=inicio, ends_at=inicio + timedelta(minutes=30),
            occupied_range=(inicio, inicio + timedelta(minutes=30)),
        )
        confere(novo.unidade_id == principal_a.id, 'horário sem unidade nasce na principal')
        em_moema = Appointment.objects.create(
            tenant=clinica_a, patient=paciente, physician_membership=medico, unidade=moema,
            starts_at=inicio + timedelta(hours=2), ends_at=inicio + timedelta(hours=2, minutes=30),
            occupied_range=(inicio + timedelta(hours=2), inicio + timedelta(hours=2, minutes=30)),
        )
        confere(em_moema.unidade_id == moema.id, 'horário com unidade fica com a dele')
        confere(recusa_no_banco(lambda: Appointment.objects.create(
            tenant=clinica_a, patient=paciente, physician_membership=medico, unidade=moema,
            starts_at=inicio + timedelta(minutes=10), ends_at=inicio + timedelta(minutes=40),
            occupied_range=(inicio + timedelta(minutes=10), inicio + timedelta(minutes=40)),
        )), 'o médico não fica em duas unidades no mesmo minuto (trava por médico)')

        ferias = ScheduleBlock.objects.create(
            tenant=clinica_a, physician_membership=medico, kind=ScheduleBlockKind.VACATION,
            start_at=inicio + timedelta(days=30), end_at=inicio + timedelta(days=31),
        )
        extra = ScheduleBlock.objects.create(
            tenant=clinica_a, physician_membership=medico, kind=ScheduleBlockKind.EXTRA_AVAILABILITY,
            start_at=inicio + timedelta(days=32), end_at=inicio + timedelta(days=32, hours=1),
        )
        confere(ferias.unidade_id is None and extra.unidade_id == principal_a.id,
                'férias sem unidade; horário incluído na principal')

        atendimento = Encounter.objects.create(
            tenant=clinica_a, patient=paciente, physician_membership=medico,
            appointment=em_moema, occurred_at=em_moema.starts_at,
        )
        confere(atendimento.unidade_id == moema.id, 'atendimento herda a unidade do horário')
        avulso = Encounter.objects.create(
            tenant=clinica_a, patient=paciente, physician_membership=medico, occurred_at=timezone.now(),
        )
        confere(avulso.unidade_id == principal_a.id, 'atendimento sem horário nasce na principal')

        documento = create_draft(
            clinica_a, paciente, atendimento, medico, medico.user_id,
            MedicalDocumentKind.REPORT, {'report_text': 'Roteiro das unidades.'},
        )
        confere(documento.unidade_id == moema.id, 'documento herda a unidade do atendimento')
        sem_atendimento = create_draft(
            clinica_a, paciente, None, medico, medico.user_id,
            MedicalDocumentKind.REPORT, {'report_text': 'Roteiro das unidades, sem atendimento.'},
        )
        confere(sem_atendimento.unidade_id == principal_a.id, 'documento sem atendimento na principal')
        retificado = MedicalDocument.objects.create(
            tenant=clinica_a, patient=paciente, physician=medico, kind=MedicalDocumentKind.REPORT,
            replaces_document=documento, version=2, content_snapshot={'report_text': 'x'},
        )
        confere(retificado.unidade_id == moema.id, 'a retificação herda a unidade do original')

        cobranca = Receivable.objects.create(
            tenant=clinica_a, patient=paciente, appointment=em_moema,
            expected_amount=100, charged_amount=100,
            due_date=timezone.localdate(), competence_date=timezone.localdate(),
        )
        confere(cobranca.unidade_id == moema.id, 'cobrança herda a unidade do horário')
        cobranca_do_atendimento = Receivable.objects.create(
            tenant=clinica_a, patient=paciente, encounter=avulso,
            expected_amount=100, charged_amount=100,
            due_date=timezone.localdate(), competence_date=timezone.localdate(),
        )
        confere(cobranca_do_atendimento.unidade_id == principal_a.id,
                'cobrança do atendimento herda a do atendimento')
        recurso = Recurso.objects.create(tenant=clinica_a, nome='EEG do roteiro')
        confere(recurso.unidade_id == principal_a.id, 'recurso de exame nasce na principal')
        espera = PacienteEmEspera.objects.create(tenant=clinica_a, patient=paciente, posicao=999)
        confere(espera.unidade_id is None, 'a lista de espera continua "qualquer unidade"')

        print('=== 4. A principal que falta e o espelho ===')
        nova = Tenant.objects.create(
            legal_name='Clínica do Roteiro Ltda', cnpj='11222333000181', slug='roteiro-unidades',
        )
        confere(not Unidade.objects.filter(tenant=nova).exists(), 'clínica criada direto nasce sem unidade')
        p1 = unidades.principal(nova.id)
        p2 = unidades.principal(nova.id)
        confere(p1.id == p2.id and Unidade.objects.filter(tenant=nova).count() == 1,
                'a primeira leitura cria a principal, uma só')
        perfil = ClinicProfile.objects.create(tenant=nova, address_line='Rua Nova, 1', city='Campinas',
                                              state='SP', phone='(19) 3000-0000')
        p1.refresh_from_db()
        confere((p1.address_line, p1.city, p1.phone) == ('Rua Nova, 1', 'Campinas', '(19) 3000-0000'),
                'gravar a identidade copia o lugar para a principal')
        Unidade.objects.filter(id=p1.id).update(phone='(19) 9999-9999')
        perfil.logo_path = '/tmp/nao-existe.png'
        perfil.save(update_fields=['logo_path'])
        p1.refresh_from_db()
        confere(p1.phone == '(19) 9999-9999', 'gravar só o logotipo não copia o lugar')
        confere(recusa_no_banco(lambda: Unidade.objects.create(tenant=nova, nome='Corrida', principal=True)),
                'corrida por uma segunda principal recusada pelo banco')

        print('=== 5. Os leitores pela unidade ===')
        ClinicProfile.objects.update_or_create(tenant=clinica_a, defaults={
            'address_line': 'Rua Cubatão, 86', 'address_district': 'Vila Mariana', 'city': 'São Paulo',
            'state': 'SP', 'postal_code': '04013000', 'phone': '(11) 3287-3247',
        })
        MessagingSettings.objects.filter(tenant=clinica_a).update(whatsapp_texto='')
        # Relidos do banco, como numa requisição nova: a unidade fica em cache
        # no objeto, e a identidade acabou de mudar.
        em_moema = Appointment.objects.get(id=em_moema.id)
        novo = Appointment.objects.get(id=novo.id)
        documento = MedicalDocument.objects.get(id=documento.id)
        sem_atendimento = MedicalDocument.objects.get(id=sem_atendimento.id)
        corpo = _confirmation_message(em_moema, DeliveryChannel.EMAIL, motivo='booked')
        confere('Av. Ibirapuera, 2000' in corpo and '(11) 5555-0000' in corpo,
                'aviso do horário de Moema: endereço e telefone de Moema')
        confere('Rua Cubatão' not in corpo, 'aviso do horário de Moema: sem o endereço da principal')
        corpo_p = _confirmation_message(novo, DeliveryChannel.EMAIL, motivo='booked')
        confere('Rua Cubatão, 86' in corpo_p and 'Ibirapuera' not in corpo_p,
                'aviso do horário da principal: o endereço da principal')
        confere('Av. Ibirapuera, 2000' in whatsapp.mensagem(em_moema),
                'WhatsApp da recepção: o endereço de Moema')

        cliente = Client()
        cliente.force_login(secretaria.user)
        sessao = cliente.session
        sessao['tenant_id'] = str(clinica_a.id)
        sessao.save()
        html = cliente.get(reverse('scheduling:declaracao', args=[em_moema.id])).content.decode()
        confere('Av. Ibirapuera, 2000' in html and '(11) 5555-0000' in html,
                'declaração do horário de Moema: o endereço de Moema')

        pdf = sem_espaco('\n'.join(
            p.extract_text() or '' for p in PdfReader(io.BytesIO(render_medical_document_pdf(documento))).pages
        ))
        confere(sem_espaco('Av. Ibirapuera, 2000') in pdf and sem_espaco('Rua Cubatão') not in pdf,
                'timbre do documento de Moema: o endereço de Moema')
        confere(_emitente(documento)[3] == '(11) 5555-0000', 'SNCR: o telefone de Moema no emitente')
        pdf_p = sem_espaco('\n'.join(
            p.extract_text() or '' for p in PdfReader(io.BytesIO(render_medical_document_pdf(sem_atendimento))).pages
        ))
        confere(sem_espaco('Rua Cubatão, 86') in pdf_p, 'timbre do documento sem atendimento: a principal')

        print('=== 6. O feriado local ===')
        regras = AvailabilityRule.objects.filter(physician_membership=medico, ends_on__isnull=True)
        regra = regras.first()
        dia = timezone.localdate() + timedelta(days=60)
        while dia.weekday() != regra.weekday:
            dia += timedelta(days=1)
        Holiday.objects.create(
            tenant=clinica_a, date=dia, name='Feriado municipal do roteiro',
            scope=HolidayScope.MUNICIPAL, city='SAO PAULO', recurring=False, source='manual',
        )
        nomes = [r['name'] for r in publishing.holidays_to_review(contexto, medico, dia, dia)]
        confere('Feriado municipal do roteiro' in nomes,
                'feriado municipal oferecido pela cidade da unidade (sem acento e em caixa alta)', nomes)
        Unidade.objects.filter(id=principal_a.id).update(city='Campinas')
        nomes = [r['name'] for r in publishing.holidays_to_review(contexto, medico, dia, dia)]
        confere('Feriado municipal do roteiro' not in nomes, 'em outra cidade, não', nomes)

        print('=== 7. A grade sobreposta ===')
        dados = {
            'weekdays': [str(regra.weekday)], 'starts_on': timezone.localdate() + timedelta(days=7),
            'ends_on': None, 'local_start': regra.local_start, 'local_end': regra.local_end,
            'slot_minutes': 30, 'buffer_minutes': 0, 'replace_existing': False, 'pausas': [],
        }
        try:
            with transaction.atomic():
                publishing.publish_weekly_schedule(contexto, medico, dados)
            confere(False, 'grade que cruza a vigente é recusada')
        except publishing.RegraSobreposta as exc:
            confere('Já existe horário de atendimento' in str(exc) and 'Substituir o que já existe' in str(exc),
                    'grade que cruza a vigente é recusada, dizendo qual e o que fazer', str(exc))
        fim_da_regra = regra.local_end
        depois = dict(dados, local_start=time(fim_da_regra.hour, fim_da_regra.minute),
                      local_end=time(min(fim_da_regra.hour + 1, 23), 59))
        with transaction.atomic():
            criadas = publishing.publish_weekly_schedule(contexto, medico, depois)['created']
        confere(len(criadas) == 1, 'grade logo depois, sem cruzar, é aceita')
        with transaction.atomic():
            substituida = publishing.publish_weekly_schedule(contexto, medico, dict(dados, replace_existing=True))
        confere(len(substituida['created']) == 1, 'substituir continua trocando a grade')

        # A tela: a secretária configura a agenda do médico, e a recusa volta
        # no formulário, sem erro 500.
        inicio_tela = regra.local_start.strftime('%H:%M')
        fim_tela = (datetime.combine(dia, regra.local_start) + timedelta(hours=1)).strftime('%H:%M')
        resposta = cliente.post(reverse('scheduling:publish-schedule', args=[medico.id]), {
            'weekdays': [str(regra.weekday)], 'local_start': inicio_tela, 'local_end': fim_tela,
            'slot_minutes': '30', 'buffer_minutes': '0',
            'starts_on': (timezone.localdate() + timedelta(days=7)).isoformat(), 'horizon': '',
        })
        confere(resposta.status_code == 200 and 'Já existe horário de atendimento' in resposta.content.decode(),
                'a tela mostra a recusa no formulário, sem erro 500', resposta.status_code)

        # "Sem prazo (até eu mudar)" é o valor vazio do campo, que até
        # 2026-12-02 era recusado como "obrigatório".
        resposta = cliente.post(reverse('scheduling:publish-schedule', args=[medico.id]), {
            'weekdays': [str(regra.weekday)], 'local_start': '22:00', 'local_end': '23:00',
            'slot_minutes': '30', 'buffer_minutes': '0',
            'starts_on': (timezone.localdate() + timedelta(days=7)).isoformat(), 'horizon': '',
        })
        sem_prazo = AvailabilityRule.objects.filter(
            physician_membership=medico, weekday=regra.weekday, local_start=time(22, 0),
        ).first()
        confere(resposta.status_code == 302 and sem_prazo is not None and sem_prazo.ends_on is None,
                '"Sem prazo (até eu mudar)" publica a grade sem data final', resposta.status_code)

        raise Desfazer
except Desfazer:
    pass

print()
if failures:
    print(f'FALHOU: {len(failures)} verificação(ões)')
    for falha in failures:
        print(f'  - {falha}')
    raise SystemExit(1)
print('OK: a fundação das unidades se sustenta')
