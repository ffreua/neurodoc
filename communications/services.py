import contextvars
import hashlib
import logging
import secrets
from contextlib import contextmanager
from urllib.parse import quote_plus, urlparse

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from patients.contacts import SELF_RELATIONSHIP, authorized_document_contacts
from tenancy.unidades import do_documento, do_horario, nome_para_paciente

from . import access
from .email import EmailSendFailed, send_email
from .models import Delivery, DeliveryAttempt, DeliveryAttemptOutcome, DeliveryChannel, DeliveryStatus
from .reconciliation import POLL_OFFSETS_MINUTES
from .smsdev import SmsChannelDisabled, SmsSendFailed, send_sms
from .whatsapp_twilio import (
    CredencialRecusada, FalhaDeTransporte, WhatsAppIndisponivel, WhatsAppRecusado,
)

logger = logging.getLogger(__name__)

DOCUMENT_MESSAGE = 'Seu documento está disponível no NeuroDoc. Acesse o link para visualizá-lo com segurança.'

#: O SMS tem outro texto, e **sem acento**. Não é desleixo: é o que faz a
#: mensagem existir.
#:
#: Um SMS só cabe em 160 caracteres enquanto estiver em GSM-7. Basta um
#: acento para a operadora passar a mensagem inteira para UCS-2, e aí o
#: segmento cai para **70**. Com um link de 70 caracteres no corpo, a
#: versão acentuada não cabe em segmento nenhum — e cada segmento extra é
#: uma mensagem a mais cobrada da clínica.
#:
#: O texto de e-mail continua acentuado e completo: lá não há limite, e
#: ler "voce recebera" num e-mail é o desleixo que o SMS não pode evitar.
SMS_DOCUMENT_TEMPLATE = (
    'Seu documento do NeuroDoc: {link} '
    'Informe os 4 ultimos digitos do CPF do paciente para abrir.'
)

#: A versão mínima, para quando a instalação tem um domínio longo.
#: Perder a explicação do CPF é ruim; mandar duas mensagens cobradas, ou
#: não mandar nenhuma, é pior.
SMS_DOCUMENT_TEMPLATE_CURTO = 'Documento NeuroDoc: {link} Use os 4 ultimos digitos do CPF.'

#: O teto de um segmento. Mora aqui, e não só em `smsdev`, porque é aqui
#: que a mensagem é montada — e foi a montagem que estourou: a mensagem de
#: documento tinha **221 caracteres**, 61 acima do limite, e derrubava a
#: entrega inteira com um `ValueError` que ninguém tratava.
SMS_SEGMENTO = 160
#: O lembrete se apresenta pela **clinica**, e nao pelo NeuroDoc.
#:
#: O paciente nao sabe o que e NeuroDoc -- ele conhece o consultorio onde
#: marcou. "Lembrete NeuroDoc" chega como mensagem de remetente
#: desconhecido, que e o que se apaga sem ler, e ainda expoe o nome do
#: fornecedor onde deveria estar o de quem atende.
#:
#: Tambem nao pede resposta, pela mesma razao do template de confirmacao:
#: ninguem le resposta de SMS.
REMINDER_MESSAGE_TEMPLATE = (
    '{clinic}: lembrete de consulta em {when}. Nao responda; '
    'duvidas, ligue para a clinica.'
)


def _still_valid(contact):
    return contact.valid_until is None or contact.valid_until > timezone.now()


def _eligible_document_contacts(patient, whatsapp=False):
    return [
        c for c in authorized_document_contacts(patient).all()
        if _still_valid(c) and (
            (c.email_enabled and c.verified_email_at and c.email)
            or (c.sms_enabled and c.verified_phone_at and c.phone)
            or (whatsapp and c.aceita_whatsapp)
        )
    ]


def _eligible_reminder_contacts(patient, whatsapp=False):
    return [
        c for c in patient.contacts.all()
        if _still_valid(c) and (
            (c.email_enabled and c.verified_email_at and c.email)
            or (c.sms_enabled and c.verified_phone_at and c.phone)
            or (whatsapp and c.aceita_whatsapp)
        )
    ]


def _whatsapp_da_ocasiao(tenant_id, evento):
    """Esta ocasião sai por WhatsApp nesta clínica agora?

    Perguntado uma vez por envio, e não por contato: a resposta é da clínica
    (credenciais verificadas, canal ativo, liberado na instalação, modelo
    aprovado e ligado para a ocasião), não do paciente. `_send` pergunta de
    novo na hora de enviar.
    """
    from .whatsapp_twilio import para_enviar

    return para_enviar(tenant_id, evento) is not None


def _nome_da_clinica(tenant, unidade=None):
    """O `{{1}}` do WhatsApp: "Clínica — Unidade" com duas ou mais (decisão D6
    de `docs/specs/2026-12-02-unidades.md`); com uma, o nome de sempre."""
    from tenancy.unidades import nome_para_paciente

    return nome_para_paciente(tenant, unidade, 60)


def _data_e_hora(momento):
    local = timezone.localtime(momento)
    return local.strftime('%d/%m/%Y'), local.strftime('%H:%M')


def _proprio_primeiro(contacts):
    """Os contatos com o do próprio paciente na frente.

    É a ordem que decide quem fica quando dois contatos têm o mesmo
    endereço (`_repetido`): a entrega fica registrada no contato do
    paciente, e não no do parente que por acaso deu o mesmo e-mail.
    """
    return sorted(contacts, key=lambda c: c.relationship != SELF_RELATIONSHIP)


def _repetido(vistos, contact, channel):
    """Este endereço já recebeu esta mensagem neste envio?

    **Um envio por endereço, e não por contato.** A entrega percorre os
    contatos do paciente, e nada impede dois deles com o mesmo e-mail -- o
    paciente e a mãe que usa a caixa dele, ou o contato digitado de novo.
    Cada um tem a sua `Delivery`, com chave própria, e por isso a
    idempotência não pegava: o mesmo cancelamento chegava duas vezes à
    mesma caixa (relatado em 2026-10-15, testando o servidor SMTP da
    clínica). Telefone compara pelos dígitos, e-mail sem caixa nem espaço.
    """
    if channel == DeliveryChannel.EMAIL:
        endereco = (contact.email or '').strip().lower()
    else:
        endereco = ''.join(ch for ch in (contact.phone or '') if ch.isdigit())
    chave = (channel, endereco)
    if chave in vistos:
        return True
    vistos.add(chave)
    return False


def _reserva_sms(contact, delivery):
    """O WhatsApp não saiu agora: este contato recebe o SMS no lugar?

    No contato com aceite, o WhatsApp **substitui** o SMS (`_channels_for`).
    Sem a reserva, uma recusa na hora do envio — modelo reprovado, número
    inválido, credencial trocada na Twilio, canal suspenso no meio — deixaria
    o paciente sem aviso nenhum, quando antes do WhatsApp ele receberia o SMS.
    Só a falha **imediata** tem reserva: a que chega depois, pelo aviso de
    status, já é de uma mensagem que saiu, e reenviar por outro canal sem
    saber se ela foi lida mandaria o mesmo aviso duas vezes.
    """
    return bool(
        delivery.channel == DeliveryChannel.WHATSAPP
        and delivery.status in (DeliveryStatus.FAILED, DeliveryStatus.CHANNEL_UNAVAILABLE)
        and contact.sms_enabled and contact.verified_phone_at and contact.phone
    )


def _channels_for(contact, whatsapp=False):
    """Os canais deste contato nesta ocasião.

    **O WhatsApp substitui o SMS, não se soma a ele**: os dois chegam ao
    mesmo celular, e a pessoa seria avisada duas vezes da mesma coisa (com a
    clínica pagando duas). O e-mail continua. `whatsapp=True` só quando a
    ocasião está operacional na clínica (`_whatsapp_da_ocasiao`); o contato
    ainda precisa do aceite próprio de WhatsApp.
    """
    channels = []
    if contact.email_enabled and contact.verified_email_at and contact.email:
        channels.append(DeliveryChannel.EMAIL)
    if whatsapp and contact.aceita_whatsapp:
        channels.append(DeliveryChannel.WHATSAPP)
    elif contact.sms_enabled and contact.verified_phone_at and contact.phone:
        channels.append(DeliveryChannel.SMS)
    return channels


def _notify_no_contact(patient, o_que):
    """Ninguém neste paciente pode receber a mensagem.

    O aviso dizia "Entrega pendente — verifique o cadastro de contato do
    paciente" e apontava para o horário ou o documento. Quem o recebia
    tinha de adivinhar qual paciente e ir procurá-lo na lista; e o destino,
    quando existisse, não era onde a correção acontece.

    Agora nomeia o paciente, diz o que ficou por entregar, e leva à ficha
    — que é onde se cadastra telefone e e-mail.

    Vai para quem administra o cadastro do paciente (`PATIENT_ADMIN`), que
    é quem pode de fato resolver: a secretária, o gestor, o dono. Por
    capacidade e não por papel, porque é a capacidade que decide se a ficha
    abre.
    """
    from notifications.services import notify_capability, patient_context
    from tenancy.permissions import Capability

    notify_capability(
        patient.tenant, Capability.PATIENT_ADMIN, kind='delivery_pending_contact',
        sanitized_title=f'Sem contato para entregar: {o_que}',
        target_type='patient', target_id=patient.id,
        context=patient_context(patient, pending=o_que),
    )


def _record_attempt(delivery, outcome, provider_code='', sanitized_error=''):
    attempt_number = delivery.attempts.count() + 1
    DeliveryAttempt.objects.create(
        tenant=delivery.tenant, delivery=delivery, attempt_number=attempt_number,
        started_at=timezone.now(), ended_at=timezone.now(), outcome=outcome,
        provider_code=provider_code, sanitized_error=sanitized_error[:255],
    )


#: As entregas que a rodada atual devolveu à fila por falha de transporte.
#: `None` fora de `tentar_de_novo_se_o_transporte_falhar`.
_ADIADAS = contextvars.ContextVar('communications_entregas_adiadas', default=None)


class EntregaAdiada(Exception):
    """O transporte falhou e a entrega voltou à fila: tente o consumidor de novo."""


@contextmanager
def tentar_de_novo_se_o_transporte_falhar(ultima_tentativa):
    """Faz a falha de transporte chegar a quem sabe tentar de novo.

    **Até a auditoria de 2026-11-11 ela não chegava.** O SMTP fora por um
    minuto, ou o SMSDEV respondendo 500, devolvia a entrega a "Na fila" e
    `_send` retornava em silêncio; o consumidor terminava sem erro, o
    despachante dava o evento por concluído, e nada voltava a olhar a
    entrega. O paciente ficava sem o lembrete ou sem o link, e a tela
    dizia "Na fila" — que promete um envio que nunca vinha.

    Em volta do consumidor, isto levanta `EntregaAdiada` quando alguma
    entrega desta rodada continua na fila: o despachante (ou o Celery, no
    reenvio pela tela) tenta de novo com espera crescente. Repetir é
    seguro porque todo caminho de envio reenvia só o que está na fila — a
    entrega aceita não sai duas vezes (a posse `PENDING→SENDING` e a chave
    de idempotência). Na **última** tentativa a entrega passa a "Falhou",
    e não "Na fila": é o estado que a tela mostra para alguém reenviar.

    Recusada: uma tarefa periódica que reenviasse as entregas na fila. Ela
    teria de remontar a mensagem de cada tipo de entrega fora do caminho
    que a escreve, e duas cópias do texto envelhecem separadas.
    """
    adiadas = []
    marca = _ADIADAS.set(adiadas)
    try:
        yield
    finally:
        _ADIADAS.reset(marca)
    if not adiadas:
        return
    na_fila = list(
        Delivery.objects.filter(id__in=adiadas, status=DeliveryStatus.PENDING)
        .values_list('id', flat=True)
    )
    if not na_fila:
        return
    if ultima_tentativa:
        Delivery.objects.filter(id__in=na_fila, status=DeliveryStatus.PENDING).update(
            status=DeliveryStatus.FAILED,
        )
        logger.error(
            'communications: %s entrega(s) falharam no transporte em todas as tentativas',
            len(na_fila),
        )
        return
    raise EntregaAdiada(f'{len(na_fila)} entrega(s) de volta à fila por falha de transporte')


def no_consumidor(event):
    """O bloco acima, para um consumidor do despachante de eventos."""
    from events.dispatcher import MAX_ATTEMPTS

    return tentar_de_novo_se_o_transporte_falhar(getattr(event, 'attempts', 0) >= MAX_ATTEMPTS)


def _enviar_whatsapp(delivery, whatsapp):
    """Envia a entrega de WhatsApp e devolve o SID da mensagem na Twilio.

    `whatsapp` é `(evento, variaveis)`: o modelo aprovado da ocasião e os
    valores dele. Sem isso não há envio — o canal nunca manda o texto livre
    de `message`, que fora da janela de 24 h a Meta recusa (63016) e que
    não passou por aprovação nenhuma.

    A pergunta "esta ocasião sai por WhatsApp?" é refeita aqui, e o aceite
    do contato também: entre a escolha do canal e o envio a instalação pode
    ter recolhido o canal, a clínica suspendido ou trocado a credencial, e o
    paciente revogado o aceite.
    """
    from .whatsapp_twilio import (
        WhatsAppIndisponivel, WhatsAppRecusado, enviar_modelo, numero_e164, para_enviar,
    )

    if not whatsapp:
        raise WhatsAppIndisponivel('entrega de WhatsApp sem ocasião definida')
    evento, variaveis = whatsapp
    achado = para_enviar(delivery.tenant_id, evento)
    if achado is None:
        raise WhatsAppIndisponivel(f'WhatsApp não operacional para "{evento}"')
    if not delivery.contact.aceita_whatsapp:
        raise WhatsAppIndisponivel('o contato não aceita mais WhatsApp')
    destino = numero_e164(delivery.contact.phone)
    if destino is None:
        raise WhatsAppRecusado(
            'telefone', 'O telefone do contato não forma um número válido (falta o DDD?).',
        )
    config, modelo = achado
    return enviar_modelo(config, modelo, destino, variaveis)


def _credencial_recusada(tenant_id, exc):
    """A Twilio recusou a credencial no envio: a configuração volta a inválida.

    Sem isto a tela continuaria dizendo "Operacional" enquanto toda entrega
    falha — e é o caso típico de quem trocou o Auth Token na Twilio e não
    aqui.
    """
    from .models import WhatsAppTwilio

    WhatsAppTwilio.objects.filter(tenant_id=tenant_id).update(
        verificado_em=None, erro_codigo=str(exc.codigo)[:20], erro_texto=exc.texto[:300],
        updated_at=timezone.now(),
    )


def _send(delivery, message, subject='Notificação NeuroDoc', physician_membership=None, whatsapp=None):
    # Clínica desligada não fala com paciente em nome dela.
    #
    # Quase tudo que envia nasce de um POST, e o middleware já recusa POST
    # numa organização suspensa. O que escapa é o que foi enfileirado
    # **antes** do desligamento — uma campanha em lotes, um lembrete
    # agendado — e continuaria saindo por dias, assinado por uma clínica
    # que já não tem acesso ao próprio sistema.
    #
    # Os dois canais passam por aqui, então a verificação é uma só.
    from tenancy.models import Tenant, TenantStatus

    # A posse do envio vem antes de tudo. Ver `DeliveryStatus.SENDING`:
    # quem não conseguir passar a entrega de "na fila" a "enviando" não
    # envia -- outro processo já está enviando, ou já enviou.
    #
    # Fora de transação -- o caso do despachante, que deixou de abrir uma,
    # e da confirmação manual, que também deixou (auditoria de 2026-10) --,
    # o `UPDATE` vale para as outras conexões na hora. Dentro de uma, o
    # outro processo espera a trava da linha e a encontra já resolvida.
    # Nos dois casos, um envio só.
    if Delivery.objects.filter(
        id=delivery.id, status=DeliveryStatus.PENDING,
    ).update(status=DeliveryStatus.SENDING) != 1:
        delivery.refresh_from_db(fields=['status', 'provider_id', 'next_attempt_at'])
        return
    delivery.status = DeliveryStatus.SENDING

    ativa = Tenant.objects.filter(
        id=delivery.tenant_id, status=TenantStatus.ACTIVE,
    ).exists()
    if not ativa:
        delivery.status = DeliveryStatus.CHANNEL_UNAVAILABLE
        delivery.save(update_fields=['status'])
        _record_attempt(delivery, DeliveryAttemptOutcome.FAILED, sanitized_error='tenant_inactive')
        return

    try:
        if delivery.channel == DeliveryChannel.EMAIL:
            # A clínica da entrega, sempre (auditoria de 2026-11-11). Sem
            # ela, quem não passava o vínculo do médico — o link do
            # documento, o lembrete de exame — saía pelo servidor e com o
            # remetente da instalação, mesmo com a clínica tendo o próprio:
            # a cadeia médico → clínica → instalação (CLAUDE.md §7-G)
            # pulava a clínica.
            send_email(
                delivery.contact.email, subject, message,
                physician_membership=physician_membership, tenant_id=delivery.tenant_id,
            )
        elif delivery.channel == DeliveryChannel.WHATSAPP:
            # Ramo próprio, e não o `else` do SMS: até aqui todo canal que
            # não fosse e-mail caía no SMSDEV.
            delivery.provider_id = _enviar_whatsapp(delivery, whatsapp)[:100]
        else:
            result = send_sms(
                delivery.contact.phone, message, refer=str(delivery.id),
                tenant_id=delivery.tenant_id,
            )
            delivery.provider_id = str(result.get('id', ''))[:100]
    except SmsChannelDisabled:
        # `CHANNEL_UNAVAILABLE`, e nao `NO_CONTACT`: o paciente tem
        # telefone, quem nao pode enviar e o sistema. Gravado como "sem
        # contato", isto mandava a clinica conferir a ficha do paciente
        # -- que estava certa -- enquanto a causa era credencial.
        delivery.status = DeliveryStatus.CHANNEL_UNAVAILABLE
        delivery.save(update_fields=['status'])
        _record_attempt(delivery, DeliveryAttemptOutcome.FAILED, sanitized_error='channel_disabled')
        return
    except WhatsAppIndisponivel as exc:
        # Como o SMS desligado: quem não pode enviar é o canal da clínica,
        # e não o paciente que não tem contato.
        delivery.status = DeliveryStatus.CHANNEL_UNAVAILABLE
        delivery.save(update_fields=['status'])
        _record_attempt(
            delivery, DeliveryAttemptOutcome.FAILED,
            provider_code='whatsapp', sanitized_error=str(exc),
        )
        return
    except WhatsAppRecusado as exc:
        # Recusa da Twilio (4xx): número inválido, modelo recusado,
        # credencial errada. Repetir não conserta, então "Falhou" com o
        # código — que é o que a lista de entregas mostra a quem vai
        # corrigir.
        if isinstance(exc, CredencialRecusada):
            _credencial_recusada(delivery.tenant_id, exc)
        delivery.status = DeliveryStatus.FAILED
        delivery.save(update_fields=['status'])
        _record_attempt(
            delivery, DeliveryAttemptOutcome.FAILED,
            provider_code=f'twilio:{exc.codigo}'[:100], sanitized_error=exc.texto,
        )
        return
    except (EmailSendFailed, SmsSendFailed, FalhaDeTransporte) as exc:
        # De volta à fila, como era antes da posse: falha de transporte é
        # tentativa registrada, e a entrega continua reenviável.
        delivery.status = DeliveryStatus.PENDING
        delivery.save(update_fields=['status'])
        _record_attempt(delivery, DeliveryAttemptOutcome.FAILED, sanitized_error=exc.__class__.__name__)
        adiadas = _ADIADAS.get()
        if adiadas is not None:
            adiadas.append(delivery.id)
        return
    except Exception as exc:
        # Rede final, e ela existe por um caso concreto: a mensagem de
        # documento passou de 160 caracteres, `send_sms` levantou
        # `ValueError`, ninguem tratou, e o medico viu `Server Error (500)`
        # com o documento ja assinado -- perdendo junto o e-mail, que a
        # transacao comum desfez.
        #
        # Entrega e **efeito colateral** do que o sistema faz, nunca a
        # coisa em si. Uma falha aqui tem de virar linha vermelha na lista
        # de entregas, para alguem reenviar; nunca uma tela de erro sobre
        # uma operacao que ja deu certo.
        delivery.status = DeliveryStatus.FAILED
        delivery.save(update_fields=['status'])
        _record_attempt(
            delivery, DeliveryAttemptOutcome.FAILED,
            sanitized_error=exc.__class__.__name__,
        )
        logger.exception(
            'communications: falha inesperada ao entregar %s por %s',
            delivery.id, delivery.channel,
        )
        return
    delivery.status = DeliveryStatus.ACCEPTED
    if delivery.channel == DeliveryChannel.SMS:
        # Email has no DLR-equivalent in this baseline, so ACCEPTED is its
        # final state; only SMS gets polled for a real DELIVERED/FAILED.
        delivery.next_attempt_at = timezone.now() + timezone.timedelta(minutes=POLL_OFFSETS_MINUTES[0])
    elif delivery.channel == DeliveryChannel.WHATSAPP:
        # O aviso de status da Twilio é quem resolve; a consulta periódica
        # só cobre o aviso que não chegou (`reconcile_pending_whatsapp`).
        from .reconciliation import WHATSAPP_PRIMEIRA_CONSULTA_MINUTOS

        delivery.next_attempt_at = timezone.now() + timezone.timedelta(
            minutes=WHATSAPP_PRIMEIRA_CONSULTA_MINUTOS,
        )
    delivery.save(update_fields=['status', 'provider_id', 'next_attempt_at'])
    _record_attempt(delivery, DeliveryAttemptOutcome.ACCEPTED)


def deliver_document(document, force_new_link=False, envio_id=None):
    """Manda o documento aos contatos autorizados do paciente.

    **A transação é por entrega, e não em volta de todas.** Era em volta
    de todas, e isso transformava uma falha de um canal no desaparecimento
    dos outros: quando o SMS estourou por exceder o segmento, o `rollback`
    levou junto a linha do e-mail que já tinha sido aceito — o paciente
    não recebia nada, e a lista de entregas não mostrava sequer a
    tentativa. Um canal que falha tem de aparecer falhando, sozinho.

    `force_new_link=False` é a entrega automática da emissão, e é
    idempotente: o evento da fila pode chegar duas vezes, e a segunda não
    pode mandar um segundo SMS ao paciente.

    `force_new_link=True` é o reenvio pedido por alguém na tela. Ali o
    contrário é que vale — a mensagem não chegou, ou o link expirou, e
    repetir é justamente o pedido. Cada reenvio **revoga o link anterior**:
    dois links vivos para o mesmo documento dobram a superfície e não
    servem a nada, e revogar é também a saída quando se suspeita que o
    link foi parar em mãos erradas.

    **Mas a repetição do mesmo reenvio não é outro reenvio** (auditoria de
    2026-10, C2). A tarefa tenta de novo quando algo estoura, e uma falha
    depois da primeira mensagem fazia a segunda volta revogar o link que
    acabara de chegar ao paciente e mandar outro: dois SMS, o primeiro com
    link morto. Com `envio_id` (o id da tarefa, que a nova tentativa
    preserva), a chave da entrega deixa de ser sorteada e passa a ser a
    marca do pedido: a repetição encontra o que já saiu e não envia de novo,
    e só revoga se nada deste pedido foi gravado ainda.
    """
    whatsapp = _whatsapp_da_ocasiao(document.tenant_id, 'documento')
    contacts = _eligible_document_contacts(document.patient, whatsapp=whatsapp)
    if not contacts:
        numero = document.document_number or 'sem número'
        _notify_no_contact(
            document.patient,
            f'{document.get_kind_display().lower()} {numero}',
        )
        return []

    marca = marca_do_envio(envio_id) if force_new_link and envio_id is not None else None
    ja_comecou = marca is not None and Delivery.objects.filter(
        document=document, idempotency_key__endswith=f':{marca}',
    ).exists()
    if force_new_link and not ja_comecou:
        # Uma vez, antes de qualquer link novo. Ficava dentro do laço, e a
        # segunda volta revogava o link que a primeira acabara de mandar:
        # no reenvio para e-mail e SMS, uma das duas mensagens chegava com
        # link morto (auditoria de 2026-10-09, ND-1121-003). Revogar aqui
        # fecha os links de antes do reenvio, que é a função dele, e deixa
        # vivos os deste lote. Na repetição do mesmo pedido, a revogação
        # já foi feita, e refazê-la mataria os links deste lote.
        with transaction.atomic():
            access.revoke_previous_tokens(document)

    deliveries = []
    vistos = set()
    for contact in _proprio_primeiro(contacts):
        fila = _channels_for(contact, whatsapp=whatsapp)
        while fila:
            channel = fila.pop(0)
            if _repetido(vistos, contact, channel):
                continue
            idem_key = f'document:{document.id}:{contact.id}:{channel}'
            if force_new_link:
                # Chave nova a cada reenvio: a restrição de unicidade
                # existe para o evento repetido não duplicar o envio, e
                # reaproveitá-la aqui faria o reenvio virar um silêncio.
                #
                # Sufixo aleatório, e não o relógio. Com precisão de
                # segundos, dois reenvios dentro do mesmo segundo caíam na
                # mesma chave: o segundo não enviava nada, não trocava o
                # link, e a tela ainda dizia que tinha enviado.
                #
                # Com a marca do pedido, a chave se repete só na repetição
                # do mesmo pedido -- que é quando ela deve se repetir.
                idem_key = f'{idem_key}:{marca or secrets.token_hex(4)}'
            # O token e gravado numa transacao curta, e a mensagem so sai
            # **depois** que ela fecha.
            #
            # Enviar dentro da transacao foi o que produziu o link que nao
            # valia: o e-mail saia com um token que ainda nao estava
            # visivel para outra conexao e que, se a transacao falhasse
            # adiante, nunca chegava a existir. O paciente recebia a
            # mensagem e a tela dizia "invalido ou expirado".
            #
            # O e-mail tambem e protegido por `on_commit` no backend; o SMS
            # nao passa por backend nenhum, e so esta ordem o cobre.
            raw_token = None
            with transaction.atomic():
                delivery, created = Delivery.objects.get_or_create(
                    tenant=document.tenant, idempotency_key=idem_key,
                    defaults={
                        'document': document, 'contact': contact, 'channel': channel,
                        'event_version': document.version,
                    },
                )
                if created or delivery.status == DeliveryStatus.PENDING:
                    token, raw_token = access.create_access_token(document, contact)
            if raw_token is not None:
                link = f'{settings.PUBLIC_BASE_URL}/d/{raw_token}/'
                _send(
                    delivery, _document_message(document, link, delivery.channel),
                    physician_membership=document.physician,
                    whatsapp=('documento', [_nome_da_clinica(document.tenant, do_documento(document)), link]),
                )
            deliveries.append(delivery)
            if _reserva_sms(contact, delivery):
                fila.append(DeliveryChannel.SMS)
    return deliveries


def _document_message(document, link, channel=None):
    """O texto que o paciente recebe, no formato do canal.

    Sem diagnóstico, sem medicação, sem o tipo do documento: a mensagem
    aparece na tela bloqueada do celular e é lida por quem estiver por
    perto. "Documento" basta para a pessoa saber que é dela e clicar.

    Dizer de antemão o que será pedido evita a ligação para a recepção —
    quem chega ao link já sabe que precisa do CPF em mãos.

    **Um texto por canal, e foi a falta disso que quebrou a entrega.** A
    mesma frase servia aos dois: no e-mail ficava bem, e no SMS dava 221
    caracteres contra um limite de 160. O `ValueError` que isso levantava
    não era tratado em lugar nenhum e subia até a view — o médico via
    `Server Error (500)` com o documento já assinado, e nem o e-mail saía,
    porque a transação que envolvia os dois canais era desfeita junto.
    """
    if channel != DeliveryChannel.SMS:
        return (
            f'{DOCUMENT_MESSAGE} {link} '
            'Para abrir, informe os 4 últimos dígitos do CPF do paciente.'
        )
    return _sms_document_message(link)


def _sms_document_message(link):
    """A mensagem de SMS que cabe num segmento.

    Escolhe entre a completa e a mínima conferindo o tamanho **com o link
    real**, e não por contagem feita a mão: o link depende de
    `PUBLIC_BASE_URL`, que muda por instalação, e uma contagem fixa
    quebraria na primeira que tivesse um domínio mais longo.

    Se nem a mínima couber, devolve a mínima mesmo assim: quem recusa é
    `smsdev.send_sms`, com `SmsSendFailed` — uma falha registrada na
    entrega, que a tela mostra, e não uma exceção solta.
    """
    completa = SMS_DOCUMENT_TEMPLATE.format(link=link)
    if len(completa) <= SMS_SEGMENTO:
        return completa
    return SMS_DOCUMENT_TEMPLATE_CURTO.format(link=link)


#: Estados em que um lembrete ainda faz sentido. Fora deles o paciente
#: já chegou, já foi atendido, faltou ou teve a consulta cancelada.
LEMBRETE_ESTADOS_VALIDOS = ('scheduled', 'confirmed')


def deliver_appointment_reminder(appointment, event_version):
    """Lembra o paciente do horário marcado.

    **O estado de agora manda sobre o evento de então** -- a mesma regra
    de `deliver_appointment_notice`, que o lembrete não tinha. Cancelar
    derruba os lembretes ainda pendentes (`invalidate_stale_reminders`),
    mas um que o despachante já tinha reclamado escapava, e saía
    "lembrete de consulta" para consulta cancelada (auditoria de
    2026-10-09, A5). Consulta que já começou também não vira lembrete:
    é o caso do evento atrasado por um worker parado.

    A versão do evento **não** é comparada com a do agendamento, apesar
    de parecer o óbvio: `row_version` sobe também ao confirmar e ao
    trocar o tipo, que não reagendam lembrete nenhum -- comparar
    calaria o lembrete de toda consulta confirmada. Quem descobre o
    lembrete substituído por uma remarcação é o consumidor
    (`scheduling.handlers`), olhando se há evento mais novo.

    Sem `atomic` em volta, de propósito: cada entrega se grava sozinha.
    Dentro de uma transação, uma falha ao pôr o e-mail na fila acontecia
    **depois** do commit que já dizia "aceita", e a mensagem sumia com a
    lista de entregas afirmando o contrário. Fora dela a falha cai em
    `_send`, que a registra na própria entrega.
    """
    if appointment.status not in LEMBRETE_ESTADOS_VALIDOS:
        return []
    if appointment.starts_at <= timezone.now():
        return []
    whatsapp = _whatsapp_da_ocasiao(appointment.tenant_id, 'lembrete')
    contacts = _eligible_reminder_contacts(appointment.patient, whatsapp=whatsapp)
    if not contacts:
        from django.utils import timezone as _tz

        quando = _tz.localtime(appointment.starts_at).strftime('%d/%m às %H:%M')
        _notify_no_contact(appointment.patient, f'lembrete do horário de {quando}')
        return []

    # `localtime`, e nao `starts_at` cru: aquele imprime em UTC, e o
    # lembrete chegava com o horario deslocado tres horas -- o paciente
    # aparecendo cedo ou perdendo a consulta, com a mensagem "certa".
    when = timezone.localtime(appointment.starts_at).strftime('%d/%m às %H:%M')
    clinic = (
        nome_para_paciente(appointment.tenant, do_horario(appointment)) or 'Clinica'
    )[:24]
    message = _encurtar_para_sms(
        REMINDER_MESSAGE_TEMPLATE, clinic, '', when, '',
    )
    variaveis = [_nome_da_clinica(appointment.tenant, do_horario(appointment)), *_data_e_hora(appointment.starts_at)]
    deliveries = []
    vistos = set()
    for contact in _proprio_primeiro(contacts):
        fila = _channels_for(contact, whatsapp=whatsapp)
        while fila:
            channel = fila.pop(0)
            if _repetido(vistos, contact, channel):
                continue
            idem_key = f'reminder:{appointment.id}:{event_version}:{contact.id}:{channel}'
            delivery, created = Delivery.objects.get_or_create(
                tenant=appointment.tenant, idempotency_key=idem_key,
                defaults={
                    'appointment': appointment, 'contact': contact, 'channel': channel,
                    'event_version': event_version,
                },
            )
            if created or delivery.status == DeliveryStatus.PENDING:
                _send(
                    delivery, message,
                    physician_membership=appointment.physician_membership,
                    whatsapp=('lembrete', variaveis),
                )
            deliveries.append(delivery)
            if _reserva_sms(contact, delivery):
                fila.append(DeliveryChannel.SMS)
    return deliveries


#: Lembrete do exame marcado numa agenda de recurso (1.30). Mesmo teto e
#: mesma redação do lembrete de consulta: "exame" no lugar de "consulta".
LEMBRETE_EXAME_TEMPLATE = (
    '{clinic}: lembrete de exame em {when}. Nao responda; '
    'duvidas, ligue para a clinica.'
)


def deliver_exam_reminder(reserva, event_version):
    """Lembra o paciente do exame marcado — as regras do lembrete de consulta.

    O estado de agora manda: cancelado, faltou, realizado ou já começado
    não recebe lembrete; remarcado recebe só o da versão nova
    (`agenda_exames.lembretes`). Um envio por endereço, como no de
    consulta.
    """
    from agenda_exames.models import EstadoReserva

    if reserva.estado not in (EstadoReserva.AGENDADA, EstadoReserva.CONFIRMADA):
        return []
    if reserva.inicio <= timezone.now():
        return []
    if event_version != reserva.versao_lembrete:
        return []
    # O modelo do lembrete de consulta, de propósito: "horário marcado" na
    # clínica, sem dizer que é exame nem qual — o nome do exame é dado de
    # saúde, e um modelo a mais seria outra aprovação na Meta para a mesma
    # mensagem.
    whatsapp = _whatsapp_da_ocasiao(reserva.tenant_id, 'lembrete')
    contacts = _eligible_reminder_contacts(reserva.paciente, whatsapp=whatsapp)
    when = timezone.localtime(reserva.inicio).strftime('%d/%m às %H:%M')
    if not contacts:
        _notify_no_contact(reserva.paciente, f'lembrete do exame de {when}')
        return []
    clinic = (nome_para_paciente(reserva.tenant, reserva.recurso.unidade) or 'Clinica')[:24]
    message = _encurtar_para_sms(LEMBRETE_EXAME_TEMPLATE, clinic, '', when, '')
    variaveis = [_nome_da_clinica(reserva.tenant, reserva.recurso.unidade), *_data_e_hora(reserva.inicio)]
    deliveries = []
    vistos = set()
    for contact in _proprio_primeiro(contacts):
        fila = _channels_for(contact, whatsapp=whatsapp)
        while fila:
            channel = fila.pop(0)
            if _repetido(vistos, contact, channel):
                continue
            idem_key = f'exame:{reserva.id}:{event_version}:{contact.id}:{channel}'
            delivery, created = Delivery.objects.get_or_create(
                tenant=reserva.tenant, idempotency_key=idem_key,
                defaults={
                    'reserva_exame': reserva, 'contact': contact, 'channel': channel,
                    'event_version': event_version,
                },
            )
            if created or delivery.status == DeliveryStatus.PENDING:
                _send(delivery, message, whatsapp=('lembrete', variaveis))
            deliveries.append(delivery)
            if _reserva_sms(contact, delivery):
                fila.append(DeliveryChannel.SMS)
    return deliveries


# --------------------------------------------------------------------------
# Lembrete de retorno previsto
# --------------------------------------------------------------------------

#: Aviso de que o retorno se aproxima. **Só por e-mail**, e não é economia.
#:
#: Confirmação de consulta é transacional: a pessoa marcou, o sistema
#: confirma. **Este aviso não é.** Não existe consulta marcada -- a clínica
#: procura o paciente para que uma exista. A leitura que sustenta o envio é
#: continuidade do cuidado (LGPD art. 11, II, "f" -- tutela da saúde por
#: profissional de saúde), e é ela que **dispensa consentimento**. A leitura
#: que não sustenta é captação de paciente, que exigiria opt-in específico.
#:
#: A diferença mora no texto, e por isso ele está escrito assim: informa
#: que o acompanhamento está previsto e diz como agendar. Não convida, não
#: lamenta ausência, não oferece nada. "Sentimos sua falta, agende já" é a
#: mesma mensagem do outro lado da linha.
#:
#: Por e-mail e não por SMS por três razões que se somam: o e-mail carrega
#: descadastro, cabe o texto inteiro, e não custa por mensagem -- disparo
#: recorrente para a base inteira em SMS vira conta.
RETURN_EMAIL_SUBJECT = 'Seu retorno está próximo'
RETURN_EMAIL_TEMPLATE = """Olá, {patient}.

No seu último atendimento ficou previsto um retorno com {doctor}, e ele se
aproxima:

  Retorno previsto para ... {when}

Para marcar, ligue para a clínica{contato}.

Esta mensagem é automática e esta caixa não recebe respostas — se você
responder a este e-mail, ninguém vai ler.

É apenas um aviso de acompanhamento: não contém informação clínica, nem
diagnóstico, nem resultado de exame.
"""


def _contatos_para_aviso(patient):
    """Quem pode receber o aviso de retorno, por e-mail.

    Exige `email_enabled` -- o aviso não é a execução de algo que a pessoa
    pediu, então a autorização dela é o que o sustenta -- e respeita a
    revogação de divulgação: quem pediu para não ser procurado não é
    procurado, ainda que a base legal aqui seja outra. Contato com validade
    vencida sai da lista, como em todo o resto deste módulo.
    """
    return [
        contato for contato in patient.contacts.all()
        if _still_valid(contato)
        and contato.email
        and contato.email_enabled
        and contato.marketing_opt_out_at is None
    ]


@transaction.atomic
def deliver_return_reminder(scheduled_return):
    """Avisa o paciente de que o retorno previsto se aproxima.

    Idempotente por retorno: a chave inclui o identificador do registro, e
    quem chama marca `notified_at`. Os dois juntos são o que impede o
    paciente de receber um e-mail por dia durante as três semanas que
    antecedem a data.

    Devolve a lista de entregas criadas -- vazia quando não há contato
    autorizado, que é informação e não falha: significa que a secretária
    precisa ligar.
    """
    from tenancy.models import Unidade
    from tenancy.unidades import id_do_atendimento, principal

    paciente = scheduled_return.patient
    contatos = _contatos_para_aviso(paciente)
    if not contatos:
        return []

    # O telefone de onde o paciente foi atendido: é lá que ele marca o
    # retorno.
    unidade_id = (
        id_do_atendimento(scheduled_return.origin_encounter_id)
        if scheduled_return.origin_encounter_id else None
    )
    unidade = (
        Unidade.objects.filter(id=unidade_id).first() if unidade_id else None
    ) or principal(scheduled_return.tenant_id)
    telefone = (unidade.phone or '').strip()
    medico = scheduled_return.physician_membership.user.get_full_name()
    mensagem = RETURN_EMAIL_TEMPLATE.format(
        patient=paciente.full_name.split()[0],
        doctor=medico,
        when=scheduled_return.due_on.strftime('%d/%m/%Y'),
        contato=f': {telefone}' if telefone else '',
    )

    entregas = []
    vistos = set()
    for contato in _proprio_primeiro(contatos):
        if _repetido(vistos, contato, DeliveryChannel.EMAIL):
            continue
        chave = f'return:{scheduled_return.id}:{contato.id}'
        entrega, criada = Delivery.objects.get_or_create(
            tenant_id=scheduled_return.tenant_id, idempotency_key=chave,
            defaults={
                'contact': contato, 'channel': DeliveryChannel.EMAIL,
                'event_version': 1, 'scheduled_return': scheduled_return,
            },
        )
        if criada or entrega.status == DeliveryStatus.PENDING:
            _send(
                entrega, mensagem, subject=RETURN_EMAIL_SUBJECT,
                physician_membership=scheduled_return.physician_membership,
            )
        entregas.append(entrega)
    return entregas


# --------------------------------------------------------------------------
# Confirmação enviada à mão pela secretaria
# --------------------------------------------------------------------------

#: Teto de um SMS. Acima disso a operadora quebra em duas mensagens, que
#: sao cobradas como duas e podem chegar fora de ordem.
SMS_MAX_CHARS = 160

#: O SMS **informa**, e nao pede resposta.
#:
#: A versao anterior dizia "Confirme respondendo a esta mensagem", e
#: ninguem le resposta de SMS: nao ha webhook, nao ha caixa de entrada, nao
#: ha nada. O paciente respondia "confirmo" e a mensagem morria no
#: provedor -- ele achando que tinha confirmado, a clinica sem saber.
#: Pedir uma acao que o sistema nao recebe e pior que nao pedir nada.
#:
#: "Nao responda" antes do caminho certo, e nao depois: quem le SMS le a
#: primeira linha e age. A instrucao de ligar so vale se a pessoa souber
#: antes que responder nao serve.
CONFIRMATION_SMS_TEMPLATE = (
    '{clinic}: consulta com {doctor} em {when}. Nao responda. '
    'Confirmar ou cancelar: ligue para a clinica{contato}.'
)
CONFIRMATION_EMAIL_SUBJECT = 'Confirmação de consulta'
#: O e-mail tem espaco, entao ele explica o que o SMS so consegue apontar.
#:
#: Duas frases carregam o essencial e estao la de proposito: que a caixa
#: nao recebe resposta -- senao a pessoa responde e espera retorno --, e
#: que o telefone e o unico caminho. A ausencia de informacao clinica
#: continua dita: e-mail nao e canal seguro, e quem recebe precisa saber
#: que nao ha diagnostico ali antes de encaminhar a mensagem para alguem.
#: O corpo do e-mail de horário — marcado, remarcado ou cancelado.
#:
#: **`Local` é o endereço, e não o nome da clínica.** Era o nome, e o
#: paciente recebia "Local: Clínica Tal" — que ele já sabia, e que não o
#: leva a lugar nenhum. O nome continua na primeira linha porque é o que
#: está escrito na porta; o endereço vem embaixo, e é ele que responde à
#: pergunta que a pessoa tem na mão.
#:
#: As quatro informações que a mensagem precisa carregar, e que estão
#: aqui de propósito: **quando**, **com quem**, **onde** e **como falar
#: com a clínica**. As três primeiras o sistema sabe; a quarta depende de
#: a clínica ter preenchido a identidade, e quando não tem, o texto diz
#: isso em vez de calar.
CONFIRMATION_EMAIL_TEMPLATE = """Olá, {patient}.

{abertura}

  Data e hora .... {when}
  Profissional ... {doctor}
  Local .......... {clinic}{address_block}{phone_block}

{instrucao}

Esta mensagem é automática e esta caixa não recebe respostas — se você
responder a este e-mail, ninguém vai ler.

É apenas um aviso sobre o seu horário: não contém informação clínica, nem
diagnóstico, nem resultado de exame.
"""

#: O que muda entre marcar, remarcar e cancelar: a abertura e a
#: instrução. O resto do corpo é o mesmo, e tem de ser — um cancelamento
#: que não repita data, profissional e local deixa o paciente sem saber
#: **qual** consulta foi desmarcada, e quem tem duas marcadas fica pior
#: do que sem aviso nenhum.
ASSUNTOS = {
    'booked': 'Consulta marcada',
    'rescheduled': 'Consulta remarcada',
    'cancelled': 'Consulta cancelada',
}
ABERTURAS = {
    'booked': 'Sua consulta está marcada:',
    'rescheduled': 'Sua consulta foi remarcada. O novo horário é:',
    'cancelled': 'Sua consulta foi CANCELADA. Era esta:',
}
INSTRUCOES = {
    'booked': 'Para confirmar, remarcar ou cancelar, ligue para a clínica{contato}.',
    'rescheduled': 'Se o novo horário não servir, ligue para a clínica{contato}.',
    'cancelled': 'Nenhum horário foi reservado no lugar. Para remarcar, ligue para a '
                 'clínica{contato}.',
}


class NoUsableContact(Exception):
    pass


def confirmation_contacts(appointment, channel):
    """Contatos que podem receber a confirmação por este canal.

    **Não** exige o opt-in nem a verificação que os lembretes automáticos
    exigem, e a diferença é deliberada: aqui a secretária acabou de falar
    com a pessoa e está confirmando o horário no número que ela mesma
    passou. É mensagem transacional, pedida por quem atende, para quem
    marcou — não é disparo automático nem comunicação de marketing.

    Exigir verificação prévia inviabilizaria justamente o caso do
    pré-cadastro por telefone, que é o motivo de o canal existir.

    Continua valendo: contato com validade vencida sai da lista, e a
    mensagem não leva conteúdo clínico.
    """
    field = 'email' if channel == DeliveryChannel.EMAIL else 'phone'
    vistos = set()
    return [
        contact for contact in _proprio_primeiro(appointment.patient.contacts.all())
        if _still_valid(contact) and getattr(contact, field)
        and not _repetido(vistos, contact, channel)
    ]


def _contato_e_endereco_da_clinica(tenant):
    """Telefone, endereço e mapa da unidade principal — para o que não tem horário.

    A prévia do texto do WhatsApp na tela de Integrações, por exemplo. O que
    tem horário usa `_contato_e_endereco(unidade do horário)`.
    """
    from tenancy.unidades import principal

    return _contato_e_endereco(principal(tenant.id))


def _contato_e_endereco(unidade):
    """Telefone, endereço e mapa do lugar onde o paciente vai ser atendido.

    Sem ele, a mensagem diz "ligue para a clínica" e a pessoa tem de
    procurar o número. Com ele, a instrução é acionável no próprio texto —
    que é o ponto de mandar a mensagem.

    Nunca levanta: perfil ausente é o estado de uma clínica que acabou de
    nascer, e uma confirmação de horário não deve falhar porque ninguém
    preencheu o cadastro ainda.
    """
    # Desde as unidades (`docs/specs/2026-12-02-unidades.md`) o lugar vem
    # da unidade, e não mais do `ClinicProfile`: com dois endereços, o
    # paciente tem de receber o da consulta dele. A clínica que nunca abriu
    # a identidade tem a principal em branco, e a mensagem sai sem endereço
    # e sem telefone, como saía.
    if unidade is None:
        return '', '', ''
    telefone = (unidade.phone or '').strip()
    endereco = unidade.address_summary().strip()
    mapa = (
        f'https://www.google.com/maps/search/?api=1&query={quote_plus(endereco)}'
        if endereco else ''
    )
    return telefone, endereco, mapa


def _encurtar_para_sms(modelo, clinic, doctor, when, contato):
    """Monta o SMS garantindo o teto, sem decepar a frase.

    O corte cego `texto[:160]` que existia aqui cabia enquanto o texto
    fosse este; qualquer palavra a mais na redação passava a cortar o fim
    da instrução — e o fim é justamente onde está o que a pessoa deve
    fazer. Uma mensagem que termina em "ligue para a cl" é pior que uma
    sem instrução nenhuma.

    A ordem em que se cede é deliberada, e vai do menos ao mais
    informativo:

    1. o telefone sai — quem marcou consulta tem o número da clínica;
    2. o sobrenome do médico sai, ficando o primeiro nome;
    3. o nome da clínica encolhe — ela já se identifica pelo remetente do
       SMS (`sms_sender_name`).

    O texto fixo nunca é tocado: ele é a mensagem.
    """
    def montar(c, d, ct):
        return modelo.format(clinic=c, doctor=d, when=when, contato=ct)

    for candidato in (
        montar(clinic, doctor, contato),
        montar(clinic, doctor, ''),
        montar(clinic, doctor.split()[0] if doctor else '', ''),
        montar(clinic[:24], doctor.split()[0] if doctor else '', ''),
        montar(clinic[:14], doctor.split()[0] if doctor else '', ''),
    ):
        if len(candidato) <= SMS_MAX_CHARS:
            return candidato
    # Fim de linha: nomes absurdamente longos. Corta, mas no espaço, para
    # a mensagem terminar numa palavra inteira.
    return montar(clinic[:14], doctor.split()[0] if doctor else '', '')[:SMS_MAX_CHARS].rsplit(' ', 1)[0]


def _confirmation_message(appointment, channel, motivo='booked'):
    """O texto que o paciente recebe sobre o horário dele.

    `motivo` escolhe a abertura e a instrução — marcado, remarcado ou
    cancelado. O miolo (quando, com quem, onde) é o mesmo nos três de
    propósito: um cancelamento sem esses dados não diz **qual** consulta
    caiu, e quem tem duas marcadas fica pior do que sem aviso.
    """
    from tenancy.unidades import do_horario

    tenant = appointment.tenant
    unidade = do_horario(appointment)
    clinic = (nome_para_paciente(tenant, unidade) or 'Clinica')[:40]
    doctor = (
        appointment.physician_membership.user.get_full_name()
        or appointment.physician_membership.user.email
    )
    telefone, endereco, mapa = _contato_e_endereco(unidade)
    when = timezone.localtime(appointment.starts_at).strftime('%d/%m/%Y às %H:%M')
    if channel == DeliveryChannel.EMAIL:
        if endereco:
            address_block = (
                f'\n                   {endereco}'
                f'\n  Como chegar .... {mapa}'
            )
        else:
            # Sem endereço cadastrado, dizer isso é melhor do que deixar
            # o paciente supor que o nome da clínica basta para chegar.
            address_block = (
                '\n                   (endereço não cadastrado — confirme por telefone)'
            )
        phone_block = f'\n  Telefone ....... {telefone}' if telefone else ''
        return CONFIRMATION_EMAIL_TEMPLATE.format(
            patient=appointment.patient.full_name.split()[0],
            when=when, doctor=doctor, clinic=clinic,
            abertura=ABERTURAS[motivo],
            instrucao=INSTRUCOES[motivo].format(
                contato=f': {telefone}' if telefone else '',
            ),
            address_block=address_block,
            phone_block=phone_block,
        )
    # SMS: a data perde o ano, que a pessoa já sabe, e o resto cede na
    # ordem de `_encurtar_para_sms`.
    short_when = timezone.localtime(appointment.starts_at).strftime('%d/%m às %H:%M')
    return _encurtar_para_sms(
        CONFIRMATION_SMS_TEMPLATE, clinic, doctor, short_when,
        f': {telefone}' if telefone else '',
    )


def deliver_appointment_notice(appointment, motivo, event_version):
    """Avisa o paciente, por e-mail, que o horário dele mudou de estado.

    Nasce de evento e roda **no worker** — marcar e cancelar são atos de
    tela, e a entrega não pode prender a tela nem falhar junto com ela.

    **Só e-mail, de propósito.** SMS custa crédito, é recurso de plano, e
    o aviso automático dispararia em todo agendamento de toda clínica; o
    canal continua disponível pela confirmação que a secretária manda à
    mão, que é quando alguém decidiu gastar. E-mail não tem esse custo.

    Os contatos são os de `confirmation_contacts`, que não exigem opt-in:
    é mensagem transacional sobre um horário que a própria pessoa marcou,
    no endereço que ela deu — inclusive o do pré-cadastro por telefone,
    que é justamente quem mais precisa do aviso. Contato com validade
    vencida continua fora, e a mensagem não leva conteúdo clínico.

    Idempotente pela chave da entrega: o dispatcher pode reentregar o
    evento, e o paciente não recebe dois e-mails do mesmo cancelamento.

    **E o WhatsApp da clínica**, quando ela o ligou para a ocasião e o
    contato deu o aceite próprio (`_aviso_por_whatsapp`); o SMS continua
    fora, pelos motivos acima.
    """
    # ------------------------------------------- duas guardas de coerência
    #
    # Nenhuma delas substitui `JANELA_DO_AVISO` em `handlers.py`, que é a
    # que pega o replay; estas pegam o resto, e cada uma por conta
    # própria.
    #
    # **Consulta que já aconteceu não vira aviso.** "Sua consulta está
    # marcada" sobre a semana passada não é mensagem — é confusão. Em
    # 2026-10-07, quatro pacientes receberam exatamente isso.
    if appointment.starts_at < timezone.now():
        return []

    # **O estado de agora manda sobre o fato de então.** Entre o evento e
    # a entrega cabe uma transição: marcar e cancelar em seguida emite os
    # dois eventos, e se o do "marcada" for processado depois o paciente
    # recebe a confirmação de um horário que já caiu. Duas pessoas
    # receberam "sua consulta está marcada" para consulta cancelada.
    from scheduling.models import AppointmentStatus

    cancelada = appointment.status == AppointmentStatus.CANCELLED
    if motivo == 'cancelled' and not cancelada:
        return []
    if motivo in ('booked', 'rescheduled') and cancelada:
        return []

    deliveries = _aviso_por_whatsapp(appointment, motivo, event_version)
    contacts = confirmation_contacts(appointment, DeliveryChannel.EMAIL)
    if not contacts:
        return deliveries
    message = _confirmation_message(appointment, DeliveryChannel.EMAIL, motivo=motivo)
    assunto = ASSUNTOS[motivo]
    for contact in contacts:
        idem_key = f'notice:{motivo}:{appointment.id}:{event_version}:{contact.id}'
        delivery, created = Delivery.objects.get_or_create(
            tenant=appointment.tenant, idempotency_key=idem_key,
            defaults={
                'appointment': appointment, 'contact': contact,
                'channel': DeliveryChannel.EMAIL, 'event_version': event_version,
            },
        )
        if created or delivery.status == DeliveryStatus.PENDING:
            _send(
                delivery, message, subject=assunto,
                physician_membership=appointment.physician_membership,
            )
        deliveries.append(delivery)
    return deliveries


#: O motivo do aviso de horário → a ocasião do WhatsApp.
_EVENTO_DO_AVISO = {'booked': 'marcado', 'rescheduled': 'remarcado', 'cancelled': 'cancelado'}


def _aviso_por_whatsapp(appointment, motivo, event_version):
    """O aviso de horário pelo WhatsApp da clínica, além do e-mail.

    Diferente do e-mail deste aviso, que vai a qualquer contato com endereço
    (mensagem transacional no endereço que a pessoa deu), o WhatsApp exige o
    **aceite próprio** do contato: a política do WhatsApp só permite falar
    com quem autorizou, e o custo é da clínica. Sem SMS aqui, como antes — o
    WhatsApp entra no lugar de nada, não no do SMS.

    Chave própria (`…:whatsapp`), para não colidir com a do e-mail, que é
    mais antiga e fica como estava.
    """
    evento = _EVENTO_DO_AVISO.get(motivo)
    if evento is None or not _whatsapp_da_ocasiao(appointment.tenant_id, evento):
        return []
    variaveis = [_nome_da_clinica(appointment.tenant, do_horario(appointment)), *_data_e_hora(appointment.starts_at)]
    deliveries = []
    vistos = set()
    contatos = [
        c for c in _proprio_primeiro(appointment.patient.contacts.all()) if c.aceita_whatsapp
    ]
    for contact in contatos:
        if _repetido(vistos, contact, DeliveryChannel.WHATSAPP):
            continue
        idem_key = f'notice:{motivo}:{appointment.id}:{event_version}:{contact.id}:whatsapp'
        delivery, created = Delivery.objects.get_or_create(
            tenant=appointment.tenant, idempotency_key=idem_key,
            defaults={
                'appointment': appointment, 'contact': contact,
                'channel': DeliveryChannel.WHATSAPP, 'event_version': event_version,
            },
        )
        if created or delivery.status == DeliveryStatus.PENDING:
            _send(delivery, '', whatsapp=(evento, variaveis))
        deliveries.append(delivery)
    return deliveries


def marca_do_envio(envio_id):
    """Oito caracteres que identificam um pedido de envio entre as repetições dele.

    `envio_id` é o id da tarefa do Celery, que a nova tentativa automática
    preserva. O id inteiro não cabe: a chave de idempotência tem 100
    caracteres, e as dos dois envios já passam de 90.
    """
    return hashlib.sha256(str(envio_id).encode()).hexdigest()[:8]


def send_appointment_confirmation(context, appointment, channel, actor_id, contact=None, envio_id=None):
    """Envia a confirmação de um horário por SMS ou e-mail.

    Reenvio é permitido de propósito: a mensagem pode não chegar, e a
    secretária precisa poder mandar de novo. Cada envio é uma `Delivery`
    própria, numerada — o histórico mostra quantas vezes se tentou, em vez de
    sobrescrever a tentativa anterior.

    **Repetir o pedido não é reenviar** (auditoria de 2026-10, C1). A tarefa
    tenta de novo quando algo estoura, e o que estourava podia vir
    **depois** do SMS — a trilha de auditoria, a gravação da entrega. A
    função inteira era uma transação: a falha desfazia a `Delivery`, o SMS
    que já tinha saído sumia do histórico, e a nova tentativa, sem como
    saber dele, mandava outro. Agora a entrega é gravada antes do envio,
    numa transação que fecha antes dele, e leva a marca do pedido
    (`envio_id`); a repetição a encontra e não envia de novo — `_send` só
    envia entrega que ainda está na fila. Dois cliques são dois pedidos,
    com marcas diferentes, e continuam sendo dois envios.
    """
    from audit.services import record_audit_event

    candidates = [contact] if contact is not None else confirmation_contacts(appointment, channel)
    candidates = [c for c in candidates if c is not None]
    if not candidates:
        campo = 'e-mail' if channel == DeliveryChannel.EMAIL else 'telefone'
        raise NoUsableContact(
            f'Nenhum contato deste paciente tem {campo} cadastrado. '
            'Inclua o contato na ficha do paciente.'
        )

    target = candidates[0]
    message = _confirmation_message(appointment, channel)
    anteriores = Delivery.objects.filter(
        appointment=appointment, contact=target, channel=channel,
        idempotency_key__startswith=f'confirmation:{appointment.id}:',
    )
    delivery = None
    if envio_id is not None:
        marca = marca_do_envio(envio_id)
        delivery = anteriores.filter(idempotency_key__endswith=f':{marca}').first()
    if delivery is not None:
        sent = anteriores.filter(created_at__lt=delivery.created_at).count()
    else:
        sent = anteriores.count()
        # Sem o contato na chave quando há marca: com ele, a chave de e-mail
        # passaria dos 100 caracteres. A marca já a torna única.
        chave = (
            f'confirmation:{appointment.id}:{channel}:{sent + 1}:{marca}'
            if envio_id is not None
            else f'confirmation:{appointment.id}:{target.id}:{channel}:{sent + 1}'
        )
        with transaction.atomic():
            delivery = Delivery.objects.create(
                tenant=appointment.tenant, appointment=appointment, contact=target, channel=channel,
                event_version=appointment.row_version, idempotency_key=chave,
            )
    _send(
        delivery, message, subject=CONFIRMATION_EMAIL_SUBJECT,
        physician_membership=appointment.physician_membership,
    )
    delivery.refresh_from_db()
    record_audit_event(
        actor_id, appointment.tenant_id, 'communications.confirmation_sent',
        object_type='appointment', object_id=appointment.id, outcome='success',
        integrity_metadata={
            'channel': channel, 'contact_id': str(target.id), 'status': delivery.status,
            'attempt': sent + 1,
        },
    )
    return delivery


#: O assunto e o corpo do e-mail do teleatendimento, à parte do aviso de
#: horário de propósito: o link e as orientações do vídeo só saem **quando a
#: secretária clica em "Enviar link"**, nunca junto com a confirmação comum —
#: a maioria das consultas é presencial, e o aviso de sempre não deve mudar.
TELECONSULTA_EMAIL_SUBJECT = 'Link do seu teleatendimento'

TELECONSULTA_EMAIL_TEMPLATE = """Olá, {patient}.

Sua consulta por vídeo (teleatendimento) está marcada:

  Data e hora .... {when}
  Profissional ... {doctor}
{plataforma_bloco}  Link do vídeo .. {link}

No horário combinado, abra o link acima para entrar na consulta.

Para a teleconsulta correr bem:
  - fique num local bem iluminado e reservado;
  - prefira um computador (câmera e tela maiores ajudam);
  - confira a sua conexão de internet antes de começar.

Ao participar da teleconsulta, você concorda com o termo de consentimento,
que pode ler aqui:
  {termo}

Esta mensagem é automática e esta caixa não recebe respostas — se você
responder a este e-mail, ninguém vai ler.

É apenas o acesso ao seu atendimento por vídeo: não contém informação
clínica, nem diagnóstico, nem resultado de exame.
"""

#: Plataformas de vídeo reconhecidas pelo domínio do link, só para dizer o
#: nome no e-mail ("pela plataforma Google Meet"). A lista é de conveniência,
#: não de permissão: um link de qualquer outra plataforma é aceito e enviado
#: igual, só sem o nome por extenso.
PLATAFORMAS_DE_VIDEO = {
    'meet.google.com': 'Google Meet',
    'teams.microsoft.com': 'Microsoft Teams',
    'teams.live.com': 'Microsoft Teams',
    'zoom.us': 'Zoom',
    'whereby.com': 'Whereby',
    'meet.jit.si': 'Jitsi Meet',
}


def plataforma_do_link(url):
    """O nome da plataforma de vídeo pelo domínio do link, ou '' se não for uma
    das conhecidas. Serve só para o texto do e-mail — qualquer link vale."""
    host = (urlparse(url or '').hostname or '').lower()
    if not host:
        return ''
    for dominio, nome in PLATAFORMAS_DE_VIDEO.items():
        if host == dominio or host.endswith('.' + dominio):
            return nome
    return ''


def _teleconsulta_message(appointment):
    """O corpo do e-mail do teleatendimento, com o link e as orientações."""
    from base import seo

    doctor = (
        appointment.physician_membership.user.get_full_name()
        or appointment.physician_membership.user.email
    )
    when = timezone.localtime(appointment.starts_at).strftime('%d/%m/%Y às %H:%M')
    nome_plataforma = plataforma_do_link(appointment.teleatendimento_link)
    plataforma_bloco = (
        f'  Plataforma ..... {nome_plataforma}\n' if nome_plataforma else ''
    )
    return TELECONSULTA_EMAIL_TEMPLATE.format(
        patient=appointment.patient.full_name.split()[0],
        when=when, doctor=doctor,
        plataforma_bloco=plataforma_bloco,
        link=appointment.teleatendimento_link,
        termo=seo.absoluta('/termo-teleconsulta/'),
    )


class SemLinkDeTeleconsulta(Exception):
    """O horário não tem link de vídeo para enviar."""


def enviar_link_teleconsulta(context, appointment, actor_id, contact=None, envio_id=None):
    """Manda ao paciente, por e-mail, o link do teleatendimento e o termo.

    Espelha `send_appointment_confirmation` (entrega gravada antes do envio,
    marcada pelo pedido para a repetição não reenviar, envio pelo worker), mas:

    - é **só e-mail** — o link e as orientações não cabem num SMS, e o termo é
      para ler numa tela;
    - **não é o aviso de horário**: só sai quando a secretária clica em
      "Enviar link", então a confirmação comum da agenda não muda;
    - exige o horário marcado como teleatendimento e com link preenchido.

    O audit event **não** leva o link (pode conter token de acesso à sala).
    """
    from audit.services import record_audit_event

    if not appointment.teleatendimento or not (appointment.teleatendimento_link or '').strip():
        raise SemLinkDeTeleconsulta(
            'Guarde o link do vídeo no horário antes de enviá-lo ao paciente.'
        )

    candidates = [contact] if contact is not None else confirmation_contacts(
        appointment, DeliveryChannel.EMAIL,
    )
    candidates = [c for c in candidates if c is not None]
    if not candidates:
        raise NoUsableContact(
            'Nenhum contato deste paciente tem e-mail cadastrado. '
            'Inclua o contato na ficha do paciente.'
        )

    target = candidates[0]
    message = _teleconsulta_message(appointment)
    anteriores = Delivery.objects.filter(
        appointment=appointment, contact=target, channel=DeliveryChannel.EMAIL,
        idempotency_key__startswith=f'teleconsulta:{appointment.id}:',
    )
    delivery = None
    if envio_id is not None:
        marca = marca_do_envio(envio_id)
        delivery = anteriores.filter(idempotency_key__endswith=f':{marca}').first()
    if delivery is not None:
        sent = anteriores.filter(created_at__lt=delivery.created_at).count()
    else:
        sent = anteriores.count()
        chave = (
            f'teleconsulta:{appointment.id}:{sent + 1}:{marca}'
            if envio_id is not None
            else f'teleconsulta:{appointment.id}:{target.id}:{sent + 1}'
        )
        with transaction.atomic():
            delivery = Delivery.objects.create(
                tenant=appointment.tenant, appointment=appointment, contact=target,
                channel=DeliveryChannel.EMAIL, event_version=appointment.row_version,
                idempotency_key=chave,
            )
    _send(
        delivery, message, subject=TELECONSULTA_EMAIL_SUBJECT,
        physician_membership=appointment.physician_membership,
    )
    delivery.refresh_from_db()
    record_audit_event(
        actor_id, appointment.tenant_id, 'communications.teleconsulta_link_sent',
        object_type='appointment', object_id=appointment.id, outcome='success',
        integrity_metadata={
            'contact_id': str(target.id), 'status': delivery.status, 'attempt': sent + 1,
        },
    )
    return delivery
