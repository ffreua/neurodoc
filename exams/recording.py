"""Gravação dos itens do roteiro como achados do atendimento.

Recebe o POST de um eixo inteiro e grava só o que foi preenchido: item
deixado em branco não cria linha, e por isso nunca aparece como normal.
Item que já tinha valor e foi esvaziado é apagado — é assim que o médico
desfaz um registro feito por engano.
"""
import math

from django.db import transaction

from clinical.models import ExaminationFinding, ExaminationState, Side

from .models import ExamInputType, ExamNode, ExamNodeType

SIDES_FOR_LATERAL = (Side.LEFT, Side.RIGHT)
VALID_STATES = {choice for choice, _ in ExaminationState.choices}


def field_name(node, side):
    """Nome do campo no formulário: `no__<caminho>__<lado>`."""
    return f'no__{node.path}__{side}'


def _sides(node):
    return SIDES_FOR_LATERAL if node.lateralized else (Side.NOT_APPLICABLE,)


def _extract(node, data, prefix):
    """Valor tipado de um nó a partir do POST, ou None quando em branco."""
    if node.node_type == ExamNodeType.SCALE:
        return extract_scale(node.scale, data, prefix)

    if node.input_type == ExamInputType.STATE:
        raw = (data.get(prefix) or '').strip()
        if raw not in VALID_STATES or raw == ExaminationState.NOT_ASSESSED:
            return None
        return {'value_json': {}, 'qualifier': '', 'numeric_value': None, 'state': raw}

    if node.input_type == ExamInputType.NUMBER:
        raw = (data.get(prefix) or '').strip()
        if not raw:
            return None
        try:
            number = float(raw.replace(',', '.'))
        except ValueError:
            return None
        # Finito e dentro da coluna (`numeric(6,2)`) (auditoria de
        # 2026-11-11): "nan" e "inf" passavam pelo `float` e o valor acima
        # de 9999,99 estourava no banco — erro 500 com o eixo meio gravado.
        if not math.isfinite(number) or abs(number) >= 10000:
            raise ValorInvalido(f'"{node.label}": o número precisa ficar entre -9999,99 e 9999,99.')
        return {
            'value_json': {'number': number, 'unit': node.unit},
            'qualifier': f'{raw}{" " + node.unit if node.unit else ""}'[:255],
            'numeric_value': number,
            'state': ExaminationState.NOT_ASSESSED,
        }

    if node.input_type == ExamInputType.BOOLEAN:
        raw = (data.get(prefix) or '').strip()
        if raw not in ('presente', 'ausente'):
            return None
        return {
            'value_json': {'boolean': raw == 'presente'},
            'qualifier': 'Presente' if raw == 'presente' else 'Ausente',
            'numeric_value': None,
            'state': ExaminationState.NOT_ASSESSED,
        }

    if node.input_type == ExamInputType.MULTICHOICE:
        chosen = [value for value in data.getlist(prefix) if value]
        if not chosen:
            return None
        return {
            'value_json': {'choices': chosen},
            'qualifier': ', '.join(chosen)[:255],
            'numeric_value': None,
            'state': ExaminationState.NOT_ASSESSED,
        }

    # choice e text
    raw = (data.get(prefix) or '').strip()
    if not raw:
        return None
    key = 'choice' if node.input_type == ExamInputType.CHOICE else 'text'
    return {
        'value_json': {key: raw},
        'qualifier': raw[:255],
        'numeric_value': None,
        'state': ExaminationState.NOT_ASSESSED,
    }


class ValorInvalido(ValueError):
    """O valor enviado não cabe no item; a mensagem é para a tela."""


def _e_opcao(item, raw):
    try:
        valor = float(str(raw).replace(',', '.'))
    except ValueError:
        return False
    validos = set()
    for opcao in item.options or []:
        try:
            validos.add(float(opcao.get('value')))
        except (TypeError, ValueError, AttributeError):
            continue
    return valor in validos


def _numero_do_item(item, raw):
    """Valor de um item numérico, dentro dos limites declarados, ou recusa."""
    try:
        numero = float(str(raw).replace(',', '.'))
    except ValueError:
        raise ValorInvalido(f'"{item.label}": informe um número.') from None
    if not math.isfinite(numero):
        raise ValorInvalido(f'"{item.label}": informe um número.')
    if item.min_value is not None and numero < float(item.min_value):
        raise ValorInvalido(f'"{item.label}": o mínimo é {item.min_value:g}.')
    if item.max_value is not None and numero > float(item.max_value):
        raise ValorInvalido(f'"{item.label}": o máximo é {item.max_value:g}.')
    return numero


def _rotulo_escolhido(item, raw):
    """O texto da opção escolhida, para o registro guardar o que a tela disse."""
    for opcao in item.options or []:
        try:
            if float(opcao.get('value')) == float(str(raw).replace(',', '.')):
                return str(opcao.get('label', raw))
        except (TypeError, ValueError, AttributeError):
            continue
    return str(raw)


def extract_scale(scale, data, prefix):
    """Lê os itens de uma escala do POST e pontua. None se nada foi marcado.

    A pontuação vem de `exams.scoring`, que trata itens em média (SARA),
    alternativas (ALSFRS-R 5a/5b), domínios e escalas sem soma, e marca a
    escala como parcial quando falta item — nunca completa o que não foi
    avaliado.

    O registro guarda a **versão** da escala e o **texto de cada opção
    escolhida** (`rotulos`): corrigir a escala depois não muda o que este
    atendimento diz (`docs/specs/2026-12-03-escalas.md`).
    """
    from .scoring import render_summary, score

    items = list(scale.items.all())
    values = {}
    rotulos = {}
    for item in items:
        raw = (data.get(f'{prefix}__{item.code}') or '').strip()
        if raw == '':
            continue
        if item.kind == 'numero':
            numero = _numero_do_item(item, raw)
            values[item.code] = str(int(numero) if numero == int(numero) else numero)
            continue
        # Só a pontuação que o item oferece (auditoria de 2026-11-11). Um
        # "40" num item de 0 a 3 virava "40/24" e entrava no gráfico de
        # evolução e no que vai à IA; "nan" e "inf" derrubavam a tela.
        if not _e_opcao(item, raw):
            raise ValorInvalido(f'"{item.label}": valor fora das opções da escala {scale.name}.')
        values[item.code] = raw
        rotulos[item.code] = _rotulo_escolhido(item, raw)
    if not values:
        return None

    alternativas = {}
    for item in items:
        if item.exclusive_group and item.code in values:
            alternativas.setdefault(item.exclusive_group, []).append(item.label)
    for nomes in alternativas.values():
        if len(nomes) > 1:
            raise ValorInvalido('Responda só uma das alternativas: ' + ' ou '.join(f'"{n}"' for n in nomes) + '.')

    result = score(scale, items, values)
    dados = {
        'scale': scale.code,
        'versao': scale.version,
        'scores': values,
        'rotulos': rotulos,
        'total': result['total'],
        'dominios': result['dominios'],
        'complete': result['complete'],
        'band': result['band'],
        'answered': result['answered'],
        'expected': result['expected'],
    }
    if scale.calculo == 'edss':
        from .edss import sugerir

        dados['sugestao'] = sugerir(values)
    return {
        'value_json': dados,
        'qualifier': render_summary(scale, result, values),
        'numeric_value': result['principal'],
        'state': ExaminationState.NOT_ASSESSED,
    }


@transaction.atomic
def save_axis(context, encounter, template, axis, data):
    """Grava um eixo inteiro do roteiro. Devolve (gravados, removidos)."""
    nodes = list(
        ExamNode.objects
        .filter(template=template, axis=axis, active=True)
        .exclude(node_type=ExamNodeType.GROUP)
        .select_related('scale')
        .prefetch_related('scale__items')
    )
    saved = 0
    removed = 0
    for node in nodes:
        for side in _sides(node):
            prefix = field_name(node, side)
            note = (data.get(f'{prefix}__nota') or '').strip()
            payload = _extract(node, data, prefix)

            if payload is None and not note:
                deleted, _ = ExaminationFinding.objects.filter(
                    tenant_id=context.tenant_id, encounter=encounter,
                    item_code=node.path, side=side,
                ).delete()
                removed += deleted
                continue

            payload = payload or {
                'value_json': {}, 'qualifier': '', 'numeric_value': None,
                'state': ExaminationState.NOT_ASSESSED,
            }
            ExaminationFinding.objects.update_or_create(
                tenant_id=context.tenant_id, encounter=encounter,
                item_code=node.path, side=side, body_site='',
                defaults={
                    'domain': node.axis,
                    'template_node': node,
                    'template_version': template.version,
                    'note': note[:2000],
                    'schema_version': str(template.version),
                    **payload,
                },
            )
            saved += 1
    return saved, removed


def state_items_under(template, path):
    """Itens do tipo estado sob um nó, incluindo o próprio.

    Só item de estado pode ser "normal": um item de escolha ("Padrão da
    resposta motora") não tem normalidade definida, e um item numérico
    (força em MRC) só teria se o sistema inventasse a medida — que é
    exatamente o que um prontuário não pode fazer.
    """
    from django.db.models import Q

    return ExamNode.objects.filter(
        template=template, active=True,
        node_type=ExamNodeType.ITEM, input_type=ExamInputType.STATE,
    ).filter(Q(path=path) | Q(path__startswith=f'{path}.'))


@transaction.atomic
def mark_group_normal(context, encounter, template, path):
    """Marca como normal os itens de estado de um grupo. Ação deliberada.

    Regras que tornam isso seguro num prontuário (PRD 11.1):

    - **nunca sobrescreve registro manual.** Item que o médico já preencheu
      fica como está e entra na contagem de ignorados; só é marcado o que
      estava em branco ou o que já viera desta mesma ação em bloco;
    - **só item de estado** — ver `state_items_under`;
    - **fica marcado como ação em bloco** (`value_json['bulk']`), o que
      permite desfazer exatamente o que foi criado assim, sem tocar no que
      foi digitado à mão.

    Devolve (marcados, ignorados).
    """
    nodes = list(state_items_under(template, path))
    existing = {
        (finding.item_code, finding.side): finding
        for finding in ExaminationFinding.objects.filter(
            tenant_id=context.tenant_id, encounter=encounter,
            item_code__in=[node.path for node in nodes],
        )
    }
    marked = 0
    skipped = 0
    for node in nodes:
        for side in _sides(node):
            current = existing.get((node.path, side))
            if current is not None and not current.value_json.get('bulk'):
                skipped += 1
                continue
            ExaminationFinding.objects.update_or_create(
                tenant_id=context.tenant_id, encounter=encounter,
                item_code=node.path, side=side, body_site='',
                defaults={
                    'domain': node.axis,
                    'template_node': node,
                    'template_version': template.version,
                    'state': ExaminationState.NORMAL,
                    'numeric_value': None,
                    'qualifier': '',
                    'note': current.note if current is not None else '',
                    'value_json': {'bulk': True},
                    'schema_version': str(template.version),
                },
            )
            marked += 1
    return marked, skipped


@transaction.atomic
def undo_group_normal(context, encounter, template, path):
    """Desfaz a marcação em bloco de um grupo, antes da finalização.

    Remove apenas o que foi criado pela ação em bloco e continua sem
    observação escrita — o que o médico ajustou ou comentou depois
    permanece.
    """
    paths = [node.path for node in state_items_under(template, path)]
    removed = 0
    for finding in ExaminationFinding.objects.filter(
        tenant_id=context.tenant_id, encounter=encounter, item_code__in=paths,
        state=ExaminationState.NORMAL,
    ):
        if finding.value_json.get('bulk') and not finding.note:
            finding.delete()
            removed += 1
    return removed


SCALE_ITEM_PREFIX = 'escala'


def scale_item_code(scale):
    return f'{SCALE_ITEM_PREFIX}.{scale.code}'


@transaction.atomic
def record_scale(context, encounter, scale, data):
    """Aplica uma escala ao atendimento, fora da árvore do roteiro.

    Nem toda escala pertence a um ponto do exame: Barthel, Epworth e
    Pfeffer descrevem o paciente como um todo, e a MG-ADL é respondida por
    ele. Elas entram como achado próprio, no eixo "escalas funcionais".

    Enviar a escala sem nenhum item marcado remove o registro — é como se
    desfaz uma escala aplicada por engano.
    """
    from clinical.models import ExaminationDomain

    prefix = f'escala__{scale.code}'
    payload = extract_scale(scale, data, prefix)
    item_code = scale_item_code(scale)
    note = (data.get(f'{prefix}__nota') or '').strip()

    if payload is None and not note:
        deleted, _ = ExaminationFinding.objects.filter(
            tenant_id=context.tenant_id, encounter=encounter, item_code=item_code,
        ).delete()
        return None, deleted

    payload = payload or {
        'value_json': {}, 'qualifier': '', 'numeric_value': None,
        'state': ExaminationState.NOT_ASSESSED,
    }
    # O nome viaja junto com o achado para que o registro continue legível
    # mesmo se a escala for desativada no cadastro depois.
    payload['value_json'] = {**payload['value_json'], 'name': scale.name}

    finding, _ = ExaminationFinding.objects.update_or_create(
        tenant_id=context.tenant_id, encounter=encounter,
        item_code=item_code, side=Side.NOT_APPLICABLE, body_site='',
        defaults={
            'domain': ExaminationDomain.AXIS_SCALES,
            'template_node': None,
            'template_version': None,
            'note': note[:2000],
            **payload,
        },
    )
    return finding, 0
