# MD-2026-12-03-01 — Unidades, Entrega 3: financeiro, relatórios e TISS por unidade

**Data:** 2026-12-03. **Tipo:** mudança (pedido do titular). **Feito nos dois na mesma rodada** (PD-M-2026-12-03-01).
**Plano:** `docs/specs/2026-12-02-unidades.md`, "Entrega 3 — plano detalhado" (regras E3-1 a E3-6),
escrito antes do código. **Versão:** NeuroDoc 1.69. **Sem migração** — as colunas são da Entrega 1.

## O que mudou

- `tenancy/unidades.py::do_filtro`: a unidade pedida na URL por uma tela de números, desta clínica
  (a arquivada entra), sem tocar na sessão; vazio com uma unidade só.
- **Financeiro:** competência, caixa (pagamentos e estornos) e as duas planilhas pela unidade da
  cobrança; seletor ao lado do período; "Unidade" ao fim das planilhas só com duas ou mais; a unidade
  no detalhe da cobrança.
- **Indicadores:** cada número de dinheiro e de atendimento com `unidade=None`;
  `scheduling.estatisticas._por_tipo` ganhou `unidade_id` (padrão sem efeito). Carteira ativa e idade
  da clínica, e a tela diz isso.
- **Dashboard:** `Escopo.unidade` e `unidades`; a carteira de uma unidade é quem passou por ela; o
  mailing continua da clínica ou do médico (a contagem da tela tem de ser a do arquivo do worker).
- **Acervo:** a unidade de cada atendimento no JSON e no Markdown, com duas ou mais.
- **TISS:** a unidade no prestador (vazio = qualquer); `_credenciamento_para(..., unidade_id)` prefere
  o da unidade, depois o de qualquer, e **nunca** escolhe sozinho o de outra unidade (deixa a
  pendência); a guia sem horário como antes.
- **Agenda de exames:** a unidade no cadastro do equipamento, obrigatória com duas ou mais.
- **Roteiros consertados:** `check_mes_e_estatisticas` reprovava todo começo de mês (o "Vago" era
  procurado no mês corrente, que ainda não tinha dia vencido com grade); `check_indicadores_por_tipo`
  reprovava por acaso quando um id aleatório da página continha "777".

## Verificação

`check_unidades_relatorios` (novo), `check_unidade_unica_igual`, os quatro `check_unidades_*` e os
vizinhos de financeiro, relatórios, TISS e exames, nos dois.
