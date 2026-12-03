"""O catálogo de escalas como a tela o mostra (`docs/specs/2026-12-03-escalas.md`).

Agrupado por subárea, na ordem de `AreaDaEscala`, com a última aplicação de
cada escala neste paciente ao lado: quem acompanha uma SARA quer ver o valor
da consulta anterior antes de pontuar a de hoje.
"""
from clinical.models import ExaminationFinding

from .models import AreaDaEscala


def catalogo_por_area(scales):
    """[(rótulo da subárea, código, [escalas])], na ordem das subáreas."""
    ordem = {codigo: posicao for posicao, codigo in enumerate(AreaDaEscala.values)}
    grupos = {}
    for escala in scales:
        grupos.setdefault(escala.area or AreaDaEscala.OUTRAS, []).append(escala)
    rotulos = dict(AreaDaEscala.choices)
    return [
        (rotulos.get(area, area), area, sorted(lista, key=lambda e: e.name.lower()))
        for area, lista in sorted(grupos.items(), key=lambda par: ordem.get(par[0], len(ordem)))
    ]


def historico_do_paciente(tenant_id, encounter):
    """{código da escala: achado} — a aplicação mais recente em outro atendimento.

    Uma consulta só, pela ordem do atendimento; a primeira de cada código é a
    mais recente. Lê o `value_json.scale`, e por isso inclui as escalas
    aplicadas pelo roteiro do exame.
    """
    achados = (
        ExaminationFinding.objects
        .filter(
            tenant_id=tenant_id, encounter__patient_id=encounter.patient_id,
            value_json__has_key='scale',
        )
        .exclude(encounter_id=encounter.id)
        .select_related('encounter')
        .order_by('-encounter__occurred_at')
    )
    historico = {}
    for achado in achados:
        codigo = str((achado.value_json or {}).get('scale') or '')
        if codigo and codigo not in historico:
            historico[codigo] = achado
    return historico
