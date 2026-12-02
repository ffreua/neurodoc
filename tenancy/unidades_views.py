"""Telas das unidades da clínica (Entrega 2 de `docs/specs/2026-12-02-unidades.md`).

O cadastro é do responsável (`MANAGE_ORGANIZATION`), como a identidade da
clínica de que ele saiu. A troca da **unidade atual** é de qualquer vínculo:
não abre nada que a pessoa já não abrisse (decisão D2 — a unidade não é
fronteira de acesso), só muda o lugar que ela vê primeiro.
"""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View

from . import unidades
from .admin_views import OrgAdminView
from .forms import UnidadeForm
from .limits import PlanLimitReached, unidade_status
from .models import Membership
from .permissions import CapabilityRequiredView


def _erros_de_validacao(form, exc):
    """Leva a recusa do modelo para o campo certo do formulário."""
    if hasattr(exc, 'error_dict'):
        for campo, erros in exc.error_dict.items():
            alvo = campo if campo in form.fields else None
            for erro in erros:
                form.add_error(alvo, erro)
    else:
        for erro in exc.messages:
            form.add_error(None, erro)


class UnidadesView(OrgAdminView):
    """A lista das unidades, e o cadastro de uma nova."""

    def _contexto(self, request, form=None):
        todas = unidades.ordenadas(self.tenant_id, incluir_arquivadas=True)
        limite = unidade_status(self.tenant_id)
        return {
            'tenant': self.membership.tenant,
            'ativas': [u for u in todas if u.ativa],
            'arquivadas': [u for u in todas if not u.ativa],
            'limite': limite,
            'form': form or UnidadeForm(),
        }

    def get(self, request):
        return render(request, 'tenancy/unidades.html', self._contexto(request))

    def post(self, request):
        form = UnidadeForm(request.POST, tenant_id=self.tenant_id)
        if form.is_valid():
            try:
                unidade = unidades.criar(request.access_context, form.dados())
            except PlanLimitReached as exc:
                form.add_error(None, str(exc))
            except ValidationError as exc:
                _erros_de_validacao(form, exc)
            else:
                messages.success(
                    request,
                    f'Unidade "{unidade.nome}" criada. Para atender nela, publique os horários '
                    'dos médicos em Configurar horários, escolhendo esta unidade.',
                )
                return redirect('tenancy:unidades')
        return render(request, 'tenancy/unidades.html', self._contexto(request, form=form), status=200)


class UnidadeEditarView(OrgAdminView):
    def _unidade(self, unidade_id):
        unidade = unidades.da_clinica(self.tenant_id, unidade_id, incluir_arquivadas=True)
        if unidade is None:
            raise Http404
        return unidade

    def get(self, request, unidade_id):
        unidade = self._unidade(unidade_id)
        return render(request, 'tenancy/unidade_form.html', {
            'unidade': unidade, 'form': UnidadeForm(instance=unidade),
        })

    def post(self, request, unidade_id):
        unidade = self._unidade(unidade_id)
        # A instância do formulário é uma cópia: o `ModelForm` escreve nela ao
        # validar, e o serviço precisa comparar com o que está no banco.
        form = UnidadeForm(request.POST, instance=self._unidade(unidade_id))
        if form.is_valid():
            try:
                unidades.editar(request.access_context, unidade, form.dados())
            except ValidationError as exc:
                _erros_de_validacao(form, exc)
            else:
                messages.success(request, f'Unidade "{unidade.nome}" salva.')
                return redirect('tenancy:unidades')
        return render(request, 'tenancy/unidade_form.html', {'unidade': unidade, 'form': form})


class UnidadeAcaoView(OrgAdminView):
    """Tornar principal, arquivar e reativar — só por POST."""

    ACOES = {
        'principal': (unidades.tornar_principal, 'agora é a unidade principal.'),
        'arquivar': (unidades.arquivar, 'foi arquivada. Nada do que aconteceu nela foi apagado.'),
        'reativar': (unidades.reativar, 'foi reativada.'),
    }

    def post(self, request, unidade_id, acao):
        if acao not in self.ACOES:
            raise Http404
        unidade = unidades.da_clinica(self.tenant_id, unidade_id, incluir_arquivadas=True)
        if unidade is None:
            raise Http404
        servico, frase = self.ACOES[acao]
        try:
            servico(request.access_context, unidade)
        except (unidades.UnidadeRecusada, PlanLimitReached) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f'A unidade "{unidade.nome}" {frase}')
        return redirect('tenancy:unidades')


class AtuacaoView(OrgAdminView):
    """Em quais unidades uma pessoa da equipe atua (Equipe → Acesso de…)."""

    def post(self, request, membership_id):
        membership = Membership.objects.filter(id=membership_id, tenant_id=self.tenant_id).first()
        if membership is None:
            raise Http404
        try:
            unidades.definir_atuacao(request.access_context, membership, request.POST.getlist('unidades'))
        except unidades.UnidadeRecusada as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, 'Unidades de atuação salvas.')
        return redirect('tenancy:team')


class TrocarUnidadeView(CapabilityRequiredView):
    """A unidade atual, escolhida no cabeçalho. Qualquer vínculo; só POST."""

    required_capability = None

    def post(self, request):
        if request.access_context is None:
            raise Http404
        unidade = unidades.definir_atual(request, request.POST.get('unidade_id'))
        if unidade is None:
            messages.error(request, 'Unidade desconhecida nesta clínica.')
        destino = request.POST.get('next') or ''
        if not url_has_allowed_host_and_scheme(destino, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
            destino = ''
        return redirect(destino or 'reporting:dashboard')

    def get(self, request):
        raise Http404
