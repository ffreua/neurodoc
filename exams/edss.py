"""Sugestão do passo da EDSS a partir dos sistemas funcionais e da deambulação.

Fonte: Kurtzke JF. Neurology 1983;33:1444-52, pela redação do formulário da
National MS Society (que cita Kurtzke 1983 e o Minimal Record of Disability,
Haber & LaRocca, 1985). **Não** é o Neurostatus (© Kappos), que tem regras e
conversões próprias — por isso aqui não há conversão de Visual nem de
Intestino/Bexiga: o formulário de Kurtzke não a traz.

O que o formulário define, e esta função segue:

- os passos 1.0 a 4.5 são de quem anda sem restrição, e o passo é definido
  pelos sistemas funcionais (SF): 0 com todos 0; 1.0 com um SF grau 1; 1.5
  com mais de um grau 1; 2.0 um grau 2; 2.5 dois graus 2; 3.0 um grau 3 (os
  demais 0 ou 1) ou três ou quatro graus 2; 3.5 um grau 3 com um ou dois graus
  2, ou dois graus 3, ou cinco graus 2; 4.0 um grau 4 (demais 0 ou 1) ou
  combinações que excedem os passos anteriores, andando cerca de 500 m;
- o grau 1 do SF cerebral (só alteração do humor) **não conta** nos passos 0
  a 1.5 (nota "*Excludes cerebral function grade 1");
- de 4.5 em diante o passo é definido pela deambulação (cerca de 300 m, 200
  m, 100 m, apoio unilateral, apoio bilateral, cadeira de rodas, leito).

O que ela **não** faz, de propósito: comparar com o exame anterior (a nota 2
do formulário — a EDSS não muda um passo inteiro sem mudança de pelo menos um
grau num SF) e julgar "combinações de graus menores" fora das regras acima,
que o texto deixa ao examinador. O resultado é sempre uma **sugestão** com a
regra aplicada; o passo registrado é o que o médico escolhe.
"""

#: Sistemas funcionais: código do item, rótulo e grau máximo (formulário NMSS).
SISTEMAS = (
    ('sf_piramidal', 'Piramidal', 6),
    ('sf_cerebelar', 'Cerebelar', 5),
    ('sf_tronco', 'Tronco encefálico', 5),
    ('sf_sensitivo', 'Sensitivo', 6),
    ('sf_intestino_bexiga', 'Intestino e bexiga', 6),
    ('sf_visual', 'Visual', 6),
    ('sf_cerebral', 'Cerebral (mental)', 5),
)

#: Deambulação: valor do item -> passo definido por ela (None = anda sem
#: restrição, cerca de 500 m ou mais sem ajuda nem descanso; aí decidem os SF).
DEAMBULACAO = {
    0: None,
    1: 4.5,   # cerca de 300 m sem ajuda nem descanso
    2: 5.0,   # cerca de 200 m
    3: 5.5,   # cerca de 100 m
    4: 6.0,   # apoio intermitente ou unilateral constante para cerca de 100 m
    5: 6.5,   # apoio bilateral constante para cerca de 20 m
    6: 7.0,   # não anda além de 5 m mesmo com ajuda; cadeira de rodas, transfere-se só
    7: 7.5,   # poucos passos; cadeira de rodas, pode precisar de ajuda para transferir
    8: 8.0,   # restrito ao leito ou cadeira; muitas funções de autocuidado; usa os braços
    9: 8.5,   # restrito ao leito a maior parte do dia; algum uso dos braços
    10: 9.0,  # acamado, comunica-se e come
    11: 9.5,  # acamado, não se comunica com eficácia nem come/engole
    12: 10.0, # óbito por esclerose múltipla
}


def _numero(valor):
    try:
        return float(str(valor).replace(',', '.'))
    except (TypeError, ValueError):
        return None


def _passo_pelos_sistemas(graus):
    """Passo de 0 a 4.0 pelos SF, para quem anda sem restrição, e a regra usada."""
    contagem = {g: sum(1 for x in graus if x == g) for g in range(7)}
    maximo = max(graus) if graus else 0
    c2, c3 = contagem[2], contagem[3]
    if maximo == 0:
        return 0.0, 'todos os sistemas funcionais em grau 0'
    if maximo == 1:
        if contagem[1] == 1:
            return 1.0, 'um sistema funcional em grau 1'
        return 1.5, 'mais de um sistema funcional em grau 1'
    if maximo == 2:
        if c2 == 1:
            return 2.0, 'um sistema funcional em grau 2, os demais 0 ou 1'
        if c2 == 2:
            return 2.5, 'dois sistemas funcionais em grau 2, os demais 0 ou 1'
        if c2 in (3, 4):
            return 3.0, 'três ou quatro sistemas funcionais em grau 2, os demais 0 ou 1'
        if c2 == 5:
            return 3.5, 'cinco sistemas funcionais em grau 2, os demais 0 ou 1'
        return 4.0, 'combinação de graus menores que excede os passos anteriores'
    if maximo == 3:
        if c3 == 1 and c2 == 0:
            return 3.0, 'um sistema funcional em grau 3, os demais 0 ou 1'
        if c3 == 1 and c2 in (1, 2):
            return 3.5, 'um sistema funcional em grau 3 e um ou dois em grau 2'
        if c3 == 2 and c2 == 0:
            return 3.5, 'dois sistemas funcionais em grau 3, os demais 0 ou 1'
        return 4.0, 'combinação de graus menores que excede os passos anteriores'
    if maximo == 4 and contagem[4] == 1 and c2 == 0 and c3 == 0:
        return 4.0, 'um sistema funcional em grau 4, os demais 0 ou 1'
    return 4.0, 'graus altos com deambulação sem restrição (cerca de 500 m)'


def sugerir(values):
    """{'passo', 'regra', 'alertas'} a partir dos itens da escala, ou None.

    `values` é o mapa código do item -> valor, como `exams.scoring` recebe.
    Sem todos os SF e a deambulação não há sugestão: completar com zero seria
    inventar exame.
    """
    graus = []
    for codigo, _rotulo, _maximo in SISTEMAS:
        valor = _numero(values.get(codigo))
        if valor is None:
            return None
        graus.append(int(valor))
    deambulacao = _numero(values.get('deambulacao'))
    if deambulacao is None or int(deambulacao) not in DEAMBULACAO:
        return None
    deambulacao = int(deambulacao)

    # O grau 1 do SF cerebral (só alteração do humor) não conta (nota do formulário).
    cerebral = dict(zip([c for c, _r, _m in SISTEMAS], graus))['sf_cerebral']
    graus_contados = [g for g in graus]
    if cerebral == 1:
        graus_contados[[c for c, _r, _m in SISTEMAS].index('sf_cerebral')] = 0

    alertas = []
    passo_deambulacao = DEAMBULACAO[deambulacao]
    if passo_deambulacao is None:
        passo, regra = _passo_pelos_sistemas(graus_contados)
        regra = f'Anda sem restrição; {regra}.'
        if max(graus) >= 5:
            alertas.append(
                'Há sistema funcional em grau 5 ou mais com deambulação sem restrição: '
                'pelo formulário, um grau 5 costuma corresponder aos passos 5.0 ou 5.5. '
                'Confira a distância que o paciente anda.'
            )
    else:
        passo = passo_deambulacao
        regra = 'Definido pela deambulação (passos 4.5 a 10 são definidos pela marcha).'
        passo_sf, _ = _passo_pelos_sistemas(graus_contados)
        if passo < 5.0 and passo_sf > passo:
            alertas.append(
                'Os sistemas funcionais sugerem um passo maior que o da deambulação; '
                'confira os graus e a distância.'
            )
    return {'passo': passo, 'regra': regra, 'alertas': alertas}
