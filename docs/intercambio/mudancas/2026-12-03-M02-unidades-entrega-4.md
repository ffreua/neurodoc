# MD-2026-12-03-02 — Unidades, Entrega 4: endurecimento

**Data:** 2026-12-03. **Tipo:** mudança (pedido do titular). **Feito nos dois na mesma rodada** (PD-M-2026-12-03-02).
**Plano:** `docs/specs/2026-12-02-unidades.md`, "Entrega 4 — Endurecimento" (E4-1 a E4-4), escrito antes
do código. **Versão:** NeuroDoc 1.70, publicada junto com a Entrega 3.

## O que mudou

- **E4-1 — `NOT NULL`** em `Appointment`, `AvailabilityRule`, `MedicalDocument`, `Receivable` e
  `agenda_exames.Recurso`, numa migração por app que preenche antes com a principal (criando-a se
  faltar) e só então exige, com `SET CONSTRAINTS ALL IMMEDIATE` entre as duas coisas (sem ele, o
  `ALTER TABLE` recusa por "pending trigger events"). `blank=True`: o carimbo do `save()` preenche.
  Auditoria antes: nenhum escritor desses cinco fora do `save()`. `Encounter` (iClin por
  `bulk_create`), pausa, bloqueio, espera e prestador continuam anuláveis.
- **E4-2 — fim da escrita dupla:** os campos do lugar saíram do `Meta` do `ClinicProfileForm`
  (campos do formulário, vindos do modelo da unidade); a view grava o perfil e a principal numa
  transação, pela trilha da unidade. Saíram `espelhar_perfil`, `_espelhar_no_perfil` e o `save()`
  do perfil. As colunas do perfil ficam, sem escrita.
- **E4-3 — roteiros:** `check_mensagem_paciente`, `check_aviso_de_horario`, `check_g3`,
  `check_revisao_grupo1`, `check_unidade_unica_igual`, `check_unidades_fundacao` e
  `check_unidades_cadastro` montam ou conferem o lugar na unidade. Novo:
  `check_unidades_endurecimento`.
- **E4-4 — documentação:** `CODEBASE_MAP.md` (seção de unidades e "Onde mexer"), `GRAFO.md` (a
  unidade não é fronteira de acesso; a coluna obrigatória na lista de conferência), `CLAUDE.md`.
- **Roteiros consertados de passagem:** `check_desfazer_checkin` usava "hoje" para um horário que
  nasce minutos depois de agora (reprovava perto da meia-noite de Brasília); `check_agenda_exames`
  passa a dizer qual exceção escapou na corrida de duas reservas (uma reprovação em ~80, não
  repetida em 75 tentativas).

## Verificação

A migração aplicada sobre um banco com linhas sem unidade (preenchidas, coluna obrigatória);
`makemigrations --check`; o roteiro novo, os sete revistos e os vizinhos de agenda, check-in,
financeiro, documentos, TISS, exames, permissões, idioma e CSP, nos dois.
