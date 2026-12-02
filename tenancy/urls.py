from django.urls import path

from . import admin_views, unidades_views, views

app_name = 'tenancy'

urlpatterns = [
    # Equipe e concessão de papel.
    path('app/org/equipe/', admin_views.TeamView.as_view(), name='team'),
    path('app/org/equipe/degustacao/', admin_views.DegustacaoMedicoView.as_view(), name='team-degustacao'),
    path(
        'app/org/equipe/<uuid:membership_id>/papeis/',
        admin_views.MembershipRolesView.as_view(), name='membership-roles',
    ),
    path(
        'app/org/equipe/<uuid:membership_id>/registro-profissional/',
        admin_views.PhysicianProfileView.as_view(), name='physician-profile',
    ),
    path(
        'app/org/equipe/<uuid:membership_id>/registro-profissional/<str:decision>/',
        admin_views.PhysicianVerificationView.as_view(), name='physician-verification',
    ),
    path(
        'app/org/equipe/<uuid:membership_id>/redefinir-senha/',
        admin_views.MembershipPasswordResetView.as_view(), name='membership-password-reset',
    ),
    path(
        'app/org/equipe/dispositivo-confiavel/',
        admin_views.ClinicaDispositivoConfiavelView.as_view(), name='dispositivo-confiavel',
    ),
    path(
        'app/org/equipe/<uuid:membership_id>/resetar-mfa/',
        admin_views.MembershipMFAResetView.as_view(), name='membership-mfa-reset',
    ),
    path(
        'app/org/equipe/<uuid:membership_id>/unidades/',
        unidades_views.AtuacaoView.as_view(), name='atuacao',
    ),
    # Genérica por último, de propósito: `<str:action>` casa com qualquer
    # segmento, inclusive `papeis` e `registro-profissional`. Declarada
    # antes delas, engoliria as duas e devolveria 404 por ação inválida.
    path(
        'app/org/equipe/<uuid:membership_id>/<str:action>/',
        admin_views.MembershipStatusView.as_view(), name='membership-status',
    ),
    path(
        'app/org/convites/<uuid:invitation_id>/cancelar/',
        admin_views.InvitationRevokeView.as_view(), name='revoke-invitation',
    ),

    # Identidade da clínica.
    # Fale com a NeuroDoc / Envie sugestões. Fora de `org/` porque não é
    # administração da clínica: qualquer vínculo ativo escreve, inclusive
    # quem não administra nada.
    path(
        'app/mensagem/<str:kind>/',
        admin_views.ClinicMessageView.as_view(), name='clinic-message',
    ),
    path('app/org/clinica/', admin_views.ClinicProfileView.as_view(), name='clinic'),
    # Unidades (`docs/specs/2026-12-02-unidades.md`). A ação genérica vem
    # depois da edição, pelo mesmo motivo da equipe.
    path('app/org/unidades/', unidades_views.UnidadesView.as_view(), name='unidades'),
    path(
        'app/org/unidades/<uuid:unidade_id>/',
        unidades_views.UnidadeEditarView.as_view(), name='unidade-editar',
    ),
    path(
        'app/org/unidades/<uuid:unidade_id>/<str:acao>/',
        unidades_views.UnidadeAcaoView.as_view(), name='unidade-acao',
    ),
    # A unidade atual: fora de `org/` porque qualquer vínculo a troca.
    path('app/unidade/trocar/', unidades_views.TrocarUnidadeView.as_view(), name='trocar-unidade'),
    # Plano e renovação (1.47): o período pago e o botão Renovar.
    path('app/org/plano/', admin_views.PlanoView.as_view(), name='plano'),
    path('app/org/clinica/portal/', admin_views.ClinicPortalView.as_view(), name='clinic-portal'),
    path('app/org/clinica/logotipo/', admin_views.ClinicLogoView.as_view(), name='clinic-logo'),
    path(
        'app/org/clinica/logotipo.img',
        admin_views.ClinicLogoFileView.as_view(), name='clinic-logo-file',
    ),

    # Rotas antigas. `collaborators` continua respondendo porque estava no
    # menu, em breadcrumb e possivelmente em link salvo por quem usa; a
    # tela virou "equipe" e um 404 aqui seria a primeira coisa que quem
    # administra encontraria depois da atualização.
    path('app/org/collaborators/', admin_views.TeamView.as_view(), name='collaborators'),
    path(
        'app/org/collaborators/<uuid:membership_id>/revoke/',
        admin_views.MembershipStatusView.as_view(), {'action': 'revoke'},
        name='revoke-collaborator',
    ),

    path('invite/<str:token>/', views.AcceptCollaboratorInvitationView.as_view(), name='accept-invite'),
]
