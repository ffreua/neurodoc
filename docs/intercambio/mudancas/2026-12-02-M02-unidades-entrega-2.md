# MD-2026-12-02-02 — Unidades da clínica, Entrega 2: várias unidades de verdade

**Data:** 2026-12-02. **Tipo:** mudança (pedido do titular). **Feito nos dois na mesma rodada** (PD-M-2026-12-02-02).
**Plano:** `docs/specs/2026-12-02-unidades.md` (decisões D1–D8).

## O que mudou

- **Cadastro:** Organização → **Unidades** (`tenancy/unidades_views.py`): criar, editar, tornar
  principal, arquivar e reativar, com a trilha. Limite do plano (`max_unidades`: 1 no Gratuito e no
  Básico, **3 no Completo**, sem teto no Personalizado; `Tenant.unidade_limit_override` no console).
  CNPJ de filial só com a raiz da clínica, aceito com máscara. Arquivar recusa a principal e a
  unidade com horário futuro, grade vigente ou agenda de exame ativa, e solta a atuação nela.
- **Onde atua** (`tenancy.AtuacaoNaUnidade`, vazio = todas), em Equipe → Acesso de…. **Não
  restringe acesso** (D2): define a unidade atual de quem atua numa só e os médicos da agenda de
  cada unidade.
- **Unidade atual** (`tenancy.unidades.atual`, na sessão): seletor no cabeçalho só com duas ou
  mais, troca por POST; a troca de clínica a esquece.
- **Agenda:** `availability` filtra pela unidade o que é do lugar (regras, pausas, incluído e
  excluído) e mantém o que é do médico (reservas, férias); cada célula diz a unidade; a marcação
  grava a da célula (`unidade_da_celula`), o encaixe a atual, e remarcar troca o lugar. Publicar a
  grade numa unidade; "Substituir" só nela; a sobreposição com outra unidade é recusada dizendo
  qual. Semana, dia, mês e balcão com uma unidade ou todas. Feriados sugeridos pelas cidades das
  unidades em que o médico tem grade (o bloqueio continua do médico, confirmado um a um).
- **Papel e mensagens:** "Clínica — Unidade" (D6) no aviso, no lembrete, no WhatsApp e no
  Twilio; o atendimento e o documento sem horário na unidade atual; a LME com o CNES da unidade.
- **Vitrine e manual:** o Completo anuncia as três unidades, o FAQ responde quem tem mais de um
  endereço, e o artigo `unidades` no manual.
- Roteiros: `check_unidades_cadastro`, `check_unidades_agenda`, `check_unidades_papel`. Eles
  acharam e corrigiram dois defeitos da filial (CNPJ com máscara recusado; filial recusada como
  "cadastrada por CPF", porque o formulário validava sem a clínica).

## No outro lado

Mesma lógica nos dois; os roteiros novos são idênticos (o do papel escolhe o botão de texto livre
pela tabela de cada sistema, `clinical/estrutura.py::ABERTURAS`). Migração `tenancy` 0027 no
NeuroDoc, 0028 no ProntDoc.
