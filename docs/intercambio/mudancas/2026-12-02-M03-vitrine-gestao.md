# MD-2026-12-02-03 — A página de vendas como sistema de gestão

**Data:** 2026-12-02. **Tipo:** mudança (pedido do titular). **Feito nos dois na mesma rodada** (PD-M-2026-12-02-03).
**Versão:** a mesma da Entrega 2 das unidades (NeuroDoc 1.68), ainda não publicada.

## O que mudou

- **Posicionamento.** O NeuroDoc se apresenta como **sistema de gestão completo** de clínicas e
  consultórios, com prontuário eletrônico: herói, título e descrição de busca
  (`base/seo.py`), `applicationSubCategory` do JSON-LD, `llms.txt` e README.
- **O que vem em todos os planos** (`base/content.py::GESTAO`, oito itens): agenda de pacientes
  completa, prontuário, financeiro, documentos assinados, receita controlada no SNCR, portal,
  WhatsApp e e-mail, equipe e segurança. É a seção nova `#gestao`, a faixa acima dos cartões de
  plano, a pergunta "O que vem em todos os planos, inclusive no Gratuito?" do FAQ (montada da lista)
  e a seção "Em todos os planos" do `llms.txt`. Só entra o que nenhum plano corta no servidor
  (conferido: o financeiro, o portal e o Dashboard não dependem de plano).
- **Cartões de plano:** abrem com o selo "Gestão completa da agenda de pacientes"; ganharam a linha
  **Unidades**; "Agenda de exames" virou "Agenda de exames (equipamentos)" — era lida como a agenda
  de pacientes. As linhas de venda (`tenancy/plans.py::features`) listam só o que o plano
  acrescenta: o Básico anunciava honorários, repasse e portal, e o Completo os indicadores, que
  valem em todos os planos.
- **Página mais curta:** saíram o "antes e depois" e a grade de doze recursos (as páginas `/recursos/` continuam ligadas da seção da gestão); o bloco grande do manual virou faixa; a tabela dos períodos e o
  texto da IA e do SMS ficam recolhidos em `<details>` (abrem sem JavaScript, e o texto continua na
  página para os roteiros e a busca). Efeitos e cores do tema mantidos; CSS novo em
  `static/onboarding/landing.css` com `--nd-m`, que cada produto define.

## Verificação

`check_landing`, `check_seo`, `check_ajuda`, `check_boas_vindas`, `check_degustacao`,
`check_contratacao`, `check_pwa`, `check_csp`, `check_compressao`, `check_intercambio_prontdoc`,
`check_idioma`, `check_planos`, `check_unidades_cadastro`, `check_rotulos` e `check_mobile`, com
capturas no computador e no celular sem rolagem horizontal.

## No outro lado

Feito igual, com o que é de cada um: no NeuroDoc ficam os trunfos e as áreas da neurologia (agora em
botões); no ProntDoc, os tipos de atendimento, os destaques e as especialidades (agora em lista).
