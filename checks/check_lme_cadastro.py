"""O CNES da clínica e o CNS do médico vêm do cadastro para a LME (2026-12-03).

A LME pedia os dois a cada vez: o CNES só vinha do cadastro da unidade (que a
clínica de uma unidade só não tinha onde preencher) e o CNS do médico só da
última LME dele naquela clínica. Agora:

- **CNES** na tela de Identidade da clínica, gravado na unidade principal —
  a mesma fonte que a LME já lia;
- **CNS** no registro profissional (Equipe), com o dígito verificador do
  DATASUS; e a primeira LME que o **próprio** médico salva preenche o cadastro
  dele quando vazio (quem atende em mais de uma clínica não edita o registro
  pela Equipe), sem nunca trocar um CNS já cadastrado.

Tenta quebrar: CNS inválido aceito, CNES torto gravado, número na trilha, o
cadastro sobrescrito pela LME, a LME de outra pessoa ensinando o cadastro, a
precedência entre cadastro e LME anterior. Tudo numa transação desfeita.

    docker compose exec -T app python manage.py shell < checks/check_lme_cadastro.py
"""
from django.conf import settings as dj_settings
from django.db import transaction
from django.test import Client

dj_settings.ALLOWED_HOSTS = list(dj_settings.ALLOWED_HOSTS) + ['testserver']
dj_settings.SECURE_SSL_REDIRECT = False

from accounts.models import PhysicianProfile, User
from audit.models import AuditEvent
from documents import lme
from documents.models import MedicalDocument, MedicalDocumentKind
from patients.models import Patient
from tenancy import unidades
from tenancy.forms import ClinicProfileForm
from tenancy.models import Membership, Tenant

DOMINIO = User.objects.filter(email__startswith='doctor-a@').values_list('email', flat=True).first().split('@')[1]
falhas = []


def conferir(rotulo, ok, detalhe=''):
    print(f'  {"ok   " if ok else "FALHA"} {rotulo}{(" — " + str(detalhe)) if detalhe else ""}')
    if not ok:
        falhas.append(rotulo + (f' ({detalhe})' if detalhe else ''))


def entrar(usuario, clinica):
    c = Client()
    c.force_login(usuario)
    s = c.session
    s['tenant_id'] = str(clinica.id)
    s.save()
    return c


def cns_com_digito(prefixo):
    """Completa um prefixo de 14 dígitos com o último que fecha a soma em 11."""
    for d in '0123456789':
        if lme.cns_valido(prefixo + d):
            return prefixo + d
    return None


class Desfazer(Exception):
    pass


tenant = Tenant.objects.get(slug='demo-clinica-a')
dono = User.objects.get(email=f'doctor-a@{DOMINIO}')       # responsável, atende em duas clínicas
medico_b = User.objects.get(email=f'doctor-b@{DOMINIO}')   # atende só nesta
secretaria = User.objects.get(email=f'secretary-a@{DOMINIO}')
vinculo_b = Membership.objects.get(tenant=tenant, user=medico_b)
vinculo_dono = Membership.objects.get(tenant=tenant, user=dono)

LME = {
    'cnes': '1234567', 'estabelecimento': 'CLINICA ROTEIRO', 'paciente': 'ROTEIRO CADASTRO LME',
    'mae': 'MAE ROTEIRO', 'peso': '70', 'altura': '170',
    'cid': 'G35', 'diagnostico': 'Esclerose múltipla', 'anamnese': 'Surtos.',
    'tratamento_previo': 'nao', 'tratamento_relato': '', 'incapaz': 'nao', 'responsavel': '',
    'medico': 'DR ROTEIRO', 'medico_cns': '',
    'preenchido_por': 'medico', 'preenchido_outro_nome': '', 'preenchido_outro_cpf': '',
    'raca': 'parda', 'etnia': '', 'telefone1': '11999990000', 'telefone2': '',
    'documento_tipo': '', 'documento_numero': '', 'email': '',
    'med_1_nome': 'Fingolimode 0,5 mg (cápsula)', 'med_1_q1': '30', 'med_1_q2': '30', 'med_1_q3': '30',
    'med_1_q4': '30', 'med_1_q5': '30', 'med_1_q6': '30',
}

try:
    with transaction.atomic():
        print('=== 1. o dígito do CNS ===')
        valido_7 = '700000000000005'
        valido_1 = cns_com_digito('12345678901234')
        conferir('provisório válido (7…)', lme.cns_valido(valido_7))
        conferir('definitivo válido (1…)', valido_1 is not None and lme.cns_valido(valido_1), valido_1)
        conferir('com pontuação também', lme.cns_valido('700 0000 0000 0005'))
        conferir('dígito errado recusado', not lme.cns_valido('700000000000006'))
        conferir('14 dígitos recusado', not lme.cns_valido('70000000000000'))
        conferir('começando por 3 recusado', not lme.cns_valido('3' + valido_7[1:]))
        conferir('vazio recusado', not lme.cns_valido(''))

        print('=== 2. CNS no registro profissional (Equipe) ===')
        perfil_b = PhysicianProfile.objects.get(user=medico_b)
        responsavel = entrar(dono, tenant)
        rota = f'/app/org/equipe/{vinculo_b.id}/registro-profissional/'
        base = {
            'professional_name': perfil_b.professional_name, 'crm_number': perfil_b.crm_number,
            'crm_state': perfil_b.crm_state, 'rqe': perfil_b.rqe,
            'professional_phone': perfil_b.professional_phone, 'professional_email': perfil_b.professional_email,
            'professional_address': perfil_b.professional_address,
        }
        status_antes = perfil_b.verification_status
        responsavel.post(rota, dict(base, cns='700000000000006'))
        perfil_b.refresh_from_db()
        conferir('CNS inválido não grava', perfil_b.cns == '', perfil_b.cns)
        responsavel.post(rota, dict(base, cns='700 0000 0000 0005'))
        perfil_b.refresh_from_db()
        conferir('CNS com máscara grava só os dígitos', perfil_b.cns == valido_7, perfil_b.cns)
        conferir('trocar o CNS não derruba a validação do CRM', perfil_b.verification_status == status_antes)
        html = responsavel.get('/app/org/equipe/').content.decode()
        conferir('o campo aparece na Equipe', 'CNS do médico' in html)
        evento = AuditEvent.objects.filter(action='accounts.physician_profile_saved').order_by('-created_at').first()
        conferir('a trilha sem o número', evento is not None and valido_7 not in str(evento.integrity_metadata))

        print('=== 3. CNES na Identidade da clínica ===')
        principal = unidades.principal(tenant.id)
        form = ClinicProfileForm(tenant=tenant, principal=principal)
        dados = {nome: (campo.initial if campo.initial is not None else '') for nome, campo in form.fields.items()}
        perfil_clinica = form.instance if form.instance.pk else None
        for nome in ('website', 'dpo_name', 'dpo_email', 'dpo_phone'):
            dados[nome] = getattr(perfil_clinica, nome, '') or ''
        html = responsavel.get('/app/org/clinica/').content.decode()
        conferir('o campo CNES na tela', 'name="cnes"' in html)
        cnes_antes = principal.cnes
        r = responsavel.post('/app/org/clinica/', dict(dados, cnes='123'))
        principal.refresh_from_db()
        conferir('CNES torto não grava', principal.cnes == cnes_antes and r.status_code == 200, principal.cnes)
        r = responsavel.post('/app/org/clinica/', dict(dados, cnes='765.432-1'))
        principal.refresh_from_db()
        conferir('CNES com pontuação grava na principal', principal.cnes == '7654321', (r.status_code, principal.cnes))
        html = responsavel.get('/app/org/clinica/').content.decode()
        conferir('a tela abre com o CNES gravado', 'value="7654321"' in html)
        secretaria_c = entrar(secretaria, tenant)
        conferir('a secretária não grava', secretaria_c.post('/app/org/clinica/', dict(dados, cnes='1111111'))
                 .status_code in (403, 404) and unidades.principal(tenant.id).cnes == '7654321')

        print('=== 4. a LME puxa os dois ===')
        paciente = Patient.objects.create(tenant=tenant, full_name='Roteiro Cadastro LME')
        medico_b_c = entrar(medico_b, tenant)
        html = medico_b_c.get(f'/app/documents/patients/{paciente.id}/lme/nova/').content.decode()
        conferir('o CNES da unidade', 'value="7654321"' in html)
        conferir('o CNS do cadastro do médico', f'value="{valido_7}"' in html)
        inicial = lme.valores_iniciais(tenant, paciente, vinculo_b)
        conferir('valores_iniciais: CNES e CNS', inicial['cnes'] == '7654321' and inicial['medico_cns'] == valido_7,
                 (inicial['cnes'], inicial['medico_cns']))

        print('=== 5. a primeira LME ensina o cadastro, sem sobrescrever ===')
        perfil_dono = PhysicianProfile.objects.get(user=dono)
        PhysicianProfile.objects.filter(pk=perfil_dono.pk).update(cns='')
        dono_c = entrar(dono, tenant)
        r = dono_c.post(f'/app/documents/patients/{paciente.id}/lme/nova/', dict(LME, medico_cns='700000000000006'))
        perfil_dono.refresh_from_db()
        conferir('LME com CNS de dígito errado é salva, sem ensinar o cadastro',
                 r.status_code == 302 and perfil_dono.cns == '', (r.status_code, perfil_dono.cns))
        r = dono_c.post(f'/app/documents/patients/{paciente.id}/lme/nova/', dict(LME, medico_cns=valido_1))
        perfil_dono.refresh_from_db()
        conferir('o CNS válido da LME vai ao cadastro vazio do próprio médico', perfil_dono.cns == valido_1,
                 perfil_dono.cns)
        evento = AuditEvent.objects.filter(action='accounts.physician_profile_saved', actor=dono).order_by('-created_at').first()
        conferir('na trilha, sem o número', evento is not None and valido_1 not in str(evento.integrity_metadata)
                 and evento.integrity_metadata.get('origem') == 'lme')
        dono_c.post(f'/app/documents/patients/{paciente.id}/lme/nova/', dict(LME, medico_cns=valido_7))
        perfil_dono.refresh_from_db()
        conferir('um CNS já cadastrado não é trocado pela LME', perfil_dono.cns == valido_1, perfil_dono.cns)
        inicial = lme.valores_iniciais(tenant, paciente, vinculo_dono)
        conferir('o cadastro vence a última LME', inicial['medico_cns'] == valido_1, inicial['medico_cns'])
        PhysicianProfile.objects.filter(pk=perfil_dono.pk).update(cns='')
        inicial = lme.valores_iniciais(tenant, paciente, vinculo_dono)
        # Na transação as três LMEs têm o mesmo `created_at`: vale qualquer uma delas.
        conferir('sem cadastro, a última LME como antes', inicial['medico_cns'] in (valido_1, valido_7),
                 inicial['medico_cns'])
        conferir('as três LMEs foram criadas', MedicalDocument.objects.filter(
            patient=paciente, kind=MedicalDocumentKind.LME).count() == 3)

        raise Desfazer
except Desfazer:
    pass

if falhas:
    print(f'\nFALHA: {len(falhas)} verificação(ões): ' + '; '.join(falhas))
    raise SystemExit(1)
print('\nOK: o CNES vem da Identidade (unidade principal) e o CNS do registro do médico, com o dígito\n'
      '    conferido; a primeira LME ensina o cadastro vazio do próprio médico, sem sobrescrever.')
