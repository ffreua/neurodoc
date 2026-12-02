# MD-2026-12-01-01 — Desfazer o check-in, e as autorizações de contato ao marcar

**Data:** 2026-12-01. **Tipo:** mudança (pedido do titular). **Feito nos dois na mesma rodada** (PD-M-2026-12-01-01).

## Por quê

Caso real no NeuroDoc: uma paciente foi pré-cadastrada como primeira vez, mas já tinha ficha. A
secretária fez o check-in no pré-cadastro e o horário ficou preso. Depois da chegada o horário só
anda para "em atendimento" (`ALLOWED_TRANSITIONS`): cancelar e trocar o paciente eram recusados,
com a mensagem em códigos ("checked_in" → "cancelled"), porque a cobrança já tinha nascido com o
preço daquele paciente e daquele tipo.

E a recepção pediu para registrar, ao marcar, a autorização do paciente para WhatsApp e e-mail,
uma caixa para cada, para o paciente já ficar apto a receber as mensagens do consultório.

## O que mudou

- **Desfazer o check-in** (`scheduling.services.undo_check_in`, ação `desfazer-check-in`): no
  modal do horário e no balcão, com a pergunta antes. Volta a "Agendado" e **apaga** a cobrança
  da chegada. Ela não é cancelada porque `finance_receivable_appointment_uniq` também vale para
  a cobrança cancelada: o check-in seguinte a devolveria em vez de recalcular. Fica a trilha
  (`scheduling.appointment_check_in_undone`, `finance.receivable_deleted_by_check_in_undo`,
  com valor e situação e sem nome). **Recusa** quando há pagamento (e leva à cobrança, onde o
  pagamento se apaga), ajuste, repasse, arquivamento, nota fiscal, atendimento aberto no
  prontuário, ou guia TISS viva ou item de guia com a cobrança. **Não** entrou em
  `ALLOWED_TRANSITIONS`, porque abriria a volta pela ação `unconfirm`, que não apaga cobrança.
- Com check-in feito, o modal esconde **Trocar o paciente** e **Cancelar** (o servidor já os
  recusava) e mostra **Desfazer o check-in**. A recusa de transição passou a falar pelos rótulos,
  e diz o caminho quando o horário está com check-in.
- **Autorizações por canal no modal de marcar**: **WhatsApp**, **E-mail** e **SMS**, uma caixa
  para cada, no lugar da caixa única. No pré-cadastro, e-mail e SMS nascem marcados (o
  comportamento da caixa única) e o WhatsApp não (exige aceite expresso). O WhatsApp é gravado
  com data e procedência (`patients.contacts.evidencia_da_agenda`: agenda, dia e quem
  registrou). E-mail e SMS continuam conferidos no check-in, como sempre. Para o paciente já
  cadastrado, o modal busca o estado da ficha (`scheduling:paciente-autorizacoes`, JSON só com
  sim/não) e as caixas só valem para ele com `autorizacoes_carregadas` igual ao id dele
  (`patients.contacts.registrar_autorizacoes`, as regras da ficha: desmarcar o WhatsApp revoga e
  preserva a data do aceite; ligar e-mail ou SMS com o dado preenchido é a conferência).
  O contato de parente nunca é tocado. A trilha `patients.contact_consents_updated` registra só
  os sim/não. O modal antigo, sem `autorizacoes_v2`, segue pela caixa única.

## Diferenças entre os lados

Nenhuma no código. No NeuroDoc o WhatsApp pela Twilio está ligado na instalação e na clínica do
titular, e o aceite passa a valer na hora para o lembrete, o aviso de horário marcado e o
documento. No ProntDoc a chave da instalação está recolhida e nenhuma clínica configurou a
Twilio: as caixas registram o aceite para quando ligar.

## Verificação

Roteiros novos `check_desfazer_checkin` e `check_autorizacoes_na_agenda`; `check_precadastro`
atualizado para as três caixas; e os vizinhos (`check_agenda_balcao_e_mes`,
`check_cobranca_checkin`, `check_forma_de_cobranca`, `check_tipo_de_consulta`,
`check_whatsapp_twilio`, `check_idioma`, `check_csp`), nos dois.
