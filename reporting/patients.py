import datetime
from decimal import Decimal

from django.db.models import Count, Min

from clinical.models import Encounter, EncounterDiagnosis, EncounterStatus
from patients.models import Patient, PatientStatus, RegistrationStage
from scheduling.models import Appointment, AppointmentStatus

SMALL_CELL_THRESHOLD = 5


def active_patients_count(tenant):
    """"Carteira ativa" -- current PatientStatus.ACTIVE count. Status is
    not versioned over time, so this is always "as of now", never a true
    historical point-in-time reconstruction (documented limitation).
    """
    return Patient.objects.filter(
        tenant=tenant, status=PatientStatus.ACTIVE,
        registration_stage=RegistrationStage.COMPLETE,
    ).count()


def _na_unidade(qs, unidade):
    """Recorta atendimentos pela unidade deles; `None` é a clínica inteira."""
    return qs if unidade is None else qs.filter(unidade=unidade)


def patients_seen(tenant, start, end, physician_membership=None, unidade=None):
    """COUNT DISTINCT(patient_id) em encounters finalizados no período."""
    qs = Encounter.objects.filter(
        tenant=tenant, status=EncounterStatus.FINALIZED, occurred_at__date__gte=start, occurred_at__date__lte=end,
    )
    if physician_membership is not None:
        qs = qs.filter(physician_membership=physician_membership)
    qs = _na_unidade(qs, unidade)
    return qs.values('patient_id').distinct().count()


def _first_finalized_date_per_patient(tenant, patient_ids=None):
    qs = Encounter.objects.filter(tenant=tenant, status=EncounterStatus.FINALIZED)
    if patient_ids is not None:
        qs = qs.filter(patient_id__in=patient_ids)
    return dict(
        qs.values('patient_id').annotate(first_at=Min('occurred_at')).values_list('patient_id', 'first_at'),
    )


def new_patients_count(tenant, start, end, unidade=None):
    """Primeira consulta finalizada no TENANT (não por médico) ocorrida no
    período -- a data de referência é a primeira data em qualquer médico.

    Com `unidade`: novo **na clínica** e atendido nesta unidade no período.
    O paciente é da clínica (decisão D2 das unidades), então quem já vinha à
    unidade A não vira "novo" ao passar pela B.
    """
    encounters_in_period = _na_unidade(Encounter.objects.filter(
        tenant=tenant, status=EncounterStatus.FINALIZED, occurred_at__date__gte=start, occurred_at__date__lte=end,
    ), unidade)
    patient_ids = list(encounters_in_period.values_list('patient_id', flat=True).distinct())
    first_dates = _first_finalized_date_per_patient(tenant, patient_ids)
    return sum(1 for pid, first_at in first_dates.items() if start <= first_at.date() <= end)


def returning_patients_count(tenant, start, end, unidade=None):
    """Atendimentos cujo paciente já tinha consulta finalizada anterior no
    escopo escolhido -- nunca inferido pelo tipo de agendamento. Com
    `unidade`, os atendimentos dela; a consulta anterior vale em qualquer
    unidade (o paciente é da clínica).
    """
    encounters_in_period = _na_unidade(Encounter.objects.filter(
        tenant=tenant, status=EncounterStatus.FINALIZED, occurred_at__date__gte=start, occurred_at__date__lte=end,
    ), unidade)
    # Uma consulta só, com `EXISTS` correlacionado (revisão de 2026-11-02,
    # W8). Antes era uma consulta por atendimento do período: o mês padrão
    # passava, e um ano inteiro com o histórico do iClin fazia milhares.
    # A regra é a mesma, linha a linha: anterior **estrito** no tempo.
    from django.db.models import Exists, OuterRef

    anterior = Encounter.objects.filter(
        tenant=tenant, status=EncounterStatus.FINALIZED, patient_id=OuterRef('patient_id'),
        occurred_at__lt=OuterRef('occurred_at'),
    )
    return encounters_in_period.filter(Exists(anterior)).count()


def no_show_rate(tenant, start, end, physician_membership=None, unidade=None):
    """faltas / (atendidos + faltas) das consultas com desfecho no período;
    canceladas e futuras ficam fora, e `n` volta sempre ao lado da taxa.

    **A regra é a das estatísticas da agenda** (`scheduling.estatisticas`),
    reaproveitada e não copiada (2026-11-22): falta é quem ocupou o horário
    e não apareceu, ou seja, a falta registrada **mais** o horário que
    terminou sem check-in; atendido é quem fez check-in ou teve atendimento
    aberto no prontuário. Antes só a falta registrada à mão contava, e a
    clínica quase nunca registra: Indicadores mostrava 0 faltas onde as
    Estatísticas do mês mostravam a falta sem check-in.
    """
    from scheduling.estatisticas import _por_tipo

    tenant_id = getattr(tenant, 'pk', tenant)
    medico_id = getattr(physician_membership, 'pk', physician_membership)
    _tipos, totais, _medicos = _por_tipo(
        tenant_id, start, end, medico_id, unidade_id=getattr(unidade, 'pk', unidade),
    )
    completed = totais['atendidos']
    no_show = totais['faltas']
    n = completed + no_show
    rate = Decimal(no_show) / Decimal(n) if n else None
    # O texto pronto evita o `default:` do template, que trata a taxa 0 como
    # vazia e mostrava "sem dados" num mês sem nenhuma falta.
    percentual = (f'{rate * 100:.1f}%'.replace('.', ',') if rate is not None else None)
    return {
        'rate': rate, 'percentual': percentual, 'n': n, 'completed': completed,
        'no_show': no_show, 'registradas': totais['faltas_registradas'],
        'sem_checkin': totais['sem_checkin'],
    }


def age_distribution(tenant, as_of_date):
    """Idade na data de corte; desconhecidos (sem birth_date) separados,
    nunca misturados na mediana/IQR.
    """
    patients = Patient.objects.filter(
        tenant=tenant, status=PatientStatus.ACTIVE,
        registration_stage=RegistrationStage.COMPLETE,
    )
    known_ages = []
    unknown_count = 0
    for patient in patients.only('birth_date', 'estimated_birth_year'):
        if patient.birth_date:
            age = (as_of_date - patient.birth_date).days / 365.25
            known_ages.append(age)
        else:
            unknown_count += 1
    known_ages.sort()
    n = len(known_ages)
    median = None
    iqr = None
    if n:
        median = known_ages[n // 2] if n % 2 else (known_ages[n // 2 - 1] + known_ages[n // 2]) / 2
        q1 = known_ages[n // 4]
        q3 = known_ages[(3 * n) // 4] if (3 * n) // 4 < n else known_ages[-1]
        iqr = (q1, q3)
    return {'n_known': n, 'n_unknown': unknown_count, 'median_years': median, 'iqr_years': iqr}


def location_distribution(tenant):
    """Pacientes distintos por município/UF; sem endereço exato; células
    pequenas (< SMALL_CELL_THRESHOLD) agregadas em "outros" para reduzir
    risco de reidentificação por subtração de totais.
    """
    rows = (
        Patient.objects.filter(tenant=tenant)
        .values('city', 'state').annotate(n=Count('id')).order_by('-n')
    )
    visible, suppressed_total = [], 0
    for row in rows:
        if not row['city'] and not row['state']:
            visible.append({'city': 'Desconhecido', 'state': '', 'n': row['n']})
        elif row['n'] < SMALL_CELL_THRESHOLD:
            suppressed_total += row['n']
        else:
            visible.append({'city': row['city'], 'state': row['state'], 'n': row['n']})
    if suppressed_total:
        visible.append({'city': 'Outros (células pequenas agregadas)', 'state': '', 'n': suppressed_total})
    return visible


def diagnosis_distribution(tenant, start, end):
    """Pacientes distintos por código e certeza clínica -- hipóteses e
    confirmados sempre em séries separadas, nunca somados.
    """
    qs = EncounterDiagnosis.objects.filter(
        tenant=tenant, encounter__status=EncounterStatus.FINALIZED,
        encounter__occurred_at__date__gte=start, encounter__occurred_at__date__lte=end,
    )
    result = {}
    for certainty in ('suspected', 'confirmed', 'refuted'):
        rows = (
            qs.filter(certainty=certainty)
            .values('code_snapshot').annotate(n=Count('encounter__patient_id', distinct=True))
            .order_by('-n')
        )
        result[certainty] = list(rows)
    return result


def _period_bounds(start, end):
    """As datas como `date`, venham da tela ou de um parâmetro JSON do Celery."""
    if isinstance(start, str):
        start = datetime.date.fromisoformat(start)
    if isinstance(end, str):
        end = datetime.date.fromisoformat(end)
    return start, end


def patients_seen_detail_count(tenant, start, end):
    """Quantas linhas o relatório teria, sem montar nenhuma.

    É o que decide se a exportação cabe na requisição ou vai para o worker
    (`reporting/services.py`), e por isso não pode ser "conta montando":
    um `COUNT(DISTINCT)` no banco custa o mesmo para dez ou dez mil
    pacientes.
    """
    start, end = _period_bounds(start, end)
    return (
        Encounter.objects
        .filter(tenant_id=tenant, status=EncounterStatus.FINALIZED,
                occurred_at__date__gte=start, occurred_at__date__lte=end)
        .values('patient_id').distinct().count()
    )


def patients_seen_detail_rows(tenant, start, end):
    """Row-level export backing the "Pacientes atendidos" indicator --
    one row per distinct patient with their earliest finalized encounter
    in the window. `start`/`end` arrive as ISO date strings when this runs
    through the export registry (Celery task params are plain JSON).
    """
    start, end = _period_bounds(start, end)
    encounters = Encounter.objects.filter(
        tenant_id=tenant, status=EncounterStatus.FINALIZED, occurred_at__date__gte=start, occurred_at__date__lte=end,
    ).select_related('patient').values('patient_id', 'patient__full_name').annotate(
        first_at=Min('occurred_at'),
    ).order_by('patient__full_name')
    return [
        {'patient_id': str(row['patient_id']), 'full_name': row['patient__full_name'], 'first_encounter_at': row['first_at'].isoformat()}
        for row in encounters
    ]


def followup_duration_years(tenant, patient_id):
    """Última menos primeira consulta finalizada, em dias/365,25. Paciente
    com uma única consulta tem duração observada ZERO -- nunca é
    apresentado como "perda de seguimento confirmada".
    """
    encounters = Encounter.objects.filter(
        tenant=tenant, patient_id=patient_id, status=EncounterStatus.FINALIZED,
    ).order_by('occurred_at')
    if not encounters.exists():
        return None
    first_at = encounters.first().occurred_at
    last_at = encounters.last().occurred_at
    return (last_at - first_at).days / 365.25
