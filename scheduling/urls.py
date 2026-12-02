from django.urls import path

from . import views

app_name = 'scheduling'

urlpatterns = [
    # A semana é a tela principal: é nela que se vê o que está livre.
    path('', views.AgendaWeekView.as_view(), name='week'),
    path('dia/', views.AgendaDayView.as_view(), name='day'),
    # A agenda de amanhã por e-mail (1.36): o vínculo na rota, ver a view.
    path('agenda-por-email/<uuid:membership_id>/', views.AgendaPorEmailView.as_view(), name='agenda-por-email'),
    path('mes/', views.AgendaMonthView.as_view(), name='month'),
    path('balcao/', views.SecretaryDeskView.as_view(), name='desk'),
    # A fila de retornos fica ao lado do balcão, e não dentro do prontuário:
    # quem a trabalha é a recepção.
    path('retornos/', views.ReturnQueueView.as_view(), name='returns'),
    # Estatísticas do mês. Sob a agenda, e com a capacidade dela: são
    # contagens de operação do consultório, não indicadores de gestão.
    path('estatisticas/', views.MonthStatisticsView.as_view(), name='estatisticas'),
    # Lista de espera (1.31): montada e ordenada pela recepção e pelo médico,
    # puxada no modal de marcar.
    path('espera/', views.EsperaListView.as_view(), name='espera'),
    path('espera/incluir/', views.EsperaIncluirView.as_view(), name='espera-incluir'),
    path('espera/opcoes/', views.EsperaOpcoesView.as_view(), name='espera-opcoes'),
    path('espera/<uuid:espera_id>/mover/', views.EsperaMoverView.as_view(), name='espera-mover'),
    path('espera/<uuid:espera_id>/editar/', views.EsperaEditarView.as_view(), name='espera-editar'),
    path('espera/<uuid:espera_id>/retirar/', views.EsperaRetirarView.as_view(), name='espera-retirar'),
    path(
        'retornos/<uuid:return_id>/baixa/',
        views.ReturnResolveView.as_view(), name='resolve-return',
    ),

    # Configuração da grade pelo médico.
    path('configurar/', views.ScheduleSettingsView.as_view(), name='settings'),
    path(
        'configurar/<uuid:membership_id>/grade/',
        views.ScheduleSettingsSaveView.as_view(), name='publish-schedule',
    ),
    path(
        'configurar/<uuid:membership_id>/duracoes/',
        views.TypeDurationSaveView.as_view(), name='save-durations',
    ),
    path(
        'configurar/<uuid:membership_id>/grade/<uuid:rule_id>/remover/',
        views.RuleDeleteView.as_view(), name='delete-rule',
    ),
    path(
        'configurar/<uuid:membership_id>/bloqueios/',
        views.BlockCreateView.as_view(), name='add-block',
    ),
    path(
        'configurar/<uuid:membership_id>/bloqueios/<uuid:block_id>/remover/',
        views.BlockDeleteView.as_view(), name='delete-block',
    ),
    path(
        'configurar/<uuid:membership_id>/feriados/',
        views.HolidayReviewView.as_view(), name='review-holidays',
    ),
    path(
        'configurar/<uuid:membership_id>/feriados/locais/',
        views.LocalHolidayCreateView.as_view(), name='add-local-holiday',
    ),
    path(
        'configurar/<uuid:membership_id>/feriados/locais/<uuid:holiday_id>/remover/',
        views.LocalHolidayDeleteView.as_view(), name='delete-local-holiday',
    ),

    # O botão "Incluir horário" ao lado do dia, nas três visões.
    path(
        '<uuid:membership_id>/incluir-horario/',
        views.ExtraHoursCreateView.as_view(), name='add-extra-hours',
    ),
    # E o avesso: excluir o horário livre, do modal de marcar.
    path(
        '<uuid:membership_id>/excluir-horario/',
        views.FreeSlotRemoveView.as_view(), name='remove-free-slot',
    ),
    # Bloquear (conta na estatística, ao contrário de excluir) e desfazer.
    path(
        '<uuid:membership_id>/bloquear-horario/',
        views.FreeSlotBlockView.as_view(), name='block-free-slot',
    ),
    path(
        '<uuid:membership_id>/desbloquear-horario/',
        views.SlotUnblockView.as_view(), name='unblock-slot',
    ),

    # Reservas.
    path('<uuid:membership_id>/marcar/', views.QuickBookingView.as_view(), name='quick-book'),
    path('reservar/', views.ReserveAppointmentView.as_view(), name='reserve'),
    # Declaração de comparecimento: sai do menu do horário, na agenda, e
    # imprime direto. Não gera arquivo guardado — só o registro do ato.
    path(
        '<uuid:appointment_id>/declaracao/',
        views.AttendanceStatementView.as_view(), name='declaracao',
    ),
    path('horarios/', views.AvailabilitySlotsView.as_view(), name='availability'),
    path(
        '<uuid:appointment_id>/remarcar/',
        views.RescheduleAppointmentView.as_view(), name='reschedule',
    ),
    path(
        '<uuid:appointment_id>/trocar-paciente/',
        views.ChangePatientView.as_view(), name='change-patient',
    ),
    # Antes da rota genérica `<action>` logo abaixo: depois dela, "tipo"
    # seria lido como uma ação desconhecida e daria 404.
    path(
        '<uuid:appointment_id>/tipo/',
        views.ChangeAppointmentTypeView.as_view(), name='change-type',
    ),
    path(
        '<uuid:appointment_id>/cobranca/',
        views.AppointmentBillingView.as_view(), name='billing',
    ),
    path(
        '<uuid:appointment_id>/confirmar-por/<str:channel>/',
        views.SendConfirmationView.as_view(), name='send-confirmation',
    ),
    # Pôr e tirar da lista de espera pela agenda (2026-11-12), antes da rota
    # genérica pelo mesmo motivo.
    path(
        '<uuid:appointment_id>/lista-de-espera/',
        views.AppointmentEsperaView.as_view(), name='appointment-espera',
    ),
    # O WhatsApp da recepção (1.39), antes da rota genérica pelo mesmo motivo.
    path(
        '<uuid:appointment_id>/whatsapp/',
        views.WhatsAppReminderView.as_view(), name='whatsapp',
    ),
    # Link do vídeo do teleatendimento: guardar e enviar ao paciente. Antes
    # da rota genérica pelo mesmo motivo (recebe o link no corpo).
    path(
        '<uuid:appointment_id>/teleatendimento/link/',
        views.TeleatendimentoLinkView.as_view(), name='teleatendimento-link',
    ),
    # O estado das caixas de autorização do paciente escolhido no modal de
    # marcar (2026-12-01).
    path(
        'paciente/<uuid:patient_id>/autorizacoes/',
        views.PacienteAutorizacoesView.as_view(), name='paciente-autorizacoes',
    ),
    path('<uuid:appointment_id>/<str:action>/', views.AppointmentActionView.as_view(), name='action'),
]
