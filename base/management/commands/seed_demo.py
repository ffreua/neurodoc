from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone

DEMO_MARKER = 'demo-clinica'


class Command(BaseCommand):
    help = (
        'Idempotent synthetic fixtures: two demo tenants, users/memberships, '
        'patients, contacts, observations, coverage and a sample catalog release. '
        'No real e-mail/SMS is sent and no real PFX is used. Refuses to run '
        'unless NEURODOC_DEMO_ALLOWED=True (never the default in production).'
    )

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.NEURODOC_DEMO_ALLOWED:
            raise CommandError('NEURODOC_DEMO_ALLOWED is False; refusing to seed demo data')

        from accounts.models import User
        from catalogs.importers import activate_release, import_catalog
        from catalogs.models import CatalogRelease
        from exams.provisioning import ensure_default_template
        from patients.contacts import SELF_RELATIONSHIP
        from patients.models import (
            HealthPlan, HealthPlanKind, Insurer, ObservationKind, Patient, PatientCoverage,
            SexAtRegistration,
        )
        from scheduling.models import Appointment, AppointmentStatus
        from tenancy.models import Membership, MembershipStatus, Role, Tenant, TenantStatus
        from tenancy.plans import PlanCode

        counts = {'tenants': 0, 'users': 0, 'memberships': 0, 'patients': 0, 'contacts': 0, 'observations': 0, 'coverages': 0}

        def get_or_create_user(email, **extra):
            user, created = User.objects.get_or_create(
                email=email, defaults={'is_active': True, **extra},
            )
            if created:
                user.set_password('DemoS3nha!123')
                user.save(update_fields=['password'])
                counts['users'] += 1
            user.email_verified_at = user.email_verified_at or timezone.now()
            user.save(update_fields=['email_verified_at'])
            return user

        def get_or_create_tenant(slug, legal_name, cnpj, plan):
            """Cria a clínica de demonstração no plano indicado.

            As duas ficam em planos diferentes de propósito, como já ficam
            em dias e durações de agenda diferentes: um limite igual nas
            duas não revelaria cota vazando de um inquilino para o outro.

            O plano é ajustado também quando a clínica já existe. Antes
            desta mudança toda clínica nascia `free`, e `get_or_create` não
            altera o que já está lá — a demonstração ficaria com as duas no
            limite de 50 pacientes e 1 médico, o que bloquearia a própria
            semeadura que tenta criar dois médicos na Clínica A.
            """
            tenant, created = Tenant.objects.get_or_create(
                slug=slug, defaults={
                    'legal_name': legal_name, 'cnpj': cnpj,
                    'status': TenantStatus.ACTIVE, 'plan': plan,
                },
            )
            if created:
                counts['tenants'] += 1
            # A unidade principal, como em toda clínica criada pelo sistema.
            from tenancy.unidades import garantir_principal

            garantir_principal(tenant.id)
            if tenant.plan != plan and not created:
                tenant.plan = plan
                tenant.save(update_fields=['plan'])
            # O roteiro de exame vem junto, como vem em qualquer clínica
            # criada pelo sistema. Sem isto, a demonstração recém-semeada
            # abre o exame neurológico num aviso pedindo um comando de
            # terminal -- e foi assim que ele foi parar nas capturas do
            # manual.
            if ensure_default_template(tenant.id) is not None:
                counts['roteiros'] = counts.get('roteiros', 0) + 1
            return tenant

        def get_or_create_membership(tenant, user, roles):
            membership, created = Membership.objects.get_or_create(
                tenant=tenant, user=user, defaults={
                    'roles': roles, 'status': MembershipStatus.ACTIVE, 'activated_at': timezone.now(),
                },
            )
            if created:
                counts['memberships'] += 1
            return membership

        def get_or_create_patient(tenant, full_name, **fields):
            patient, created = Patient.objects.get_or_create(
                tenant=tenant, full_name=full_name, defaults=fields,
            )
            if created:
                counts['patients'] += 1
            return patient

        from accounts.models import PhysicianProfile

        def get_or_create_physician_profile(user, crm_number, professional_name):
            """Perfil médico **verificado**.

            `Membership.can_practice_clinically()` exige um `PhysicianProfile`
            verificado além do papel `doctor`: o papel sozinho não habilita
            emitir receita ou laudo. Com o perfil em `pending` — o padrão do
            modelo — o médico entra no sistema, navega e não consegue assinar
            documento nenhum, sem que a tela diga o porquê.

            Verificar aqui vale porque isto é fixture de demonstração. Em
            produção a verificação do CRM é ato de quem administra a
            plataforma, e não algo que o próprio cadastro concede.
            """
            profile, created = PhysicianProfile.objects.get_or_create(
                user=user,
                defaults={
                    'professional_name': professional_name, 'crm_number': crm_number,
                    'crm_state': 'SP',
                    'professional_email': user.email,
                    'professional_phone': '+551133330000',
                    'professional_address': 'Rua Demonstração, 100 — São Paulo/SP (demo)',
                },
            )
            if profile.verification_status != PhysicianProfile.VerificationStatus.VERIFIED:
                profile.verification_status = PhysicianProfile.VerificationStatus.VERIFIED
                profile.save(update_fields=['verification_status'])
            if created:
                counts['physician_profiles'] = counts.get('physician_profiles', 0) + 1
            return profile

        # --- Clinica A: two doctors, one secretary, one manager ---
        #
        # Os quatro papéis existem aqui de propósito: a matriz de permissões
        # só é testável com uma conta de cada. Entrar sempre como owner
        # esconde exatamente o que se quer conferir — o que a secretária
        # **não** vê, o que o gestor não pode assinar, a agenda que o médico
        # não-dono não configura.
        tenant_a = get_or_create_tenant(
            f'{DEMO_MARKER}-a', 'Clinica Demo A Neurologia Ltda', '11444777000161',
            PlanCode.COMPLETE,
        )
        doctor_a = get_or_create_user('doctor-a@demo.neurodoc.local', first_name='Ana', last_name='Neuro')
        doctor_b = get_or_create_user('doctor-b@demo.neurodoc.local', first_name='Bruno', last_name='Clínico')
        secretary_a = get_or_create_user('secretary-a@demo.neurodoc.local', first_name='Bia', last_name='Secretaria')
        manager_a = get_or_create_user('manager-a@demo.neurodoc.local', first_name='Célia', last_name='Gestora')
        get_or_create_membership(tenant_a, doctor_a, [Role.OWNER, Role.DOCTOR])
        get_or_create_membership(tenant_a, doctor_b, [Role.DOCTOR])
        get_or_create_membership(tenant_a, secretary_a, [Role.SECRETARY])
        get_or_create_membership(tenant_a, manager_a, [Role.MANAGER])
        membership_doctor_a = Membership.objects.get(tenant=tenant_a, user=doctor_a)
        membership_doctor_b = Membership.objects.get(tenant=tenant_a, user=doctor_b)

        get_or_create_physician_profile(doctor_a, '12345', 'Dra. Ana Neuro')
        get_or_create_physician_profile(doctor_b, '54321', 'Dr. Bruno Clínico')

        adult = get_or_create_patient(
            tenant_a, 'Carlos Adulto da Silva', birth_date=date(1980, 5, 10),
            cpf='11144477735', sex_at_registration=SexAtRegistration.MALE,
            responsible_membership=membership_doctor_a, city='São Paulo', state='SP',
        )
        if not adult.observations.exists():
            adult.observations.create(tenant=tenant_a, kind=ObservationKind.WEIGHT, numeric_value=Decimal('82.50'), unit='kg', observed_at=timezone.now() - timedelta(days=30))
            adult.observations.create(tenant=tenant_a, kind=ObservationKind.HEIGHT, numeric_value=Decimal('1.75'), unit='m', observed_at=timezone.now() - timedelta(days=365))
            counts['observations'] += 2
        if not adult.contacts.exists():
            adult.contacts.create(
                tenant=tenant_a, name='CARLOS ADULTO DA SILVA', relationship=SELF_RELATIONSHIP,
                phone='+5511999990001', authorized_for_documents=True,
            )
            counts['contacts'] += 1

        minor = get_or_create_patient(
            tenant_a, 'Joao Menor Pereira', birth_date=date(2015, 3, 1),
            cpf=None, sex_at_registration=SexAtRegistration.MALE,
            responsible_membership=membership_doctor_a,
        )
        if not minor.contacts.exists():
            minor.contacts.create(
                tenant=tenant_a, name='Maria Pereira (mãe)', relationship='mãe',
                phone='+5511999990002', authorized_for_documents=True,
                legal_authority=True, authority_evidence='Certidão de nascimento apresentada no cadastro (demo)',
            )
            counts['contacts'] += 1

        unknown_dob = get_or_create_patient(
            tenant_a, 'Paciente Sem Data De Nascimento Conhecida',
            birth_date=None, birth_date_unknown_reason='Documentação extraviada; paciente em situação de rua',
            cpf=None,
        )

        insurer_a = Insurer.objects.get_or_create(tenant=tenant_a, name='Amil (demo)')[0]
        plan_a = HealthPlan.objects.get_or_create(
            tenant=tenant_a, insurer=insurer_a, name='Amil 400 (demo)',
            defaults={'kind': HealthPlanKind.HOSPITALAR},
        )[0]
        # Uma segunda operadora/plano para que a escolha de plano no cadastro
        # do paciente seja exercitável com mais de uma opção.
        insurer_b = Insurer.objects.get_or_create(tenant=tenant_a, name='Unimed (demo)')[0]
        HealthPlan.objects.get_or_create(
            tenant=tenant_a, insurer=insurer_b, name='Unimed Nacional (demo)',
            defaults={'kind': HealthPlanKind.REFERENCIA},
        )
        if not PatientCoverage.objects.filter(tenant=tenant_a, patient=adult).exists():
            PatientCoverage.objects.create(
                tenant=tenant_a, patient=adult, plan=plan_a,
                member_number='DEMO-0001', starts_on=timezone.localdate() - timedelta(days=200),
            )
            counts['coverages'] += 1

        # --- Clinica B: a segunda organização do mesmo usuário ---
        #
        # Existe para exercitar a troca de organização, e para isso precisa
        # ser uma clínica de verdade: com o mesmo usuário como responsável,
        # com grade publicada e com paciente. Antes ela tinha um paciente,
        # nenhuma regra de agenda e o usuário só como `doctor` — então
        # trocar para ela abria uma agenda vazia e sem o menu de
        # organização, o que se lê como "as funcionalidades não chegaram
        # aqui" quando na verdade é a organização que está vazia.
        #
        # As duas clínicas são deliberadamente diferentes: dias e durações
        # próprios, e o `manager` só existe na A. É o que revela dado
        # vazando de um inquilino para o outro — duas cópias iguais
        # esconderiam exatamente isso.
        tenant_b = get_or_create_tenant(
            f'{DEMO_MARKER}-b', 'Clinica Demo B Neurocirurgia Ltda', '11444777000242',
            PlanCode.BASIC,
        )
        get_or_create_membership(tenant_b, doctor_a, [Role.OWNER, Role.DOCTOR])
        membership_doctor_a_b = Membership.objects.get(tenant=tenant_b, user=doctor_a)
        if Role.OWNER not in (membership_doctor_a_b.roles or []):
            # `get_or_create` não altera o que já existe: a clínica criada
            # antes desta mudança ficaria sem responsável para sempre.
            membership_doctor_a_b.roles = [Role.OWNER, Role.DOCTOR]
            membership_doctor_a_b.save(update_fields=['roles'])

        get_or_create_membership(tenant_b, secretary_a, [Role.SECRETARY])

        get_or_create_patient(
            tenant_b, 'Fernanda Exemplo Souza', birth_date=date(1992, 11, 20),
            cpf='93541134780', sex_at_registration=SexAtRegistration.FEMALE,
        )
        get_or_create_patient(
            tenant_b, 'Ricardo Neurocirurgia Demo', birth_date=date(1971, 2, 9),
            cpf='40364168048', sex_at_registration=SexAtRegistration.MALE,
            responsible_membership=membership_doctor_a_b, city='Campinas', state='SP',
        )

        # --- Multiple dates: a completed visit (with a finalized encounter,
        # a return visit, a no-show, and an upcoming booking) so H-20 has
        # faltas/retornos/planos/particular to point at without relying on
        # whatever a prior manual smoke test happened to leave behind ---
        from clinical.finalization import finalize_encounter
        from clinical.models import Encounter, EncounterStatus
        from finance.models import FeeSchedule, PaymentCategory
        from finance.payments import record_payment
        from finance.pricing import create_fee_schedule
        from finance.receivables import create_receivable_for_encounter
        from scheduling.models import AppointmentType, AvailabilityRule
        from scheduling.services import SchedulingError, reserve_appointment
        from tenancy.context import AccessContext
        import uuid as uuid_module

        AvailabilityRule.objects.get_or_create(
            tenant=tenant_a, physician_membership=membership_doctor_a, weekday=0,
            # `starts_on` nao tem default no modelo, e e obrigatorio. Esta
            # chamada o omitia e as outras tres nao -- um banco que ja tinha
            # a regra nunca executava este ramo, entao o defeito so aparecia
            # numa instalacao nova. Ou seja: a semeadura estava quebrada
            # justamente para quem instalava o sistema pela primeira vez.
            #
            # Vale desde antes de hoje pelo mesmo motivo das outras: grade
            # publicada a partir de hoje faz a semana corrente abrir pela
            # metade.
            defaults={'local_start': timezone.datetime.min.time().replace(hour=9),
                      'local_end': timezone.datetime.min.time().replace(hour=17),
                      'slot_minutes': 30,
                      'starts_on': timezone.localdate() - timedelta(days=30)},
        )
        # O médico não-dono precisa de grade própria, senão a agenda dele abre
        # vazia e não dá para exercitar o que ele vê da agenda de outro. Dias
        # e célula diferentes de propósito: é o que revela troca de médico
        # feita pela metade, quando a tela mostra a grade de um e os horários
        # do outro.
        for weekday in (1, 3):
            AvailabilityRule.objects.get_or_create(
                tenant=tenant_a, physician_membership=membership_doctor_b, weekday=weekday,
                defaults={'local_start': timezone.datetime.min.time().replace(hour=8),
                          'local_end': timezone.datetime.min.time().replace(hour=14),
                          'slot_minutes': 20,
                          # Vale desde antes de hoje para a agenda já abrir com
                          # horários; publicada a partir de hoje, a semana
                          # corrente sairia pela metade.
                          'starts_on': timezone.localdate() - timedelta(days=30)},
            )

        # A Clínica B precisa de grade própria pelo mesmo motivo: trocar de
        # organização e encontrar a agenda vazia não se distingue, para quem
        # olha, de uma funcionalidade que não chegou àquela clínica.
        for weekday in (2, 4):
            AvailabilityRule.objects.get_or_create(
                tenant=tenant_b, physician_membership=membership_doctor_a_b, weekday=weekday,
                defaults={'local_start': timezone.datetime.min.time().replace(hour=13),
                          'local_end': timezone.datetime.min.time().replace(hour=19),
                          'slot_minutes': 30,
                          'starts_on': timezone.localdate() - timedelta(days=30)},
            )

        demo_ctx = AccessContext(
            user_id=doctor_a.id, tenant_id=tenant_a.id, membership_id=membership_doctor_a.id,
            permissions=frozenset(), request_id=uuid_module.uuid4(),
        )

        def _next_monday(base):
            candidate = base
            while candidate.weekday() != 0:
                candidate += timedelta(days=1)
            return candidate

        counts.setdefault('encounters', 0)
        counts.setdefault('appointments', 0)

        if not Encounter.objects.filter(tenant=tenant_a, patient=adult, status=EncounterStatus.FINALIZED).exists():
            first_visit_at = timezone.now() - timedelta(days=60)
            first_encounter = Encounter.objects.create(
                tenant=tenant_a, patient=adult, physician_membership=membership_doctor_a,
                occurred_at=first_visit_at, chief_complaint='Cefaleia recorrente há 3 meses (demo)',
                hpi='Dor pulsátil, unilateral, sem aura (demo).', plan_text='Observação e diário de crises (demo).',
            )
            finalize_encounter(demo_ctx, first_encounter, membership_doctor_a)
            return_visit_at = timezone.now() - timedelta(days=20)
            return_encounter = Encounter.objects.create(
                tenant=tenant_a, patient=adult, physician_membership=membership_doctor_a,
                occurred_at=return_visit_at, chief_complaint='Retorno — mesma queixa, melhora parcial (demo)',
                hpi='Redução de frequência das crises (demo).', plan_text='Manter conduta (demo).',
            )
            finalize_encounter(demo_ctx, return_encounter, membership_doctor_a)
            counts['encounters'] += 2


        # --- Honorarios e recebiveis ---
        #
        # Isto ficava dentro da guarda "ja existe atendimento finalizado?",
        # logo acima, e a consequencia so aparecia num banco que ja tinha
        # sido semeado antes deste bloco existir: os atendimentos estavam
        # la, a guarda pulava tudo, e a clinica de demonstracao ficava com
        # **zero** recebiveis -- a tela Financeiro abria dizendo "nenhum
        # recebivel no periodo" para sempre. Foi assim que o manual quase
        # publicou uma captura de tela vazia ilustrando o artigo de
        # financeiro.
        #
        # Sao dois fatos diferentes e cada um se verifica sozinho: existe
        # atendimento finalizado, e existe preco para cobrar por ele.
        # Duas tabelas, e nao uma. So havia a particular, e a unica
        # paciente com atendimento finalizado tem convenio ativo -- entao
        # `create_receivable_for_encounter` resolvia o preco como
        # `insurance`, nao achava regra e devolvia `None`, **em silencio**
        # (ele grava `receivable_pricing_missing` na trilha e segue). A
        # clinica de demonstracao ficava sem nenhum recebivel sem que nada
        # na tela dissesse por que.
        for categoria, bruto, medico, plano in (
            (PaymentCategory.PRIVATE, Decimal('350.00'), Decimal('280.00'), None),
            (PaymentCategory.INSURANCE, Decimal('180.00'), Decimal('144.00'), plan_a),
        ):
            if not FeeSchedule.objects.filter(
                tenant=tenant_a, physician=membership_doctor_a, plan=plano,
                payment_category=categoria,
            ).exists():
                create_fee_schedule(
                    tenant_a, categoria, bruto, medico,
                    timezone.localdate() - timedelta(days=400),
                    physician=membership_doctor_a, plan=plano,
                )

        # `create_receivable_for_encounter` ja e idempotente por
        # (inquilino, atendimento, tipo de cobranca) -- repetir a semeadura
        # nao duplica cobranca.
        finalizados = Encounter.objects.filter(
            tenant=tenant_a, status=EncounterStatus.FINALIZED,
        ).order_by('occurred_at')
        for posicao, encounter in enumerate(finalizados):
            receivable = create_receivable_for_encounter(encounter, doctor_a.id)
            if receivable is None or receivable.payments.exists():
                continue
            # O primeiro sai quitado e os demais ficam em aberto. Pagar
            # todos deixava a lista inteira verde, e uma tela em que nada
            # esta pendente nao mostra para que serve a tela.
            if posicao == 0:
                record_payment(receivable, receivable.charged_amount, 'pix', doctor_a.id)
            counts['receivables'] = counts.get('receivables', 0) + 1

        def reserve_demo_slot(patient, starts_at, minutes, appointment_type):
            """Reserva um horario de demonstracao, e desiste se ele ja estiver ocupado.

            As duas datas abaixo sao moveis: derivam de `timezone.localdate()`, entao
            uma semente rodada na quarta e outra rodada no sabado miram
            celulas diferentes da agenda. A guarda por `starts_at` exato so
            reconhece o que esta semente criou -- horario ocupado por outra
            coisa (um roteiro de `checks/` interrompido, um teste manual)
            cai na restricao de sobreposicao, e a excecao derruba a
            transacao inteira: nenhum paciente, nenhum atendimento, nenhum
            catalogo. Uma sobra de smoke test apagava toda a semeadura.

            O horario e ilustrativo; a falta dele nao invalida o resto. Por
            isso aqui se desiste, e o comando diz quantos horarios ficaram
            de fora, em vez de fingir que semeou tudo.
            """
            if Appointment.objects.filter(
                tenant=tenant_a, patient=patient, starts_at=starts_at,
            ).exists():
                return None
            try:
                # Savepoint proprio: sem ele, a violacao da restricao marca a
                # transacao externa como quebrada no PostgreSQL, e o `except`
                # pegaria a excecao so para o proximo `INSERT` falhar com
                # "current transaction is aborted".
                with transaction.atomic():
                    return reserve_appointment(
                        demo_ctx, patient, membership_doctor_a, starts_at,
                        starts_at + timedelta(minutes=minutes), appointment_type,
                    )
            except (SchedulingError, ValidationError, IntegrityError):
                counts['appointments_skipped'] = counts.get('appointments_skipped', 0) + 1
                return None

        past_monday = _next_monday(timezone.localdate() - timedelta(days=10))
        no_show_starts_at = timezone.make_aware(timezone.datetime.combine(past_monday, timezone.datetime.min.time().replace(hour=10)))
        no_show_appt = reserve_demo_slot(minor, no_show_starts_at, 30, AppointmentType.FIRST_VISIT)
        if no_show_appt is not None:
            no_show_appt.status = AppointmentStatus.NO_SHOW
            no_show_appt.save(update_fields=['status'])
            counts['appointments'] += 1

        future_monday = _next_monday(timezone.localdate() + timedelta(days=7))
        upcoming_starts_at = timezone.make_aware(timezone.datetime.combine(future_monday, timezone.datetime.min.time().replace(hour=11)))
        if reserve_demo_slot(adult, upcoming_starts_at, 30, AppointmentType.FOLLOW_UP) is not None:
            counts['appointments'] += 1


        # --- A synthetic failure: an attachment that failed the malware
        # scan, kept quarantined with a visible (synthetic) error, never
        # silently available -- exactly the failure mode H-20 asks to see
        # demonstrated without any real malicious content involved ---
        from documents.models import Attachment, AttachmentClassification, AttachmentScanStatus

        counts.setdefault('attachments', 0)
        if not Attachment.objects.filter(tenant=tenant_a, patient=adult, scan_status=AttachmentScanStatus.REJECTED).exists():
            Attachment.objects.create(
                tenant=tenant_a, patient=adult, storage_key='', original_name='exame_externo_demo.pdf',
                mime='application/pdf', bytes=1024, sha256='0' * 64,
                classification=AttachmentClassification.CLINICAL, scan_status=AttachmentScanStatus.REJECTED,
                scan_error='Falha sintética de demonstração — antivírus indisponível ao processar (demo)',
                uploaded_by=doctor_a,
            )
            counts['attachments'] += 1

        # --- Catalogo de amostra: so quando nao ha catalogo de verdade ---
        #
        # A amostra existe para que os apps tenham alguma linha de
        # `DiagnosisCode`/`ProcedureCode` a que se referir num banco recem
        # criado. Sao 10 codigos de CID e 6 de TUSS.
        #
        # **Ela nunca pode vencer um catalogo real.** Ate aqui, a guarda era
        # "a release SAMPLE-2026 ja existe?", e ela `activate_release`
        # incondicionalmente: num banco onde a amostra ja estava, o ramo era
        # pulado e tudo funcionava; num banco novo, a semeadura rodava
        # **depois** da importacao do CID-10 oficial e rebaixava 14.233
        # codigos para 10, marcando o catalogo de verdade como
        # `superseded`.
        #
        # O sintoma era uma busca que nao acha "doenca parkinson" numa
        # instalacao recem montada -- justamente onde ninguem desconfia do
        # catalogo. A guarda passou a ser sobre o que **esta ativo**, que e
        # a pergunta certa: fixture nao e catalogo.
        from catalogs.models import CatalogReleaseStatus

        sample_dir = Path(settings.BASE_DIR) / 'catalogs' / 'sample_data'
        amostras = [
            ('CID10', 'cid10_sample.csv',
             'Subconjunto sintético para desenvolvimento; não é o catálogo oficial CID-10.'),
            ('TUSS', 'tuss_sample.csv',
             'Subconjunto sintético para desenvolvimento; não é a tabela TUSS oficial.'),
        ]
        for sistema, arquivo, nota in amostras:
            if CatalogRelease.objects.filter(
                system=sistema, status=CatalogReleaseStatus.ACTIVE,
            ).exists():
                counts['catalogos_preservados'] = counts.get('catalogos_preservados', 0) + 1
                continue
            if CatalogRelease.objects.filter(system=sistema, version='SAMPLE-2026').exists():
                continue
            content = (sample_dir / arquivo).read_text(encoding='utf-8')
            _, release = import_catalog(sistema, 'SAMPLE-2026', content,
                                        license_note=nota, dry_run=False)
            activate_release(release)

        self.stdout.write(self.style.SUCCESS(f'seed_demo complete: {counts}'))
