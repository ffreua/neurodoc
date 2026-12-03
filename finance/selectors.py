from .models import AdjustmentType, FinancialAdjustment, Payment, Receivable


def visible_receivables(tenant):
    """Cobranças ainda abertas na visão operacional e gerencial."""
    return Receivable.objects.filter(
        tenant=tenant,
        archived_at__isnull=True,
        doctor_share_paid_at__isnull=True,
    )


def competence_view(tenant, start_date, end_date, unidade=None):
    """Accrual basis: charges recognized in the period they were *earned*
    (the encounter's own date), regardless of when money actually arrives.

    `unidade` recorta pela unidade **da cobrança** (gravada na origem desde a
    Entrega 1 das unidades); `None` é a clínica inteira, como sempre foi.
    """
    qs = visible_receivables(tenant).filter(
        competence_date__gte=start_date, competence_date__lte=end_date,
    )
    if unidade is not None:
        qs = qs.filter(unidade=unidade)
    return qs.select_related('patient', 'unidade').order_by('competence_date', 'created_at')


def cash_view(tenant, start_date, end_date, unidade=None):
    """Cash basis: payments recognized in the period the money actually
    arrived, regardless of which competence period the underlying charge
    belongs to. `unidade`: a da cobrança que o pagamento quitou.
    """
    qs = Payment.objects.filter(
        tenant=tenant,
        receivable__archived_at__isnull=True,
        receivable__doctor_share_paid_at__isnull=True,
        paid_at__date__gte=start_date,
        paid_at__date__lte=end_date,
    )
    if unidade is not None:
        qs = qs.filter(receivable__unidade=unidade)
    return qs.select_related('receivable__patient', 'receivable__unidade').order_by('paid_at', 'created_at')


def caixa(tenant, start_date, end_date, unidade=None):
    """O caixa do período: o que entrou e o que saiu, na ordem em que aconteceu.

    **Até a auditoria de 2026-11-11 só o que entrou.** O estorno é um
    `FinancialAdjustment`, e não um `Payment`, e o caixa lia só pagamentos:
    R$ 300,00 recebidos e devolvidos no mesmo dia apareciam como R$ 300,00
    em caixa, na tela e na planilha. Agora o estorno entra como saída, com
    valor negativo, no dia em que foi lançado — `created_at` é a única data
    que ele tem, e é quando o dinheiro voltou ao paciente.

    Devolve dicionários, e não objetos de dois modelos, para a tela e a
    exportação não precisarem saber qual é qual.
    """
    from django.utils import timezone

    from .payments import rotulo_do_metodo

    movimentos = []
    for p in cash_view(tenant, start_date, end_date, unidade):
        movimentos.append({
            'paciente': p.receivable.patient.full_name, 'quando': timezone.localtime(p.paid_at),
            'valor': p.amount, 'metodo': rotulo_do_metodo(p.method), 'estorno': False,
            'referencia': p.external_reference, 'nota': p.receivable.fiscal_document_number,
            'unidade': p.receivable.unidade.nome if p.receivable.unidade_id else '',
        })
    estornos = FinancialAdjustment.objects.filter(
        tenant=tenant, type=AdjustmentType.REFUND,
        receivable__archived_at__isnull=True,
        receivable__doctor_share_paid_at__isnull=True,
        created_at__date__gte=start_date, created_at__date__lte=end_date,
    ).select_related('receivable__patient', 'receivable__unidade')
    if unidade is not None:
        estornos = estornos.filter(receivable__unidade=unidade)
    for a in estornos:
        movimentos.append({
            'paciente': a.receivable.patient.full_name, 'quando': timezone.localtime(a.created_at),
            'valor': -a.amount, 'metodo': 'Estorno', 'estorno': True,
            'referencia': a.reason, 'nota': a.receivable.fiscal_document_number,
            'unidade': a.receivable.unidade.nome if a.receivable.unidade_id else '',
        })
    movimentos.sort(key=lambda m: m['quando'])
    return movimentos
