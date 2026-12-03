# MD-2026-12-03-04 — CNES e CNS no cadastro, puxados pela LME

**Data:** 2026-12-03. **Tipo:** mudança (pedido do titular). **Feito nos dois na mesma rodada**
(PD-M-2026-12-03-04). **Versão:** NeuroDoc 1.72 / ProntDoc 1.26.0.

## O que mudou

- **CNES na Identidade da clínica**, gravado na unidade principal — a fonte que a LME já lia
  desde as unidades. A clínica de uma unidade só não tinha onde preenchê-lo. Fora de
  `CAMPOS_DO_LUGAR` (a migração e a cópia do perfil usam essa lista; o perfil nunca teve CNES).
- **CNS do médico** em `PhysicianProfile.cns` (`accounts.0007`), no formulário do registro
  profissional (Equipe), com o dígito do DATASUS (`documents.lme.cns_valido`: 15 dígitos,
  começo 1, 2, 7, 8 ou 9, soma ponderada divisível por 11). A validação da própria LME
  continua só contando os dígitos, para nenhuma LME que já saía ser recusada.
- **A LME preenche** o CNS do cadastro antes da última LME do médico.
- **A primeira LME ensina o cadastro:** o CNS válido que o **próprio** médico salva vai ao
  registro dele quando vazio, sem nunca trocar o que já está lá — quem atende em mais de uma
  clínica não edita o registro pela Equipe e não teria onde guardá-lo. Trilha sem o número.
- Manual (`base/ajuda_lme.py`) e `check_lme` (devolve o CNS do médico de demonstração na
  limpeza). Roteiro novo: `check_lme_cadastro`.
