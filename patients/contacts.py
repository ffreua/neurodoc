from .models import PatientContact

#: Relação que marca o contato do **próprio** paciente, e não de um
#: parente ou responsável.
#:
#: Estava escrita à mão em `patients/forms.py` e em
#: `scheduling/services.py`. Duas cópias de uma string que outro código
#: compara: quem ajustasse a acentuação de uma delas deixaria de casar com
#: a outra, e o contato do paciente passaria a ser tratado como o de um
#: terceiro — sem erro nenhum, só deixando de sincronizar.
SELF_RELATIONSHIP = 'Próprio paciente'


def confirm_contact_channels(contact, confirmed_at=None):
    """Registra os canais que a equipe conferiu ao salvar o contato.

    Habilitar SMS/e-mail na ficha é um ato explícito da equipe, não uma
    inferência a partir da mera existência do dado. Só o canal habilitado e
    preenchido recebe a data; o outro continua inelegível para entrega.
    """
    from django.utils import timezone

    confirmed_at = confirmed_at or timezone.now()
    fields = []
    if contact.sms_enabled and contact.phone and contact.verified_phone_at is None:
        contact.verified_phone_at = confirmed_at
        fields.append('verified_phone_at')
    if contact.email_enabled and contact.email and contact.verified_email_at is None:
        contact.verified_email_at = confirmed_at
        fields.append('verified_email_at')
    if fields:
        contact.save(update_fields=[*fields, 'updated_at'])
    return fields


def confirm_self_contact_channels(patient, confirmed_at=None):
    """Confirma o contato do próprio paciente ao concluir o pré-cadastro."""
    confirmed = 0
    for contact in patient.contacts.filter(relationship=SELF_RELATIONSHIP):
        confirmed += len(confirm_contact_channels(contact, confirmed_at=confirmed_at))
    return confirmed


def contato_proprio(patient):
    """O contato vigente do próprio paciente, o mais antigo, ou `None`.

    É ele que a agenda mostra e altera nas caixas de autorização: o de um
    parente tem consentimento próprio, dado por outra pessoa, e não se
    decide ao telefone com o paciente.
    """
    for contato in patient.contacts.filter(relationship=SELF_RELATIONSHIP).order_by('created_at'):
        if contato_vigente(contato):
            return contato
    return None


def estado_das_autorizacoes(contato):
    """O que as caixas da agenda mostram para este contato.

    Só sim/não e se o dado existe — nunca o telefone nem o e-mail: a
    resposta vai para o navegador da agenda, e a caixa não precisa deles.
    """
    if contato is None:
        return {'contato': False, 'telefone': False, 'email': False,
                'whatsapp': False, 'aceita_email': False, 'aceita_sms': False}
    return {
        'contato': True,
        'telefone': bool(contato.phone),
        'email': bool(contato.email),
        'whatsapp': bool(contato.whatsapp_opt_in_at and not contato.whatsapp_opt_out_at),
        'aceita_email': bool(contato.email_enabled),
        'aceita_sms': bool(contato.sms_enabled),
    }


def registrar_autorizacoes(contato, *, whatsapp, email, sms, evidencia_whatsapp, agora=None):
    """Grava o sim/não da recepção nos três canais do contato (2026-12-01).

    As caixas "WhatsApp", "E-mail" e "SMS" da agenda: a secretária pergunta
    ao telefone, marca, e o paciente já fica apto (ou não) a receber as
    mensagens do consultório. As regras são as mesmas da ficha
    (`forms.PatientContactForm`), para a agenda não virar uma porta com
    regra própria:

    - WhatsApp é aceite **com data e procedência**: marcar registra a data
      e a evidência (quem registrou, quando e como); desmarcar registra a
      revogação e **preserva** a data original, que é a prova de que o
      aceite existia quando as mensagens anteriores saíram;
    - e-mail e SMS ligam o canal, e marcado com o dado preenchido é a
      conferência da equipe (`confirm_contact_channels`), a mesma que a
      ficha faz ao salvar;
    - canal sem o dado (WhatsApp ou SMS sem telefone, e-mail sem endereço)
      não é ligado: seria um aceite que não se exerce, e que depois se lê
      como recusa.

    Autorizar qualquer canal autoriza também a entrega dos documentos que
    o próprio paciente pedir — é o "todas as comunicações do consultório"
    do pedido. Não desmarca a entrega quando nenhum canal é marcado: sem
    canal ela já não sai, e a autorização dada antes na ficha fica como
    estava. Divulgação (campanha) **não** passa por aqui: exige
    consentimento específico e destacado (LGPD art. 11, I).

    Devolve a lista dos campos alterados — vazia quando nada mudou, e então
    nada é gravado.
    """
    from django.utils import timezone

    agora = agora or timezone.now()
    tem_telefone = bool(contato.phone)
    tem_email = bool(contato.email)
    mudou = []

    ativo = bool(contato.whatsapp_opt_in_at and not contato.whatsapp_opt_out_at)
    if whatsapp and tem_telefone and not ativo:
        contato.whatsapp_opt_in_at = agora
        contato.whatsapp_opt_out_at = None
        contato.whatsapp_opt_in_evidence = (evidencia_whatsapp or '')[:255]
        mudou += ['whatsapp_opt_in_at', 'whatsapp_opt_out_at', 'whatsapp_opt_in_evidence']
    elif not whatsapp and ativo:
        contato.whatsapp_opt_out_at = agora
        mudou.append('whatsapp_opt_out_at')

    quer_email = bool(email and tem_email)
    if contato.email_enabled != quer_email:
        contato.email_enabled = quer_email
        mudou.append('email_enabled')
    quer_sms = bool(sms and tem_telefone)
    if contato.sms_enabled != quer_sms:
        contato.sms_enabled = quer_sms
        mudou.append('sms_enabled')

    algum = bool((whatsapp and tem_telefone) or quer_email or quer_sms)
    if algum and not contato.authorized_for_documents:
        contato.authorized_for_documents = True
        mudou.append('authorized_for_documents')

    if mudou:
        contato.full_clean()
        contato.save(update_fields=[*mudou, 'updated_at'])
    # Depois de gravar: a conferência só data o canal ligado e preenchido, e
    # grava sozinha o que mudar.
    mudou += confirm_contact_channels(contato, confirmed_at=agora)
    return mudou


def evidencia_da_agenda(nome_de_quem_registra, agora=None):
    """A procedência do aceite de WhatsApp dado ao marcar pela agenda."""
    from django.utils import timezone

    dia = timezone.localtime(agora or timezone.now()).strftime('%d/%m/%Y')
    quem = (nome_de_quem_registra or '').strip() or 'a recepção'
    return f'Autorização verbal ao marcar pela agenda em {dia}, registrada por {quem}'[:255]


def sync_self_contact_name(patient):
    """Renomeia o contato do próprio paciente quando o paciente é renomeado.

    O contato guarda uma **cópia** do nome, e a cópia não acompanhava a
    ficha: renomear um paciente deixava a lista de Contatos mostrando o
    nome antigo ao lado do telefone novo. Apareceu em uso real, num
    cadastro de teste que virou cadastro de verdade — que é justamente o
    caminho em que o nome muda.

    Não é cosmético. O nome do contato é o que aparece no comprovante de
    entrega de documento (`documents/medical_detail.html`), e ali ele
    responde "para quem esta receita foi enviada". Um nome errado nessa
    linha é um registro de entrega que aponta para a pessoa errada.

    **Só os contatos do próprio paciente.** O de um parente tem nome
    próprio e não se deduz do da ficha — sincronizá-lo apagaria o nome de
    quem cuida do paciente.

    Devolve quantas linhas mudaram, para quem chama poder registrar.
    """
    return patient.contacts.filter(
        relationship=SELF_RELATIONSHIP,
    ).exclude(name=patient.full_name).update(name=patient.full_name)


def create_contact(context, patient, **fields):
    contact = PatientContact(tenant_id=context.tenant_id, patient=patient, **fields)
    contact.full_clean()
    contact.save()
    return contact


def authorized_document_contacts(patient):
    """Contacts eligible to receive documents — distinct from the general list."""
    return patient.contacts.filter(authorized_for_documents=True)


def contato_vigente(contact, agora=None):
    """Se o contato ainda vale: sem validade, ou validade no futuro.

    A mesma regra de `communications.services._still_valid`, que é quem
    decide se uma mensagem sai. É também o que a tela usa para esconder o
    contato excluído — ver `remove_contact`.
    """
    from django.utils import timezone

    agora = agora or timezone.now()
    return contact.valid_until is None or contact.valid_until > agora


def remove_contact(contact):
    """Exclui o contato. Devolve `'apagado'` ou `'encerrado'`.

    **Apaga quando nada aponta para ele.** O contato digitado errado, que
    nunca recebeu mensagem, sai do banco.

    **Encerra quando há histórico.** A entrega de documento, o link enviado
    e o destinatário de campanha apontam para o contato com `PROTECT`, e
    apontam de propósito: são o registro de **para quem** uma receita foi
    enviada. Apagá-los para conseguir apagar o contato trocaria um contato
    indesejado por um buraco no comprovante de entrega.

    Encerrar é vencer a validade (`valid_until`) agora — e não uma marca
    nova. A escolha é pelo que já existe: todo caminho que **envia**
    (documento, confirmação, lembrete, aviso de horário, campanha) já
    recusa contato vencido, então o encerrado deixa de receber sem que
    nenhum desses caminhos precise saber que exclusão existe. Uma coluna
    nova "excluído" teria de ser lembrada em cada um, e o primeiro
    esquecido mandaria SMS para quem a clínica tirou da ficha.

    Junto, desliga as autorizações e revoga os links de documento ainda
    abertos: quem exclui um contato está dizendo que aquela pessoa não
    recebe mais nada daqui — inclusive o link que já está no celular dela.
    """
    from django.db import transaction
    from django.utils import timezone

    from communications.models import Delivery, DocumentAccessToken, MarketingRecipient

    with transaction.atomic():
        com_historico = (
            Delivery.objects.filter(contact=contact).exists()
            or DocumentAccessToken.objects.filter(contact=contact).exists()
            or MarketingRecipient.objects.filter(contact=contact).exists()
        )
        if not com_historico:
            contact.delete()
            return 'apagado'
        agora = timezone.now()
        DocumentAccessToken.objects.filter(
            contact=contact, revoked_at__isnull=True,
        ).update(revoked_at=agora)
        contact.valid_until = agora
        contact.sms_enabled = False
        contact.email_enabled = False
        contact.authorized_for_documents = False
        contact.legal_authority = False
        campos = ['valid_until', 'sms_enabled', 'email_enabled', 'authorized_for_documents',
                  'legal_authority', 'updated_at']
        if contact.marketing_opt_in_at and not contact.marketing_opt_out_at:
            contact.marketing_opt_out_at = agora
            campos.append('marketing_opt_out_at')
        # O aceite do WhatsApp cai junto: contato encerrado não recebe nada.
        if contact.whatsapp_opt_in_at and not contact.whatsapp_opt_out_at:
            contact.whatsapp_opt_out_at = agora
            campos.append('whatsapp_opt_out_at')
        contact.save(update_fields=campos)
        return 'encerrado'
