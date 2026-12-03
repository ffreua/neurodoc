import datetime
import uuid

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from tenancy.permissions import Capability, CapabilityRequiredView
from tenancy.selectors import scope_to_tenant

from .adjustments import apply_adjustment
from .exports import (
    CASH_COLUMNS,
    COLUNA_UNIDADE,
    COMPETENCE_COLUMNS,
    caixa_rows,
    competence_rows,
    render_excel_csv,
)
from .forms import AdjustmentForm, DeleteFinancialHistoryForm, FiscalDocumentForm, PaymentForm
from .lifecycle import (
    archive_all_financial_history,
    can_manage_financial_history,
    delete_all_financial_history,
    mark_doctor_share_paid,
    restore_all_financial_history,
    undo_doctor_share_paid,
    update_fiscal_document_number,
)
from .models import Receivable
from .payments import MAX_OUTRO, METODOS, PagamentoNaoExcluivel, balance, delete_payment, net_received, record_payment
from .selectors import caixa, competence_view


#: Quantas formas cabem num registro de pagamento: a de sempre e mais três.
PAGAMENTO_LINHAS = 4


class TenantScopedView(CapabilityRequiredView):
    """Financeiro: recebível, pagamento e ajuste.

    O PRD trata financeiro e CRM na mesma linha e a dá aos quatro papéis,
    com escopo próprio para o médico. Escopo por médico não está modelado
    aqui; o que a capacidade garante é que a tela exija vínculo com o papel,
    e não apenas sessão iniciada.
    """

    required_capability = Capability.FINANCE


def _parse_period(request):
    # `localdate()` e nao `date.today()`: o conteiner roda em UTC e o
    # produto em America/Sao_Paulo. Das 21h a meia-noite o UTC ja esta no
    # dia seguinte, e o periodo padrao desta tela abria em 'amanha' --
    # no ultimo dia do mes, ja no mes que vem, com tudo zerado.
    #
    # Data que não se lê volta ao período padrão, em vez de erro 500
    # (auditoria de 2026-11-11) -- como `tiss/views_lote.py::_data` já fazia.
    today = timezone.localdate()

    def _ler(valor, padrao):
        try:
            return datetime.date.fromisoformat(valor) if valor else padrao
        except ValueError:
            return padrao

    return _ler(request.GET.get('start'), today.replace(day=1)), _ler(request.GET.get('end'), today)


class FinanceOverviewView(TenantScopedView):
    """Competence and cash are two distinct, clearly labeled tables --
    never merged into one number. Only patient name, amounts, dates and
    status are shown here; no chief complaint, HPI, diagnosis or any other
    clinical text ever reaches this template (H-14).
    """

    def get(self, request):
        from tenancy import unidades

        start, end = _parse_period(request)
        tenant = _tenant(request.access_context.tenant_id)
        # A unidade é filtro da tela, e o padrão é a clínica inteira
        # (`docs/specs/2026-12-02-unidades.md`, E3-2): não muda a unidade em
        # que a pessoa está marcando, e não restringe quem vê (E3-3).
        unidade, opcoes = unidades.do_filtro(request)
        receivables = competence_view(tenant, start, end, unidade)
        movimentos = caixa(tenant, start, end, unidade)
        return render(request, 'finance/overview.html', {
            'start': start, 'end': end, 'receivables': receivables, 'movimentos': movimentos,
            'can_manage_history': can_manage_financial_history(request.access_context),
            'filtro_unidade': unidade, 'filtro_unidades': opcoes,
        })


def _tenant(tenant_id):
    from tenancy.models import Tenant

    return Tenant.objects.get(id=tenant_id)


class ReceivableDetailView(TenantScopedView):
    def get(self, request, receivable_id):
        receivable = get_object_or_404(
            scope_to_tenant(Receivable.objects.all(), request.access_context), id=receivable_id,
        )
        from tenancy import unidades

        varias = len(unidades.ordenadas(request.access_context.tenant_id, incluir_arquivadas=True)) > 1
        return render(request, 'finance/receivable_detail.html', {
            'receivable': receivable, 'balance': balance(receivable), 'net_received': net_received(receivable),
            'unidade_da_cobranca': receivable.unidade if varias and receivable.unidade_id else None,
            'can_manage_history': can_manage_financial_history(request.access_context),
            'nd_metodos': METODOS, 'nd_max_outro': MAX_OUTRO,
            'nd_pagamento_linhas': [''] + [f'p{i}' for i in range(1, PAGAMENTO_LINHAS)],
        })


def _membership(request):
    from tenancy.models import Membership

    return Membership.objects.get(
        id=request.access_context.membership_id,
        tenant_id=request.access_context.tenant_id,
    )


class FinancialHistoryManagerView(TenantScopedView):
    """Ações de fechamento ficam fora da operação da secretaria/médico."""

    def dispatch(self, request, *args, **kwargs):
        if not can_manage_financial_history(request.access_context):
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class FiscalDocumentUpdateView(TenantScopedView):
    def post(self, request, receivable_id):
        receivable = get_object_or_404(
            scope_to_tenant(Receivable.objects.all(), request.access_context), id=receivable_id,
        )
        form = FiscalDocumentForm(request.POST)
        if not form.is_valid():
            messages.error(request, next(iter(form.errors.values()))[0])
            return redirect('finance:receivable-detail', receivable_id=receivable.id)
        update_fiscal_document_number(
            receivable, form.cleaned_data['fiscal_document_number'], request.user.id,
        )
        messages.success(request, 'Número do documento fiscal salvo.')
        return redirect('finance:receivable-detail', receivable_id=receivable.id)


class _CSVExportView(TenantScopedView):
    filename_prefix = None
    columns = None

    def rows(self, tenant, start, end, unidade=None):
        raise NotImplementedError

    def get(self, request):
        from tenancy import unidades

        start, end = _parse_period(request)
        tenant = _tenant(request.access_context.tenant_id)
        unidade, opcoes = unidades.do_filtro(request)
        colunas = tuple(self.columns) + ((COLUNA_UNIDADE,) if opcoes else ())
        response = HttpResponse(
            render_excel_csv(self.rows(tenant, start, end, unidade), colunas),
            content_type='text/csv; charset=utf-8',
        )
        filename = f'{self.filename_prefix}-{start.isoformat()}-a-{end.isoformat()}.csv'
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response


class CompetenceExportView(_CSVExportView):
    filename_prefix = 'competencia'
    columns = COMPETENCE_COLUMNS

    def rows(self, tenant, start, end, unidade=None):
        return competence_rows(competence_view(tenant, start, end, unidade))


class CashExportView(_CSVExportView):
    filename_prefix = 'caixa'
    columns = CASH_COLUMNS

    def rows(self, tenant, start, end, unidade=None):
        return caixa_rows(caixa(tenant, start, end, unidade))


class MarkDoctorSharePaidView(FinancialHistoryManagerView):
    def post(self, request, receivable_id):
        receivable = get_object_or_404(
            scope_to_tenant(Receivable.objects.all(), request.access_context), id=receivable_id,
        )
        try:
            mark_doctor_share_paid(receivable, _membership(request))
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect('finance:receivable-detail', receivable_id=receivable.id)
        messages.success(request, 'Repasse marcado como realizado.')
        return redirect('finance:overview')


class UndoDoctorSharePaidView(FinancialHistoryManagerView):
    def post(self, request, receivable_id):
        receivable = get_object_or_404(
            scope_to_tenant(Receivable.objects.all(), request.access_context), id=receivable_id,
        )
        undo_doctor_share_paid(receivable, _membership(request))
        messages.success(request, 'Repasse reaberto e devolvido ao financeiro.')
        return redirect('finance:history')


def _history_context(request, *, delete_form=None, archive_error=''):
    tenant = _tenant(request.access_context.tenant_id)
    withdrawn = (
        Receivable.objects.filter(tenant=tenant)
        .filter(Q(archived_at__isnull=False) | Q(doctor_share_paid_at__isnull=False))
        .select_related('patient', 'archived_by__user', 'doctor_share_paid_by__user')
        .order_by('-archived_at', '-doctor_share_paid_at', '-updated_at')[:200]
    )
    return {
        'withdrawn_receivables': withdrawn,
        'archived_count': Receivable.objects.filter(
            tenant=tenant, archived_at__isnull=False,
        ).count(),
        'active_count': Receivable.objects.filter(
            tenant=tenant, archived_at__isnull=True,
        ).count(),
        'delete_form': delete_form or DeleteFinancialHistoryForm(),
        'archive_error': archive_error,
    }


class FinancialHistoryView(FinancialHistoryManagerView):
    def get(self, request):
        return render(request, 'finance/history.html', _history_context(request))


class ArchiveFinancialHistoryView(FinancialHistoryManagerView):
    def post(self, request):
        if (request.POST.get('confirmation') or '').strip() != 'ARQUIVAR':
            return render(
                request, 'finance/history.html',
                _history_context(request, archive_error='Digite ARQUIVAR exatamente como mostrado.'),
                status=400,
            )
        count = archive_all_financial_history(
            _tenant(request.access_context.tenant_id), _membership(request),
        )
        messages.success(request, f'{count} cobrança(s) arquivada(s).')
        return redirect('finance:history')


class RestoreFinancialHistoryView(FinancialHistoryManagerView):
    def post(self, request):
        count = restore_all_financial_history(
            _tenant(request.access_context.tenant_id), _membership(request),
        )
        messages.success(request, f'{count} cobrança(s) restaurada(s).')
        return redirect('finance:history')


class DeleteFinancialHistoryView(FinancialHistoryManagerView):
    def post(self, request):
        form = DeleteFinancialHistoryForm(request.POST)
        if not form.is_valid():
            return render(
                request, 'finance/history.html',
                _history_context(request, delete_form=form),
                status=400,
            )
        counts = delete_all_financial_history(
            _tenant(request.access_context.tenant_id), _membership(request),
        )
        messages.success(
            request,
            f'Histórico apagado: {counts["receivables"]} cobrança(s), '
            f'{counts["payments"]} pagamento(s) e {counts["adjustments"]} ajuste(s).',
        )
        if counts['mantidas_tiss']:
            messages.warning(
                request,
                f'{counts["mantidas_tiss"]} cobrança(s) foram mantidas, com seus pagamentos e ajustes, '
                'porque estão em guias TISS: a guia é o registro do que foi faturado ao convênio.',
            )
        return redirect('finance:overview')


class RecordPaymentView(TenantScopedView):
    def post(self, request, receivable_id):
        receivable = get_object_or_404(
            scope_to_tenant(Receivable.objects.all(), request.access_context), id=receivable_id,
        )
        if receivable.archived_at or receivable.doctor_share_paid_at:
            return HttpResponseForbidden('Cobrança retirada do financeiro não aceita novos pagamentos.')
        # O formulario existe porque `except ValueError` nao cobria o caso
        # real: `Decimal('150,00')` levanta `InvalidOperation`, que herda de
        # `ArithmeticError`. A view devolvia 500 para quem digitasse o valor
        # do jeito brasileiro. Ver `finance/forms.py`.
        #
        # **Mais de uma forma no mesmo registro** (2026-11-05): parte no
        # crédito, parte no débito. A primeira linha vem sem prefixo (é o
        # formulário de sempre); as seguintes, `p1-`, `p2-`, `p3-`, e linha
        # sem valor nem forma é linha não usada. Cada linha vira um
        # `Payment` -- o caixa já sabe somar vários --, e é **tudo ou nada**:
        # uma linha recusada não deixa as outras gravadas pela metade.
        linhas = [PaymentForm(request.POST)]
        for indice in range(1, PAGAMENTO_LINHAS):
            prefixo = f'p{indice}'
            if not (request.POST.get(f'{prefixo}-amount') or '').strip():
                continue
            linhas.append(PaymentForm(request.POST, prefix=prefixo))
        for form in linhas:
            if not form.is_valid():
                messages.error(request, next(iter(form.errors.values()))[0])
                return redirect('finance:receivable-detail', receivable_id=receivable.id)
        try:
            with transaction.atomic():
                for form in linhas:
                    record_payment(
                        receivable, form.cleaned_data['amount'], form.cleaned_data['method'],
                        request.user.id,
                        external_reference=form.cleaned_data['external_reference'],
                    )
        except ValueError as exc:
            # Na tela da cobrança, e não numa página 403 crua: a recusa é
            # para quem lançou (cobrança cancelada, por exemplo).
            messages.error(request, str(exc))
            return redirect('finance:receivable-detail', receivable_id=receivable.id)
        if len(linhas) > 1:
            messages.success(request, f'{len(linhas)} pagamentos registrados.')
        return redirect('finance:receivable-detail', receivable_id=receivable.id)


class DeletePaymentView(TenantScopedView):
    """Apaga o pagamento lançado errado. Ver `payments.delete_payment`."""

    def post(self, request, receivable_id, payment_id):
        receivable = get_object_or_404(
            scope_to_tenant(Receivable.objects.all(), request.access_context), id=receivable_id,
        )
        # Buscado dentro da cobrança: id de outra cobrança, ou de outra
        # clínica, não casa e dá 404.
        payment = get_object_or_404(receivable.payments.all(), id=payment_id)
        try:
            delete_payment(payment, request.user.id)
        except PagamentoNaoExcluivel as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'Pagamento apagado.')
        return redirect('finance:receivable-detail', receivable_id=receivable.id)


class ApplyAdjustmentView(TenantScopedView):
    def post(self, request, receivable_id):
        from tenancy.models import Membership

        receivable = get_object_or_404(
            scope_to_tenant(Receivable.objects.all(), request.access_context), id=receivable_id,
        )
        if receivable.archived_at or receivable.doctor_share_paid_at:
            return HttpResponseForbidden('Cobrança retirada do financeiro não aceita novos ajustes.')
        approved_by = Membership.objects.filter(id=request.access_context.membership_id).first()
        form = AdjustmentForm(request.POST)
        if not form.is_valid():
            messages.error(request, next(iter(form.errors.values()))[0])
            return redirect('finance:receivable-detail', receivable_id=receivable.id)
        payment = None
        payment_id = (request.POST.get('payment_id') or '').strip()
        if payment_id:
            # O pagamento e buscado DENTRO do recebivel: um id de outro
            # recebivel (ou de outra clinica) simplesmente nao casa. E
            # nao casar e recusa, e nao "sem pagamento": o estorno era
            # gravado solto, sem aviso, e o id que nao era UUID dava 500.
            try:
                payment = receivable.payments.filter(id=uuid.UUID(payment_id)).first()
            except ValueError:
                payment = None
            if payment is None:
                messages.error(request, 'O pagamento indicado não é desta cobrança.')
                return redirect('finance:receivable-detail', receivable_id=receivable.id)
        try:
            apply_adjustment(
                receivable, form.cleaned_data['type'], form.cleaned_data['amount'],
                form.cleaned_data['reason'], approved_by, payment=payment,
            )
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect('finance:receivable-detail', receivable_id=receivable.id)
        return redirect('finance:receivable-detail', receivable_id=receivable.id)
