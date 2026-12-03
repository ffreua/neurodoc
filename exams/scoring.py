"""Pontuação de escalas funcionais.

Duas regras que a soma simples não cobre e que existem nas escalas reais:

- **itens em média.** A SARA avalia índex-nariz, diadococinesia e
  calcanhar-tornozelo nos dois lados e leva a **média** dos dois ao total,
  não a soma. Itens que compartilham `score_group` são tratados assim.
- **escala incompleta não vira escore.** Faltando item, o total é parcial e
  é isso que a tela diz; inventar o valor do item faltante seria fabricar
  medida clínica.
"""


def _numeric(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def band_for(scale, total):
    """Faixa de interpretação em que o total caiu, ou None."""
    if total is None:
        return None
    for band in scale.bands or []:
        low = band.get('min')
        high = band.get('max')
        if low is not None and total < low:
            continue
        if high is not None and total > high:
            continue
        return band.get('label') or None
    return None


def _unidade(item):
    """O que conta como um item na completude: o grupo de alternativas, ou ele."""
    return item.exclusive_group or item.code


def score(scale, items, values):
    """Calcula o resultado de uma escala.

    `values` mapeia código do item -> valor bruto (string ou número).
    Devolve o total, os subtotais por domínio, quantos itens foram
    preenchidos, se a escala está completa, a faixa de interpretação e o
    `principal` — o número que representa a escala no gráfico (o total, ou o
    item principal das escalas sem soma).

    Regras além da soma simples:

    - **item sem pontos** (`sem_pontos`) é registrado, mas não entra no
      total nem na completude (perguntas A e B da MIDAS);
    - **alternativas** (`exclusive_group`) contam como um item só: a
      ALSFRS-R tem o item 5a (sem gastrostomia) e o 5b (com gastrostomia), e
      somar os dois daria 52 numa escala de 48. Quem grava recusa os dois
      respondidos (`exams.recording`);
    - **domínios** (`domain`) dão subtotais, sem mudar o total;
    - **escala sem soma** (`calculo` perfil ou EDSS): não há total; o valor
      que a representa é o do `primary_item`.
    """
    from .models import CalculoDaEscala

    groups = {}
    group_domain = {}
    answered_units = set()
    for item in items:
        if item.sem_pontos:
            continue
        number = _numeric(values.get(item.code))
        if number is None:
            continue
        answered_units.add(_unidade(item))
        key = item.score_group or f'__{item.code}'
        groups.setdefault(key, []).append(number)
        if item.domain:
            group_domain[key] = item.domain

    def _arredonda(valor):
        valor = round(valor, 2)
        return int(valor) if valor == int(valor) else valor

    expected_units = {_unidade(item) for item in items if not item.sem_pontos}
    answered = len(answered_units)
    expected = len(expected_units)
    complete = expected > 0 and answered_units >= expected_units

    calculo = getattr(scale, 'calculo', CalculoDaEscala.SOMA) or CalculoDaEscala.SOMA
    total = None
    dominios = {}
    if calculo == CalculoDaEscala.SOMA and groups:
        medias = {key: sum(bucket) / len(bucket) for key, bucket in groups.items()}
        # Escalas com pontuação inteira não devem exibir 12.0; as que têm
        # item em média (SARA) legitimamente têm meio ponto.
        total = _arredonda(sum(medias.values()))
        for key, media in medias.items():
            if key in group_domain:
                dominios[group_domain[key]] = dominios.get(group_domain[key], 0) + media
        dominios = {codigo: _arredonda(valor) for codigo, valor in dominios.items()}

    principal = total
    if calculo != CalculoDaEscala.SOMA:
        principal = _numeric(values.get(getattr(scale, 'primary_item', '') or ''))
        if principal is not None:
            principal = _arredonda(principal)

    return {
        'total': total,
        'principal': principal,
        'dominios': dominios,
        'answered': answered,
        'expected': expected,
        'complete': complete,
        'band': band_for(scale, total) if complete and total is not None else None,
    }


def render_summary(scale, result, values):
    """Resultado em texto curto, para o `qualifier` do achado e para o grid.

    Sem o nome da escala: no grid ele já é o rótulo da linha, e repeti-lo
    deixava "Epworth | Epworth: 16/24".
    """
    if result['total'] is None:
        # Escala sem soma: o resumo é o item que a representa (o passo do
        # EDSS escolhido pelo médico; o subteste principal do perfil).
        principal = result.get('principal')
        if principal is None:
            return 'parcial' if values else ''
        codigo = getattr(scale, 'primary_item', '')
        rotulo = next((i.label for i in scale.items.all() if i.code == codigo), codigo)
        valor = str(principal).replace('.', ',')
        partes = [f'{rotulo}: {valor}']
        if not result['complete']:
            partes.append(f'parcial ({result["answered"]}/{result["expected"]} itens)')
        return ' — '.join(partes)[:255]
    head = str(result['total']).replace('.', ',') if isinstance(result['total'], float) else str(result['total'])
    if scale.max_score is not None:
        head += f'/{scale.max_score}'
    parts = [head]
    if not result['complete']:
        parts.append(f'parcial ({result["answered"]}/{result["expected"]} itens)')
    elif result['band']:
        parts.append(result['band'])
    return ' — '.join(parts)[:255]
