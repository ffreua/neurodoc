"""O endurecimento das unidades (Entrega 4 de `docs/specs/2026-12-02-unidades.md`).

1. **A coluna obrigatória no banco** nos cinco modelos em que o lugar sempre
   existe (horário, grade, documento, cobrança, equipamento) — o banco recusa
   o nulo mesmo por `UPDATE` —, e anulável nos que têm motivo para isso
   (atendimento do iClin, pausa, bloqueio de férias, espera e prestador
   "qualquer").
2. **O carimbo continua sendo a rede**: o `save()` sem unidade grava com a
   principal, e o formulário do equipamento sem o campo (clínica de uma
   unidade) passa.
3. **O fim da escrita dupla**: a tela de Identidade abre com o lugar da
   principal e grava nela, com a trilha da unidade (nomes dos campos, sem os
   valores), sem escrever o lugar no perfil; o e-mail inválido volta no campo
   sem gravar nada; o perfil editado à mão não muda o papel nem a mensagem.

Roda dentro de uma transação desfeita.

    docker compose exec -T app python manage.py shell < checks/check_unidades_endurecimento.py
"""

from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.urls import reverse

from agenda_exames.forms import RecursoForm
from agenda_exames.models import Recurso, TipoRecurso
from audit.models import AuditEvent
from communications.services import _confirmation_message
from communications.models import DeliveryChannel
from documents.models import MedicalDocument
from finance.models import Receivable
from scheduling.models import Appointment, AppointmentStatus, AvailabilityRule
from tenancy import unidades
from tenancy.models import CAMPOS_DO_LUGAR, ClinicProfile, Membership, MembershipStatus, Tenant, Unidade

failures = []


def confere(condicao, descricao, detalhe=''):
    print(f'  {"ok  " if condicao else "FALHA"}  {descricao}'
          + (f'  [{detalhe}]' if detalhe and not condicao else ''))
    if not condicao:
        failures.append(descricao)


class Desfazer(Exception):
    pass


def recusa_no_banco(funcao):
    try:
        with transaction.atomic():
            funcao()
    except IntegrityError:
        return True
    return False


clinica = Tenant.objects.get(slug='demo-clinica-a')
dono = (
    Membership.objects.filter(tenant=clinica, status=MembershipStatus.ACTIVE, roles__contains=['owner'])
    .select_related('user').order_by('created_at').first()
)
consulta = (
    Appointment.objects.filter(tenant=clinica).exclude(status=AppointmentStatus.CANCELLED)
    .order_by('starts_at').first()
)
if dono is None or consulta is None:
    print('FALTA DADO: a demonstração precisa do responsável e de um horário')
    raise SystemExit(1)

OBRIGATORIAS = {
    'scheduling_appointment', 'scheduling_availabilityrule', 'documents_medicaldocument',
    'finance_receivable', 'agenda_exames_recurso',
}
ANULAVEIS = {
    'clinical_encounter', 'scheduling_recurringbreak', 'scheduling_scheduleblock',
    'scheduling_pacienteemespera', 'tiss_prestador',
}

try:
    with transaction.atomic():
        print('=== 1. A coluna no banco ===')
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT table_name, is_nullable FROM information_schema.columns "
                "WHERE column_name = 'unidade_id' AND table_name = ANY(%s)",
                [sorted(OBRIGATORIAS | ANULAVEIS)],
            )
            nulavel = dict(cursor.fetchall())
        for tabela in sorted(OBRIGATORIAS):
            confere(nulavel.get(tabela) == 'NO', f'{tabela}: unidade obrigatória', nulavel.get(tabela))
        for tabela in sorted(ANULAVEIS):
            confere(nulavel.get(tabela) == 'YES', f'{tabela}: continua anulável', nulavel.get(tabela))

        for nome, modelo in (('horário', Appointment), ('grade', AvailabilityRule),
                             ('documento', MedicalDocument), ('cobrança', Receivable), ('equipamento', Recurso)):
            linha = modelo.objects.filter(tenant=clinica).values_list('id', flat=True).first()
            if linha is None:
                linha = modelo.objects.values_list('id', flat=True).first()
            if linha is None:
                print(f'  (sem {nome} na demonstração; a coluna já foi conferida acima)')
                continue
            confere(recusa_no_banco(lambda: modelo.objects.filter(id=linha).update(unidade=None)),
                    f'{nome}: o banco recusa tirar a unidade por UPDATE')

        print('=== 2. O carimbo continua sendo a rede ===')
        principal = unidades.principal(clinica.id)
        recurso = Recurso.objects.create(tenant=clinica, nome='ENDURECIMENTO', tipo=TipoRecurso.EEG, duracao_padrao=30)
        confere(recurso.unidade_id == principal.id, 'o equipamento criado sem unidade fica na principal')
        if not unidades.tem_varias(clinica.id):
            form = RecursoForm(
                data={'nome': 'ENDURECIMENTO 2', 'tipo': TipoRecurso.EEG, 'duracao_padrao': 30, 'intervalo': 0,
                      'codigo_tuss': '', 'descricao_tuss': '', 'ativo': 'on'},
                tenant_id=clinica.id,
            )
            confere('unidade' not in form.fields, 'o formulário do equipamento sem o campo, com uma unidade')
            if form.is_valid():
                novo = form.save(commit=False)
                novo.tenant_id = clinica.id
                novo.save()
                confere(novo.unidade_id == principal.id, 'e o equipamento do formulário fica na principal')
            else:
                confere(False, 'o formulário do equipamento sem unidade passa', form.errors.as_json())

        print('=== 3. A Identidade grava na principal ===')
        perfil, _ = ClinicProfile.objects.get_or_create(tenant=clinica)
        ClinicProfile.objects.filter(id=perfil.id).update(
            address_line='Rua do Perfil Congelado, 1', phone='(11) 1111-1111',
        )
        principal.address_line, principal.phone = 'Rua da Principal, 2', '(11) 2222-2222'
        principal.save()
        cliente = Client(SERVER_NAME='localhost')
        cliente.force_login(dono.user)
        s = cliente.session
        s['tenant_id'] = str(clinica.id)
        s.save()

        html = cliente.get(reverse('tenancy:clinic')).content.decode()
        confere('Rua da Principal, 2' in html and 'Rua do Perfil Congelado' not in html,
                'a tela abre com o lugar da principal, não o do perfil')

        nome_antes = clinica.trade_name or ''
        dados = {
            'trade_name': nome_antes, 'address_line': 'Av. Endurecida, 400', 'address_district': 'Centro',
            'city': 'Santos', 'state': 'sp', 'postal_code': '11010-000', 'phone': '(13) 3333-4444',
            'email': 'contato@endurecida.example.com', 'website': '',
            'dpo_name': perfil.dpo_name, 'dpo_email': perfil.dpo_email, 'dpo_phone': perfil.dpo_phone,
        }
        antes_trilha = AuditEvent.objects.filter(action='tenancy.unidade_alterada', object_id=principal.id).count()
        resposta = cliente.post(reverse('tenancy:clinic'), dados)
        principal.refresh_from_db()
        perfil.refresh_from_db()
        confere(resposta.status_code == 302, 'a Identidade salva', resposta.status_code)
        confere((principal.address_line, principal.city, principal.state, principal.phone)
                == ('Av. Endurecida, 400', 'Santos', 'SP', '(13) 3333-4444'),
                'o lugar gravado na principal, com a UF em maiúsculas',
                (principal.address_line, principal.city, principal.state, principal.phone))
        confere((perfil.address_line, perfil.phone) == ('Rua do Perfil Congelado, 1', '(11) 1111-1111'),
                'o lugar do perfil não é escrito (fim da escrita dupla)')
        trilha = (AuditEvent.objects.filter(action='tenancy.unidade_alterada', object_id=principal.id)
                  .order_by('-created_at').first())
        confere(AuditEvent.objects.filter(action='tenancy.unidade_alterada', object_id=principal.id).count()
                == antes_trilha + 1, 'a mudança na trilha da unidade')
        metadados = str(trilha.integrity_metadata if trilha else '')
        confere('address_line' in metadados and 'Endurecida' not in metadados and '3333-4444' not in metadados,
                'a trilha com os nomes dos campos, sem os valores', metadados)

        resposta = cliente.post(reverse('tenancy:clinic'), dict(dados, address_line='Outra, 9', email='nao-e-email'))
        principal.refresh_from_db()
        confere(resposta.status_code == 200 and principal.address_line == 'Av. Endurecida, 400',
                'e-mail inválido volta na tela sem gravar o lugar', resposta.status_code)

        resposta = cliente.post(reverse('tenancy:clinic'), dados)
        confere(AuditEvent.objects.filter(action='tenancy.unidade_alterada', object_id=principal.id).count()
                == antes_trilha + 1, 'salvar sem mudar o lugar não grava trilha nova da unidade')

        print('=== 4. O perfil editado à mão não muda o papel ===')
        ClinicProfile.objects.filter(id=perfil.id).update(address_line='Rua Que Ninguém Lê, 0')
        do_lugar = Appointment.objects.filter(tenant=clinica, unidade_id=principal.id).exclude(
            status=AppointmentStatus.CANCELLED).first()
        if do_lugar is None:
            print('  (sem horário na principal; a mensagem não é conferida)')
        else:
            corpo = _confirmation_message(Appointment.objects.get(id=do_lugar.id), DeliveryChannel.EMAIL,
                                          motivo='booked')
            confere('Av. Endurecida, 400' in corpo and 'Ninguém Lê' not in corpo,
                    'o aviso de horário com o lugar da principal, nunca o do perfil')
        confere(set(CAMPOS_DO_LUGAR) <= {f.name for f in Unidade._meta.get_fields()},
                'os campos do lugar existem na unidade com os mesmos nomes')

        raise Desfazer
except Desfazer:
    pass

if failures:
    print(f'\nFALHA: {len(failures)} verificação(ões): ' + '; '.join(failures))
    raise SystemExit(1)
print('\nOK: a unidade é obrigatória onde o lugar sempre existe, o carimbo continua sendo a rede,\n'
      '    e o lugar tem uma fonte só — a unidade principal, gravada pela tela de Identidade.')
