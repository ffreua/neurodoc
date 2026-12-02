"""Estrutura comum a todo documento médico: timbre, identificação e rodapé.

O que muda entre uma receita e um encaminhamento é o miolo. O resto — quem
assina, para quem, quando, sob que número, e como conferir se é verdadeiro —
é o mesmo, e é o que a CFM 2.381/2024 exige em todos eles.
"""

import io
from xml.sax.saxutils import escape

from django.conf import settings
from django.utils import timezone
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm, mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    BaseDocTemplate, Flowable, Frame, HRFlowable, Image, PageBreak, PageTemplate,
    Paragraph, Spacer, Table, TableStyle,
)


def texto_seguro(valor):
    """Texto de banco pronto para entrar na marcacao do ReportLab.

    `Paragraph` nao recebe texto puro: recebe a mini-linguagem de marcacao
    do ReportLab (`<b>`, `<font>`, `<br/>`, `<img/>`). Todo valor daqui
    vinha por f-string, sem escape, e o efeito foi medido gerando PDF de
    verdade:

        entrada `Ana <x> Souza`                    -> no PDF: `Ana Souza`
        entrada `Ana <b>Paula</b> Souza`           -> sai em negrito
        entrada `<font color="white">SEGREDO</font>` -> sai invisivel

    Ou seja: o conteudo e **silenciosamente alterado** num documento que o
    medico assina em PAdES. Um `T < 38` digitado na receita perde tudo ate
    o proximo `>`; a via que a farmacia retem fica diferente do que foi
    escrito. Nao e so estetica -- e integridade de documento medico.

    Escapar resolve os dois lados: o que for digitado aparece literal, e a
    marcacao que este modulo escreve de proposito (o `<b>` dos rotulos, o
    `<br/>` das quebras) continua valendo, porque ela e concatenada
    **depois** do escape.
    """
    return escape('' if valor is None else str(valor))


def paragrafo_de_texto(valor, estilo):
    """Bloco de texto livre, com as quebras de linha preservadas.

    O `<br/>` entra **depois** do escape -- na ordem inversa ele seria
    escapado junto e o documento sairia com `&lt;br/&gt;` no lugar da
    quebra, que foi o primeiro jeito errado de arrumar isto.
    """
    return Paragraph(texto_seguro(valor).replace(chr(10), "<br/>"), estilo)

STYLES = getSampleStyleSheet()
TITLE_STYLE = ParagraphStyle('DocTitle', parent=STYLES['Title'], alignment=TA_CENTER, fontSize=14)
LABEL_STYLE = ParagraphStyle('Label', parent=STYLES['Normal'], fontName='Helvetica-Bold', fontSize=9)
BODY_STYLE = ParagraphStyle('Body', parent=STYLES['Normal'], fontSize=10, leading=14)
SMALL_STYLE = ParagraphStyle('Small', parent=STYLES['Normal'], fontSize=7.5, leading=10,
                             textColor=colors.HexColor('#555555'))
CLINIC_NAME_STYLE = ParagraphStyle('ClinicName', parent=STYLES['Normal'],
                                   fontName='Helvetica-Bold', fontSize=11, leading=14)
VIA_STYLE = ParagraphStyle('Via', parent=STYLES['Normal'], fontName='Helvetica-Bold',
                           fontSize=8.5, alignment=TA_RIGHT,
                           textColor=colors.HexColor('#444444'))

#: Lado do QR no papel. Grande o bastante para a câmera de um celular comum
#: ler de uma folha impressa em impressora doméstica, e pequeno o bastante
#: para não disputar espaço com a prescrição.
QR_SIZE = 26 * mm


def _physician_profile(document):
    return document.physician.user.physician_profile


def _clinic_profile(document):
    from tenancy.models import ClinicProfile

    return ClinicProfile.objects.filter(tenant_id=document.tenant_id).first()


def verification_url(document):
    """Endereço que o QR carrega.

    Só o código opaco, nunca nome, CPF ou conteúdo. Um QR impresso numa
    receita é lido por qualquer câmera, inclusive a de quem está atrás na
    fila da farmácia — o que ele revelar, revela para essa pessoa.
    """
    base = (settings.PUBLIC_BASE_URL or '').rstrip('/')
    return f'{base}/verificar/{document.validation_token}/'


def format_validation_code(token):
    """O código em grupos de quatro, para conferir de olho e digitar.

    A página de verificação aceita digitação porque QR falha: impressão
    borrada, folha amassada, celular sem câmera. Sem uma forma de digitar, o
    documento com QR ilegível deixa de ser verificável.
    """
    clean = (token or '').upper()[:16]
    return '-'.join(clean[i:i + 4] for i in range(0, len(clean), 4))


def _qr_flowable(document):
    """O QR — e ele só existe com assinatura digital.

    O QR leva à página que responde "esta receita saiu mesmo daquele
    consultório e não foi alterada?". Quem sustenta essa resposta é a
    assinatura, que cobre os bytes do arquivo. Num rascunho, ou num
    documento impresso para ser assinado à caneta, não há o que o QR
    prometa — e um QR impresso ali faria o balconista da farmácia conferir
    e receber "documento não emitido", ou pior, tratá-lo como conferido.

    Antes o QR saía em qualquer PDF: `validation_token` é atribuído já na
    criação do rascunho, e a única condição era ele existir.
    """
    if document.status != 'issued' or not document.validation_token:
        return None
    widget = qr.QrCodeWidget(verification_url(document), barLevel='M')
    bounds = widget.getBounds()
    width = bounds[2] - bounds[0]
    height = bounds[3] - bounds[1]
    drawing = Drawing(QR_SIZE, QR_SIZE, transform=[QR_SIZE / width, 0, 0, QR_SIZE / height, 0, 0])
    drawing.add(widget)
    return drawing


def _logo_flowable(clinic):
    """Logotipo da clínica, se houver e se o arquivo abrir.

    Falha em silêncio de propósito: arquivo perdido numa restauração de
    backup não pode impedir a emissão de uma receita. O documento sai com o
    cabeçalho em texto.
    """
    if clinic is None or not clinic.has_logo:
        return None
    try:
        from tenancy.branding import read_logo

        content = read_logo(clinic)
        if not content:
            return None
        image = Image(io.BytesIO(content))
        ratio = image.imageHeight / image.imageWidth if image.imageWidth else 1
        image.drawWidth = 3.2 * cm
        image.drawHeight = min(3.2 * cm * ratio, 2.0 * cm)
        if ratio:
            image.drawWidth = image.drawHeight / ratio
        return image
    except Exception:                                   # noqa: BLE001
        return None


def _letterhead(document, clinic):
    """Timbre: logotipo à esquerda, clínica e médico à direita.

    Numa tabela e não em parágrafos empilhados porque as duas colunas
    precisam ficar lado a lado com alturas diferentes — e porque sem
    logotipo a coluna simplesmente some, sem deixar buraco.
    """
    profile = _physician_profile(document)
    # Tudo aqui é digitado pela clínica ou pelo médico e entra como marcação
    # do ReportLab: sem escape, um `<b` sem fechar quebrava todo documento
    # daquele médico, e um `<img src=...>` fazia o servidor buscar a URL
    # (revisão de 2026-11-02, S4).
    rqe = f' — RQE {texto_seguro(profile.rqe)}' if profile.rqe else ''

    right = []
    if clinic is not None:
        from tenancy.unidades import do_documento

        tenant = document.tenant
        name = tenant.trade_name or tenant.legal_name
        right.append(Paragraph(texto_seguro(name), CLINIC_NAME_STYLE))
        # O lugar é o da unidade do documento (endereço, telefone, e-mail);
        # a marca é da clínica (logotipo, site). O bloco continua só para a
        # clínica que tem a identidade aberta — a que nunca a abriu sai sem
        # ele, como sempre saiu (`check_unidade_unica_igual`).
        lugar = do_documento(document)
        endereco = lugar.address_summary()
        if endereco:
            right.append(Paragraph(texto_seguro(endereco), SMALL_STYLE))
        contato = ' · '.join(p for p in [lugar.phone, lugar.email, clinic.website] if p)
        if contato:
            right.append(Paragraph(texto_seguro(contato), SMALL_STYLE))
        right.append(Spacer(1, 0.15 * cm))

    right.append(Paragraph(
        f'{texto_seguro(profile.professional_name)} — CRM {texto_seguro(profile.crm_number)}/'
        f'{texto_seguro(profile.crm_state)}{rqe}',
        LABEL_STYLE,
    ))
    contact_bits = [b for b in [profile.professional_address, profile.professional_phone,
                                profile.professional_email] if b]
    if contact_bits:
        right.append(Paragraph(texto_seguro(' | '.join(contact_bits)), SMALL_STYLE))

    logo = _logo_flowable(clinic)
    if logo is None:
        return right

    table = Table([[logo, right]], colWidths=[3.6 * cm, None])
    table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (0, 0), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    return [table]


def format_cpf(cpf):
    """CPF pontuado. Guardado só com dígitos, impresso como se lê.

    Num documento que a farmácia confere contra o RG do paciente, um número
    de onze dígitos corridos obriga a contar com o dedo.
    """
    digits = ''.join(c for c in (cpf or '') if c.isdigit())
    if len(digits) != 11:
        return cpf or ''
    return f'{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}'


def format_postal_code(code):
    digits = ''.join(c for c in (code or '') if c.isdigit())
    if len(digits) != 8:
        return code or ''
    return f'{digits[:5]}-{digits[5:]}'


def patient_address(patient):
    """Endereço do paciente em uma linha.

    Exigência do Receituário de Controle Especial (Portaria SVS/MS 344/98):
    sem endereço completo do paciente a farmácia não pode reter a receita, e
    ele volta ao consultório para pedir outra. Devolve texto explícito
    quando falta, em vez de linha vazia — a falta tem de ser visível para
    quem revisa antes de assinar.
    """
    street = ', '.join(p for p in [patient.street, patient.number] if p)
    if patient.complement:
        street = f'{street} — {patient.complement}' if street else patient.complement
    place = f'{patient.city}/{patient.state}' if patient.city and patient.state else (patient.city or '')
    parts = [street, patient.district, place, format_postal_code(patient.postal_code)]
    return ' — '.join(p for p in parts if p) or 'NÃO INFORMADO'


def _patient_block(document, include_address):
    patient = document.patient
    birth = patient.birth_date.strftime('%d/%m/%Y') if patient.birth_date else 'não informada'
    rows = [
        Paragraph(f'<b>Paciente:</b> {texto_seguro(patient.full_name)}', BODY_STYLE),
        Paragraph(f'<b>Nascimento:</b> {texto_seguro(birth)}', BODY_STYLE),
    ]
    if patient.record_number:
        # O número do prontuário sai no papel para o caminho de volta:
        # o paciente liga citando a receita, e a recepção acha a ficha
        # pelo número em vez de pelo nome, que pode ter homônimo.
        rows.append(Paragraph(f'<b>Prontuário:</b> {texto_seguro(patient.record_number)}', BODY_STYLE))
    if patient.cpf:
        rows.append(Paragraph(f'<b>CPF:</b> {texto_seguro(format_cpf(patient.cpf))}', BODY_STYLE))
    if include_address:
        rows.append(Paragraph(f'<b>Endereço:</b> {texto_seguro(patient_address(patient))}', BODY_STYLE))
    # A data do documento é a da **emissão** — e, no rascunho, a da criação.
    # É a data que a farmácia, o INSS e a operadora leem, e a que a receita
    # do SNCR já usava (`sncr/pdf_oficial.py`). Até 2026-11-02 vinha
    # primeiro a do atendimento: o documento emitido dias depois da consulta
    # — pela Conduta de um atendimento já finalizado, ou o pedido do portal —
    # saía datado do dia da consulta; em produção, 9 documentos assim, de 3 a
    # 15 dias antes. Os já emitidos ficam como foram: o PDF assinado não se
    # reescreve.
    #
    # `issued_at` é gravado **antes** de o PDF final ser gerado, nos dois
    # caminhos de emissão (`issuance.issue_on_paper` e `_sign_and_issue`).
    momento = document.issued_at or document.created_at
    # Na hora de Brasília, e não na do processo (UTC): entre 21h e meia-noite
    # o `strftime` direto imprimia o dia seguinte no documento (CLAUDE.md §1).
    rows.append(Paragraph(
        f'<b>Data do documento:</b> {timezone.localtime(momento).strftime("%d/%m/%Y")}',
        BODY_STYLE,
    ))
    doc_number = document.document_number or 'RASCUNHO — sem validade até a emissão'
    rows.append(Paragraph(f'<b>Número:</b> {texto_seguro(doc_number)} (versão {document.version})', BODY_STYLE))
    return rows


def _signature_footer(document):
    """Rodapé: assinatura, QR e código de verificação.

    O QR aponta para a página de verificação **deste** sistema, e não para
    um validador de assinatura genérico. São perguntas diferentes: o
    validador do ITI responde "esta assinatura é criptograficamente
    válida?", e quem está na farmácia precisa de "esta receita saiu mesmo
    daquele consultório e não foi alterada?". A página responde a segunda e
    aponta para a primeira.
    """
    issued = document.status == 'issued'
    no_papel = document.status == 'issued_on_paper'
    profile = _physician_profile(document)

    left = [
        Paragraph('_' * 42, BODY_STYLE),
        Paragraph(texto_seguro(profile.professional_name), LABEL_STYLE),
        Paragraph(f'CRM {texto_seguro(profile.crm_number)}/{texto_seguro(profile.crm_state)}', SMALL_STYLE),
    ]
    if issued:
        # Hora de Brasília: em UTC o carimbo saía três horas adiantado.
        assinado = (timezone.localtime(document.issued_at).strftime('%d/%m/%Y às %H:%M')
                    if document.issued_at else '')
        left.append(Spacer(1, 0.15 * cm))
        # "PAdES", sem "ICP-Brasil": a cadeia do certificado não é conferida
        # contra as raízes do ITI no envio (ver `sncr.pdf_oficial.registro_de_assinatura`).
        left.append(Paragraph(
            'Assinado digitalmente (PAdES)'
            + (f' em {assinado}.' if assinado else '.'),
            SMALL_STYLE,
        ))
        digest = (document.signature_metadata or {}).get('content_sha256', '')
        if digest:
            left.append(Paragraph(f'SHA-256: {digest[:32]}…', SMALL_STYLE))
    elif no_papel:
        # Nem tarja de rascunho nem declaração de assinatura digital: o
        # papel vale pela assinatura de próprio punho e pelo carimbo, e o
        # rodapé diz isso em vez de afirmar o que não houve.
        left.append(Spacer(1, 0.15 * cm))
        left.append(Paragraph(
            'Documento emitido para assinatura de próprio punho. '
            'Válido apenas com a assinatura e o carimbo do profissional.',
            SMALL_STYLE,
        ))
    else:
        left.append(Spacer(1, 0.15 * cm))
        left.append(Paragraph(
            'RASCUNHO SEM VALIDADE — só vale depois de revisado e assinado digitalmente.',
            ParagraphStyle('Warning', parent=SMALL_STYLE, textColor=colors.red),
        ))

    qr_drawing = _qr_flowable(document)
    if qr_drawing is None:
        return left

    right = [
        qr_drawing,
        Paragraph('Confira este documento em', SMALL_STYLE),
        Paragraph(f'<b>{verification_url(document)}</b>', SMALL_STYLE),
        Paragraph(f'Código: {format_validation_code(document.validation_token)}', SMALL_STYLE),
    ]
    table = Table([[left, right]], colWidths=[None, 4.6 * cm])
    table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    # Assinatura e QR numa tabela só, que `NoPeDaFolha` nunca parte: um
    # documento cuja assinatura se separou do código de verificação é um
    # documento que a farmácia devolve.
    return [table]


class NoPeDaFolha(Flowable):
    """Desenha o que recebe colado no pé da folha, e ocupa o que sobra.

    Cabeçalho no alto, corpo logo abaixo e **assinatura no rodapé**, como
    o receituário em papel: a folha inteira é usada, e quem confere o
    documento — o farmacêutico, o perito, o paciente — acha a assinatura,
    o QR e o quadro da farmácia sempre no mesmo lugar, seja a receita de
    uma linha ou o relatório de meia página. Antes o rodapé vinha logo
    depois do corpo, e uma receita curta deixava meia folha em branco
    **abaixo** da assinatura.

    Como funciona: na medição, ocupa todo o espaço que resta na página;
    no desenho, põe o conteúdo encostado no fim desse espaço. Se o corpo
    for longo e o conteúdo não couber no que sobrou, `split` devolve
    vazio e o ReportLab leva o bloco **inteiro** para a página seguinte,
    onde ele desce ao pé do mesmo jeito. Nunca se parte: assinatura, QR e
    o quadro do comprador/fornecedor ficam sempre juntos, na mesma folha.

    A posição não afeta a assinatura digital: o campo PAdES é invisível
    (`signing.sign_pdf` não desenha caixa), e a assinatura cobre o arquivo
    inteiro, não um retângulo da página.
    """

    #: Folga para o arredondamento do ReportLab, em pontos. Ocupar a
    #: altura disponível exata pode ser lido como "não coube" por fração
    #: de ponto, e o bloco iria para uma página nova sem precisar.
    _FOLGA = 1

    def __init__(self, flowables):
        super().__init__()
        self._itens = list(flowables)
        self._medidas = []
        self._altura_conteudo = 0

    def _medir(self, largura):
        self._medidas = []
        total = 0
        for indice, item in enumerate(self._itens):
            _, altura = item.wrap(largura, 10 ** 6)
            antes = item.getSpaceBefore() if indice else 0
            depois = item.getSpaceAfter() if indice < len(self._itens) - 1 else 0
            self._medidas.append((item, altura, antes, depois))
            total += antes + altura + depois
        self._altura_conteudo = total
        return total

    def wrap(self, availWidth, availHeight):
        self.width = availWidth
        conteudo = self._medir(availWidth)
        self.height = max(conteudo, availHeight - self._FOLGA)
        return self.width, self.height

    def split(self, availWidth, availHeight):
        # Não se parte: vai inteiro para a próxima página.
        return []

    def draw(self):
        y = self._altura_conteudo
        for item, altura, antes, depois in self._medidas:
            y -= antes + altura
            item.drawOn(self.canv, 0, y)
            y -= depois


# --------------------------------------------------- receituário de controle
#
# O quadro de identificação do comprador e do fornecedor, exigido pelo
# Anexo XVII da Portaria SVS/MS nº 344/1998 na Notificação de Receita e no
# Receituário de Controle Especial.
#
# Sai **em branco**, para ser preenchido à mão no balcão da farmácia. Não é
# o sistema que sabe quem vai comprar: o comprador pode ser o paciente, um
# familiar ou um cuidador, e quem confere o documento de identidade dele é
# o farmacêutico no ato da dispensação. Preencher com os dados do paciente
# afirmaria, num papel que fica retido, que foi ele quem comprou — o que
# nem sempre é verdade e não é o sistema que pode atestar.
#
# Vai nas **duas** vias. A 1ª fica retida na farmácia e é a que responde à
# fiscalização sanitária; a 2ª é a prova do paciente de que a compra
# ocorreu, e sem o quadro ela não registra nada sobre a dispensação.

CONTROL_BOX_LABEL = ParagraphStyle(
    'ControlBoxLabel', parent=STYLES['Normal'], fontName='Helvetica-Bold',
    fontSize=6.5, leading=8, textColor=colors.HexColor('#333333'),
)
CONTROL_FIELD = ParagraphStyle(
    'ControlField', parent=STYLES['Normal'], fontSize=7, leading=15,
    textColor=colors.HexColor('#111111'),
)

#: Rótulo que fica **acima** de uma área de preenchimento ("Assinatura do
#: farmacêutico:", "Carimbo..."). Entrelinha própria, menor que a de
#: `CONTROL_FIELD`: com a entrelinha de 15pt numa fileira de 0,42 cm
#: (~12pt), o texto vazava para cima e a linha da fileira anterior o
#: cortava ao meio -- defeito que existia e só ficou à vista quando o
#: quadro desceu para o pé da folha.
CONTROL_CAPTION = ParagraphStyle(
    'ControlCaption', parent=CONTROL_FIELD, leading=9,
)

#: Altura das linhas de preenchimento. Precisa caber letra de mão adulta:
#: uma linha de 8pt obriga quem escreve a espremer, e endereço espremido
#: em receita retida é endereço ilegível na fiscalização.
_WRITE_LINE = 0.72 * cm


def _control_identification_block():
    """Os dois quadros lado a lado, com as linhas de preenchimento.

    Numa tabela aninhada, e não em parágrafos com sublinhado: as duas
    colunas têm alturas iguais e bordas próprias, e é a borda que faz o
    balconista enxergar dois quadros em vez de um bloco de texto.
    """
    def campo(texto):
        return Paragraph(texto_seguro(texto), CONTROL_FIELD)

    def rotulo(texto):
        return Paragraph(texto_seguro(texto), CONTROL_CAPTION)

    comprador = Table(
        [
            [campo('Nome:'), ''],
            [campo('Ident.:'), campo('Órg. Emissor:')],
            [campo('End.:'), ''],
            [campo('Cidade:'), campo('UF:')],
            [campo('Telefone:'), ''],
        ],
        colWidths=[4.7 * cm, 3.1 * cm],
        rowHeights=[_WRITE_LINE] * 5,
    )
    comprador.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
        ('SPAN', (0, 0), (1, 0)),
        ('SPAN', (0, 2), (1, 2)),
        ('SPAN', (0, 4), (1, 4)),
        ('LINEBELOW', (0, 0), (-1, -1), 0.4, colors.HexColor('#999999')),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
    ]))

    # O lado do fornecedor tem menos campos e mais espaço por campo: a
    # assinatura do farmacêutico e o carimbo da farmácia ocupam área, e
    # espreme-los faz o carimbo cobrir a data.
    fornecedor = Table(
        [
            [rotulo('Assinatura do farmacêutico:')],
            [''],
            [campo('Data:  ____ / ____ / ________')],
            [rotulo('Carimbo da farmácia / drogaria:')],
            [''],
        ],
        colWidths=[7.8 * cm],
        rowHeights=[0.5 * cm, _WRITE_LINE, _WRITE_LINE, 0.5 * cm, _WRITE_LINE],
    )
    fornecedor.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
        ('LINEBELOW', (0, 1), (0, 1), 0.4, colors.HexColor('#999999')),
        ('LINEBELOW', (0, 2), (0, 2), 0.4, colors.HexColor('#999999')),
        ('LINEBELOW', (0, 4), (0, 4), 0.4, colors.HexColor('#999999')),
        ('LEFTPADDING', (0, 0), (-1, -1), 2),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
    ]))

    quadro = Table(
        [
            [Paragraph('IDENTIFICAÇÃO DO COMPRADOR', CONTROL_BOX_LABEL),
             Paragraph('IDENTIFICAÇÃO DO FORNECEDOR', CONTROL_BOX_LABEL)],
            [comprador, fornecedor],
        ],
        colWidths=[8.3 * cm, 8.3 * cm],
    )
    quadro.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOX', (0, 0), (0, -1), 0.6, colors.HexColor('#666666')),
        ('BOX', (1, 0), (1, -1), 0.6, colors.HexColor('#666666')),
        ('LINEBELOW', (0, 0), (-1, 0), 0.6, colors.HexColor('#666666')),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#f0f0f0')),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, 0), 3),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 3),
        ('TOPPADDING', (0, 1), (-1, 1), 2),
        ('BOTTOMPADDING', (0, 1), (-1, 1), 2),
    ]))
    # Inteiro, porque o quadro partido entre duas páginas deixa metade dos
    # campos numa folha que não é a que a farmácia retém -- quem garante é
    # `NoPeDaFolha`, que nunca se parte.
    return [quadro]


# ------------------------------------------------- cabeçalho e rodapé de página
#
# Pedido de 2026-10-20: **toda folha** com cabeçalho e rodapé. O timbre era
# parte do texto corrido — saía uma vez, no começo da via —, e o documento
# de duas folhas tinha o cabeçalho na primeira e o rodapé só na segunda. A
# folha 2 de um relatório, solta da 1, não dizia de quem era nem de quem
# tratava.
#
# Agora são três regiões fixas em cada folha:
#
# - **cabeçalho**, no alto: a via, o timbre (logotipo, clínica, médico) e a
#   linha. Desenhado pelo modelo de página no fim de cada folha
#   (`onPageEnd`), quando o marcador de via (`_MarcaVia`) daquela folha já
#   foi lido — por isso a 2ª via sai com "2ª via" desde a primeira folha;
# - **rodapé de página**, dentro da margem de baixo, que já existia em
#   branco: uma linha fina com o documento, o número, o paciente e "Página
#   N de M" contado **por via** (a farmácia retém a 1ª via; "página 3 de 4"
#   nela faria procurar uma folha que está com o paciente). Desenhado no fim
#   do arquivo (`_canvas_paginado`), que é quando se sabe quantas são;
# - **corpo**, no meio, entre os dois.
#
# A **assinatura** — com o QR e, no controle especial, o quadro da farmácia
# — continua só no pé da **última** folha de cada via (`NoPeDaFolha`):
# repetida em cada folha seria uma assinatura por página onde houve um ato
# só, e o quadro em branco duas vezes na mesma via confundiria o balcão.
# Pedido explícito, na mesma data: "a assinatura pode ser só na última
# página, mas todas devem ter cabeçalho e rodapé".
#
# A primeira folha fica como era: o cabeçalho ocupa o mesmo lugar no alto,
# e o rodapé de página mora na margem que já estava vazia.

#: Folga interna do quadro de texto do ReportLab (o padrão de `Frame`). O
#: timbre é desenhado com a mesma folga, para alinhar com o corpo.
_FOLGA_DO_QUADRO = 6

RODAPE_DE_PAGINA_STYLE = ParagraphStyle(
    'RodapeDePagina', parent=STYLES['Normal'], fontSize=7, leading=9,
    textColor=colors.HexColor('#666666'),
)


class _MarcaVia(Flowable):
    """Marcador sem tamanho: "daqui em diante, esta é a via N".

    O cabeçalho de cada folha precisa saber de que via ela é, e quem sabe é
    a história do documento, não o modelo de página.
    """

    def __init__(self, indice, rotulo):
        super().__init__()
        self.indice, self.rotulo = indice, rotulo
        self.width = self.height = 0

    def wrap(self, availWidth, availHeight):
        return 0, 0

    def draw(self):
        self.canv._nd_via = (self.indice, self.rotulo)


def _cabecalho_de_pagina(document, clinic, via_label):
    itens = []
    if via_label:
        itens.append(Paragraph(via_label, VIA_STYLE))
        itens.append(Spacer(1, 0.1 * cm))
    itens.extend(_letterhead(document, clinic))
    itens.append(Spacer(1, 0.3 * cm))
    itens.append(HRFlowable(width='100%', thickness=0.5))
    itens.append(Spacer(1, 0.3 * cm))
    return itens


def _altura(itens, largura):
    total = 0
    for indice, item in enumerate(itens):
        _, altura = item.wrap(largura, 10 ** 6)
        antes = item.getSpaceBefore() if indice else 0
        total += antes + altura + item.getSpaceAfter()
    return total


def _desenhar_de_cima(canvas, itens, x, topo, largura):
    y = topo
    for indice, item in enumerate(itens):
        _, altura = item.wrap(largura, 10 ** 6)
        y -= (item.getSpaceBefore() if indice else 0) + altura
        item.drawOn(canvas, x, y)
        y -= item.getSpaceAfter()


def _texto_do_rodape(document, title):
    numero = document.document_number or 'rascunho'
    paciente = document.patient.full_name if document.patient_id else ''
    partes = [f'{title} nº {numero}', paciente]
    return ' · '.join(texto_seguro(p) for p in partes if p)


def _canvas_paginado(texto_rodape, margem_esquerda, margem_direita):
    """Canvas que só escreve "Página N de M" quando já sabe o M.

    O ReportLab desenha folha por folha e não sabe, na primeira, quantas
    virão. Este canvas guarda cada folha em vez de fechá-la, e no fim
    escreve o rodapé de página em todas — a receita conhecida de paginação
    do ReportLab. A contagem é **por via**.
    """

    class _CanvasPaginado(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._folhas = []

        def showPage(self):
            self._folhas.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            vias = [estado.get('_nd_via', (0, ''))[0] for estado in self._folhas]
            for indice, estado in enumerate(self._folhas):
                self.__dict__.update(estado)
                via = vias[indice]
                self._rodape_de_pagina(vias[:indice + 1].count(via), vias.count(via))
                super().showPage()
            super().save()

        def _rodape_de_pagina(self, pagina, total):
            x0 = margem_esquerda
            x1 = self._pagesize[0] - margem_direita
            self.saveState()
            self.setStrokeColor(colors.HexColor('#bbbbbb'))
            self.setLineWidth(0.4)
            self.line(x0, 1.2 * cm, x1, 1.2 * cm)
            numero = f'Página {pagina} de {total}'
            self.setFont('Helvetica', 7)
            self.setFillColor(colors.HexColor('#666666'))
            self.drawRightString(x1, 0.8 * cm, numero)
            largura_numero = self.stringWidth(numero, 'Helvetica', 7)
            texto = Paragraph(texto_rodape, RODAPE_DE_PAGINA_STYLE)
            _, altura = texto.wrap(x1 - x0 - largura_numero - 0.6 * cm, 2 * cm)
            texto.drawOn(self, x0, 0.8 * cm + 7 - altura)
            self.restoreState()

    return _CanvasPaginado


def _one_copy(document, title, body_flowables, clinic, via_index=0, via_label='',
              include_address=False, control_identification=False):
    # O timbre não está aqui: é desenhado em toda folha pelo modelo de
    # página (ver o bloco acima). Aqui fica o que é desta via e corre.
    story = [_MarcaVia(via_index, via_label)]
    story.append(Paragraph(title, TITLE_STYLE))
    story.append(Spacer(1, 0.4 * cm))
    story.extend(_patient_block(document, include_address))
    story.append(Spacer(1, 0.5 * cm))
    story.extend(body_flowables)
    # Distância mínima entre o fim do corpo e o rodapé. O rodapé desce ao
    # pé da folha (`NoPeDaFolha`), então na receita curta a distância real
    # é a folha inteira; esta é a que vale quando o corpo quase a enche.
    story.append(Spacer(1, 0.8 * cm))
    rodape = [
        HRFlowable(width='100%', thickness=0.5),
        Spacer(1, 0.3 * cm),
        *_signature_footer(document),
    ]
    if control_identification:
        # Depois da assinatura, no pe da folha.
        #
        # Esta ordem ja foi a inversa, com o argumento de que a assinatura
        # de quem emite fecha o documento e nao deve ter campos em branco
        # embaixo. O argumento e razoavel e esta errado: o formulario do
        # Anexo XVII da Portaria SVS/MS 344/98 traz os dois quadros no
        # rodape, abaixo da assinatura do prescritor, e e la que o
        # balconista da farmacia aprendeu a procura-los. Uma receita que
        # os coloca no meio da folha obriga quem dispensa a caçar o campo
        # -- e o custo de contrariar um formulario que todo mundo conhece
        # e pago no balcao, nao aqui.
        rodape.append(Spacer(1, 0.7 * cm))
        rodape.extend(_control_identification_block())
    story.append(NoPeDaFolha(rodape))
    return story


def build_pdf(document, title, body_flowables, copies=(), include_address=False,
              control_identification=False):
    """Monta o PDF. `copies` são os rótulos das vias, quando há mais de uma.

    Uma via por página, e não duas metades na mesma folha: a farmácia retém
    a primeira e o paciente leva a segunda, e isso só funciona se cada uma
    for uma folha inteira com identificação e assinatura próprias.

    `body_flowables` é reconstruído por via — um `Flowable` do reportlab
    guarda estado de posicionamento depois de desenhado, e reaproveitar a
    mesma instância em duas páginas produz a segunda em branco. Por isso o
    parâmetro pode ser uma função que devolve a lista. Pelo mesmo motivo o
    cabeçalho é montado de novo em cada folha.
    """
    buf = io.BytesIO()
    margem_lateral, margem_alto, margem_baixo = 2 * cm, 1.6 * cm, 1.6 * cm
    largura_pagina, altura_pagina = A4
    clinic = _clinic_profile(document)
    labels = list(copies) or ['']

    largura_util = largura_pagina - 2 * margem_lateral - 2 * _FOLGA_DO_QUADRO
    # O cabeçalho tem a mesma altura em toda folha (o rótulo de via, quando
    # há, ocupa uma linha em todas): mede-se uma vez, e o corpo começa logo
    # abaixo dele.
    altura_cabecalho = _altura(_cabecalho_de_pagina(document, clinic, labels[0]), largura_util)
    topo_do_cabecalho = altura_pagina - margem_alto - _FOLGA_DO_QUADRO

    def desenhar_cabecalho(canvas, doc):
        _, rotulo = getattr(canvas, '_nd_via', (0, labels[0]))
        canvas.saveState()
        _desenhar_de_cima(
            canvas, _cabecalho_de_pagina(document, clinic, rotulo),
            margem_lateral + _FOLGA_DO_QUADRO, topo_do_cabecalho, largura_util,
        )
        canvas.restoreState()

    corpo = Frame(
        margem_lateral, margem_baixo,
        largura_pagina - 2 * margem_lateral,
        altura_pagina - margem_alto - margem_baixo - _FOLGA_DO_QUADRO - altura_cabecalho,
        topPadding=0, id='corpo',
    )
    doc = BaseDocTemplate(
        buf, pagesize=A4, topMargin=margem_alto, bottomMargin=margem_baixo,
        leftMargin=margem_lateral, rightMargin=margem_lateral,
        title=f'{title} — {document.document_number or "rascunho"}',
        author=_physician_profile(document).professional_name,
        pageTemplates=[PageTemplate(id='folha', frames=[corpo], onPageEnd=desenhar_cabecalho)],
    )

    def flowables_for_copy():
        return body_flowables() if callable(body_flowables) else list(body_flowables)

    story = []
    for index, label in enumerate(labels):
        if index:
            story.append(PageBreak())
        story.extend(_one_copy(
            document, title, flowables_for_copy(), clinic,
            via_index=index, via_label=label, include_address=include_address,
            control_identification=control_identification,
        ))

    doc.build(story, canvasmaker=_canvas_paginado(
        _texto_do_rodape(document, title), margem_lateral, margem_lateral,
    ))
    return buf.getvalue()
