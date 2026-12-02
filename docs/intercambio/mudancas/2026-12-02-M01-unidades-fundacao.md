# MD-2026-12-02-01 — Unidades da clínica, Entrega 1: a fundação

**Data:** 2026-12-02. **Tipo:** mudança (pedido do titular). **Feito nos dois na mesma rodada** (PD-M-2026-12-02-01).
**Plano:** `docs/specs/2026-12-02-unidades.md` (aprovado pelo titular em 2026-12-02, decisões D1–D8).

## Por quê

Uma clínica (um CNPJ) pode atender em mais de um endereço, com agenda e profissionais próprios, e o
papel e as mensagens precisam dizer o endereço **daquela** unidade. É a revisão da DEC-16 ("um
cadastro por CNPJ"). A Entrega 1 é a fundação, **invisível**: nada novo na tela, e a clínica com
uma unidade vê o mesmo papel e as mesmas mensagens (`check_unidade_unica_igual`, escrito e rodado
sobre o código de antes).

## O que mudou

- **`tenancy.Unidade`** (nome, principal, ativa, o lugar com os **mesmos nomes de campo** do
  `ClinicProfile`, CNPJ da filial só com a raiz da clínica, CNES) e **`tenancy/unidades.py`**, a
  porta única do lugar (`principal`, `garantir_principal`, `espelhar_perfil`, `carimbar`,
  `do_horario`, `do_documento`). Uma principal por clínica pelo banco; principal não se arquiva.
- **Migração:** uma principal ("Principal") por clínica com o lugar **copiado** da identidade.
  Coluna `unidade` **anulável** com a chave composta `(tenant_id, unidade_id)` em horário, regra,
  pausa, bloqueio (só o horário incluído e o excluído; férias e feriado são do médico), lista de
  espera (nula = qualquer), atendimento, documento, cobrança, recurso de exame e prestador TISS
  (nulo = qualquer), preenchida pela cadeia (o atendimento pelo horário, o documento pelo
  atendimento, a cobrança pelo horário, atendimento ou recurso). Obrigatória só na Entrega 4.
- **Escrita dupla:** gravar a identidade copia o lugar para a principal (`ClinicProfile.save`), e o
  perfil continua sendo a fonte — voltar o código à versão anterior imprime o endereço certo.
- **Leitores pela unidade:** timbre do PDF (o bloco só para quem tem identidade aberta, como antes;
  logotipo e site da clínica), emitente do SNCR, aviso de horário, botão WhatsApp, aviso de
  retorno (pela unidade do atendimento de origem), declaração (pela unidade do horário) e o
  contato do portal (a principal).
- **Correções que valem para todos:** feriado estadual e municipal pela cidade da unidade
  (`publishing._practice_place` lia `Tenant.settings`, que nenhuma tela grava — nunca valia); grade
  que cruza outra vigente do mesmo médico recusada (`publishing.RegraSobreposta`, a tela mostra o
  caminho; antes, `day_grid` sumia com metade das células em silêncio); e **"Sem prazo (até eu
  mudar)"** em Configurar horários funcionando (o campo era obrigatório e recusava o vazio, que
  é essa opção).
- Roteiros: `check_unidade_unica_igual`, `check_unidades_fundacao`; `check_idioma` conhece a
  `RegraSobreposta`.

## No outro lado

O código tocado era o mesmo nos dois (só marca e textos divergiam); o patch foi aplicado arquivo a
arquivo. As migrações têm numeração própria (`tenancy` 0025–0026 no NeuroDoc, 0026–0027 no
ProntDoc; `clinical`, `documents` e `agenda_exames` também diferem).
