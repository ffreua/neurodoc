# NeuroDoc — mapa do sistema

> **Intercâmbio com o ProntDoc: `docs/intercambio/`.** O ProntDoc nasceu
> deste código (1.46, `02c7e483`) e os dois continuam parecidos: todo achado
> e toda mudança de um lado é registrado lá, e o outro avalia e registra a
> conclusão em `avaliacoes/`. Antes de mexer em algo, veja se o ProntDoc já
> achou o mesmo (`INDICE.md`). Este repositório é público: achado de
> segurança só entra depois de corrigido nos dois. Protocolo no `README.md`
> da pasta.
>
> **Rodada de 2026-11-17, feita numa sessão só com os dois repositórios**
> (guia da pasta raiz: `../CLAUDE.md`). Vale nos dois sistemas:
>
> - **Segurança** (achados de @meirakalile-ship-it): o admin lista e não
>   abre registro com conteúdo clínico (`base.admin.SemConteudoClinicoAdmin`);
>   revogar o certificado apaga o PFX cifrado e a chave embrulhada
>   (`documents.credentials.descartar_material`, e o comando
>   `descartar_certificados_revogados` para os antigos); sessão de assinatura
>   de no máximo 4 h; o documento diz "certificado digital", não
>   "ICP-Brasil" (a cadeia não é conferida no envio); código de recuperação
>   com limite (`mfa.MAX_RECUPERACAO`); `rotate_secrets_master_key
>   --old-key-stdin`; `.env.example` com segundo fator exigido e CSP aplicada
>   (o local continua relaxado por `ops/local_compose.py`); trilha recusa
>   `TRUNCATE`; motivo da retificação e da recusa da IA ficam no registro
>   (`motivo_retificacao`, `motivo_recusa`), não na trilha.
> - **IA por tarefa:** `InstallationSettings.ai_model_pesado` (console) atende
>   apoio diagnóstico (prazo 150 s) e relatório; chat e resumo no principal
>   (`ai.services.TAREFAS_PESADAS`).
> - **Parcelamento sem juros** no cartão (12x anual, 6x semestral,
>   trimestral à vista), conforme a redação do contrato
>   (`tenancy.plans.parcelas_no_cartao`, `CONTRATO_COM_PARCELAMENTO`).
> - **TISS liberado ao contratar** um plano com TISS, inclusive na conversão
>   da degustação, com trilha (`tenancy.services.liberar_tiss_pelo_plano`).
> - Roteiro: `checks/check_revisao_2026_11_17.py`.
> - **Só no NeuroDoc:** o parcelamento veio com o **contrato 2.3** (aprovado
>   pela Dra. Karina e publicado em 2026-11-17; quem aceitou a 2.2 continua nela).
>   O TISS automático é a adoção da mudança PD-M01 do ProntDoc.

Prontuário eletrônico e gestão para consultório de **neurologia e
neurocirurgia**, multi-inquilino (uma instalação, várias clínicas). Django
monolítico modular, SSR com Django Templates, PostgreSQL como fonte de
verdade clínica, Celery para trabalho pesado.

Este arquivo é o mapa. O detalhe de cada decisão está em `PRD.md` (a
especificação, ~360 KB) e em `docs/` (homologação por sprint, publicada em
`/technical-docs/`).

---

## 1. Convenções do repositório (leia antes de editar)

- **Idioma:** o produto, os comentários novos e as mensagens de commit são
  em **português**. Código mais antigo tem comentários em inglês; não
  traduza em massa.

  **Isso inclui mensagem de erro**, que é justamente a que escapa: ela só
  aparece no caminho que deu errado, e esse é o caminho que ninguém
  exercita ao escrever a tela. Dezenove mensagens atravessaram até
  produção assim — a do bloqueio de login ("Too many attempts") foi
  encontrada pelo próprio médico. `check_idioma.py` varre `messages.*`,
  `ValidationError`, `label=`, `help_text=` e as exceções que as views
  mostram com `str(exc)`. Exceção que só quem opera o servidor lê pode
  ficar em inglês.
- **Comentário explica *por quê*, nunca *o quê*.** O estilo da casa é um
  bloco no topo do módulo/atributo dizendo qual erro aquela escolha
  impede, com a alternativa recusada e o motivo. Veja `tenancy/plans.py`,
  `tenancy/permissions.py` ou `core/settings.py` — imite isso.
- **Não há suíte de testes automatizados** (DEC-20). O substituto são os
  *roteiros de verificação* em `checks/` (ver §7) e os documentos de
  homologação em `docs/homologation/`. Ao mudar comportamento, rode o
  roteiro correspondente e atualize o documento.
- **Números do negócio moram em código, não no banco.** Planos, limites e
  preços estão em `tenancy/plans.py` justamente para que mudá-los seja um
  commit com autor e data — e nunca escritos à mão num template.
- `None` significa **ilimitado** em todo `tenancy/plans.py`. Nunca use um
  número grande.
- **O nome de pessoa tem uma forma só.** `patients.naming.normalizar_nome`
  — caixa alta, sem espaço sobrando — e ela é **gravada**, no `clean()` e
  no `save()` do `Patient`. Quem criar paciente por caminho novo não
  precisa lembrar; quem copiar o nome para outro lugar (o contato do
  próprio paciente, por exemplo) deve copiar **da ficha**, nunca do texto
  digitado.
- **Nunca pergunte a data ao relógio do processo.** O contêiner roda em
  `Etc/UTC` e o produto em `America/Sao_Paulo`: entre 21h e meia-noite o
  UTC já está no dia seguinte, e `timezone.now().date()`, `date.today()` e
  `datetime.now()` respondem **amanhã** por três horas, toda noite. Use
  `django.utils.timezone.localdate()` e `localtime()`. `check_fuso.py`
  varre o repositório e reprova quem esquecer — a verificação é estrutural
  porque o defeito só aparece em três horas do dia, e um roteiro
  comparativo passaria nas outras vinte e uma.

## 2. Topologia

```
Navegador → Cloudflare (proxy) → Traefik (TLS) → Django ASGI (app) → PostgreSQL
                                   ↓
                              RabbitMQ → Celery worker → PostgreSQL
                                              ↓         ↘ IA / SMTP / SMSDEV
                                           Redis  → SSE de volta ao app
```

Sete serviços permanentes: `app`, `celery_worker`, `celery_beat`, `db`,
`rabbitmq`, `redis`, `traefik` (+ `mailpit` só no ambiente local).

**Na frente de tudo, a Cloudflare** (proxy, SSL *Full (strict)*, desde
2026-10-19): as portas 80 e 443 da origem só aceitam as faixas dela
(`ops/cloudflare_firewall.sh`, reaplicado por `neurodoc-cloudflare-fw.timer`
na cadeia `DOCKER-USER` — o `ufw` não vale para porta publicada pelo
Docker), e o certificado da origem é do Let's Encrypt pelo desafio **DNS-01**
na API da Cloudflare, não HTTP-01. `TRUSTED_PROXIES` traz as faixas dela,
para o IP do visitante sair do cabeçalho certo.

**Regra de rede que explica muito código:** e-mail, SMS, IA, o espelho da
TUSS, a lista de e-mail descartável e o checkout da Asaas saem sempre por **tarefa Celery**, nunca de dentro da requisição. O
worker está em `neurodoc_v1_egress`, tem a chave de SMTP (só a ele o
segredo é entregue) e pode tentar de novo quando o provedor falha; uma
requisição web não pode nada disso — ela espera o timeout com o usuário
olhando. Ver `communications/mail_backend.py` e o comentário de
`EMAIL_BACKEND` em `core/settings.py`.

**E a regra tem um segundo dente, que é o que de fato a faz valer: o
`app` não recebe os secrets de egresso.** Não há `SMSDEV_API_KEY` nem
chave de provedor de IA no processo que atende o navegador. Então uma
entrega escrita dentro da requisição não fica lenta — ela **não
funciona**, e só para quem depende da chave da instalação. Foi assim em
2026-10-06: a confirmação de horário saía da requisição, a clínica com
chave própria funcionava (a dela fica cifrada no banco) e a clínica sem
chave não recebeu um SMS sequer, registrado como "sem contato
cadastrado". `check_provedor_e_sms.py` varre os `views.py` proibindo
`send_sms`, `send_appointment_confirmation` e `deliver_document` — lista
escrita à mão envelhece, e foi por ela envelhecer que a confirmação
ficou para trás quando a entrega de documento foi corrigida.

**O que este parágrafo dizia e não era verdade** (corrigido em
2026-10-02): que o processo `app` *não tem saída para a internet*. Ele
tem. `neurodoc_v1_internal` é `internal: true`, mas o `app` está também em
`traefik_public`, que **não** é — e o Traefik precisa de saída para o
ACME do Let's Encrypt. Basta uma rede sem `internal` para o contêiner
ganhar rota default, então o isolamento que o desenho pretendia nunca
existiu.

Isso importa por dois motivos, e o segundo é o que custa caro: perde-se a
defesa em profundidade (execução arbitrária no `app` conseguiria
exfiltrar), e **o documento induz a erro de diagnóstico** — nesta sessão,
um defeito de entrega foi atribuído a "timeout por falta de egresso"
quando a causa era outra. Fechar o furo é separar o Traefik do `app` em
duas redes (Traefik ↔ internet para o ACME, Traefik ↔ app interna);
trabalho aberto, com o risco de mexer na rede de produção. Até lá, o que
vale é o parágrafo acima: a regra de pôr trabalho externo no worker
continua certa, pelas razões certas.

## 3. Multi-inquilino e autorização

Três camadas, e vale conhecer as três antes de mexer em qualquer view:

1. **`tenancy/middleware.py` (`TenantMiddleware`)** — atua só em `/app/`.
   Resolve a organização da sessão, monta `request.access_context` e
   devolve 404 para quem não tem vínculo. Também aplica o estado comercial
   da clínica: `SUSPENDED` congela (lê, não escreve — bloqueio por verbo
   HTTP, num lugar só), `CLOSED` fecha com tela explicativa.
2. **`tenancy/context.py` (`AccessContext`)** — dataclass imutável por
   requisição com `user_id`, `tenant_id`, `membership_id`, papéis e
   **capacidades**. Reconstruído do banco a cada requisição, de propósito:
   vínculo revogado para de autorizar imediatamente.
3. **`tenancy/permissions.py`** — a matriz do PRD §4 em código. As views e
   os templates perguntam `ctx.can(Capability.READ_CLINICAL)`, **nunca**
   `'doctor' in roles`. Papéis: `owner`, `doctor`, `secretary`, `manager`.

No banco, o isolamento é reforçado por **chave estrangeira composta**:
todo `TenantModel` carrega `UNIQUE(tenant_id, id)` — isso vale para todos
— e os filhos referenciam `(tenant_id, fk)`, de modo que a linha não
consegue apontar para objeto de outro inquilino nem por bug de aplicação.
Ver `base/db.py::composite_tenant_foreign_key`.

**A restrição composta está aplicada em `clinical` e `teamchat`**
(`clinical/migrations/0009_*`, `teamchat/migrations/0001_*`), e não nos
demais apps. Até 2026-09-19 só o `teamchat` a tinha, e este parágrafo
dizia que todos a tinham — o `UNIQUE(tenant_id, id)` estava em toda parte
e a chave que ele habilita, em lugar nenhum. Estender a `patients`,
`documents`, `scheduling`, `finance` e `communications` é trabalho aberto;
até lá, o que separa as clínicas nesses apps é o filtro por inquilino em
cada consulta, sem a rede embaixo.

**O isolamento vale também para o cache do navegador.** Um endereço de
`/app/` que serve conteúdo do inquilino **da sessão** não pode responder
com `Cache-Control: max-age` fixo: o cache indexa por URL e por `Vary`, e
trocar de organização não troca nem a URL nem o cookie — `switch_tenant`
escreve `tenant_id` na mesma sessão. Em 2026-10-05 isso apareceu em uso
real: a secretária que atende em duas clínicas trocava de organização e
seguia vendo o logotipo da anterior por cinco minutos. O servidor sempre
mandou a imagem certa; o navegador é que não perguntava. A regra, em uma
frase: **prazo fixo só quando a própria URL diz o que ela devolve** —
a foto do paciente pode, porque carrega o id na rota; o logotipo não
podia, e hoje responde `private, no-cache` com `ETag` que carrega o
inquilino (`tenancy/branding.py::logo_etag`). `check_logotipo.py` varre o
código atrás de `max-age` novo e cobra a justificativa; o caso está em
`docs/homologation/logotipo-por-organizacao.md`.

**Rotas fora de `/app/` são públicas ou de instalação, de propósito:**
`/` (vendas), `/accounts/`, `/verificar/` (QR do documento, aberto na
farmácia), `/solicitacoes/` (portal do paciente, sem conta), `/d/`
(entrega por link opaco), `/descadastrar/`, `/instalacao/` (console do
superadministrador — fora de `/app/` porque quem opera o servidor não tem
vínculo com clínica nenhuma), `/admin/` e `/technical-docs/` (MFA).

## 4. Apps de domínio

| App | O que guarda / faz |
| --- | --- |
| `core` | settings, urls, asgi, celery |
| `base` | primitivas compartilhadas (`TenantModel`, cripto, logging com redação, widgets), **página de vendas** (`base/views.py::LandingView`), textos de venda (`base/content.py` — inclusive o perfil do **Instagram**, `INSTAGRAM`, lido pela faixa da vitrine, pelo rodapé público, pelo `sameAs` do JSON-LD e pelo `llms.txt`), central de ajuda (`base/help_content.py`), o **aplicativo instalado** (PWA, `base/pwa.py`: só a tela sem internet, nenhuma tela guardada; `docs/homologation/pwa.md`) e **como o produto aparece na busca** (`base/seo.py`, `base/seo_views.py` — ver §7-E) |
| `accounts` | `User` (e-mail como login), MFA TOTP (o código digitado em **casas**, 1.41: `static/duralux/nd-otp.js` desenha seis casas sobre o campo de sempre, que fica por cima e transparente — o preenchimento automático e o colar continuam num campo só —, ativado por `data-nd-otp="6"`, com `data-nd-otp-recuperacao` onde o código de recuperação vale), códigos de recuperação, `PhysicianProfile` (CRM), o **segundo fator obrigatório para dono e médico** (`mfa.py`, 1.33: aviso até `SEGUNDO_FATOR_OBRIGATORIO_DESDE`, padrão 2026-11-16, e a configuração pedida pelo `TenantMiddleware` depois; `desligado` desliga — é como a bateria local roda) o limite da redefinição de senha (`forms.LimitedPasswordResetForm`) e o **dispositivo confiável** (2026-11-18, `dispositivo_confiavel.py`: entrar só com a senha no navegador em que a pessoa aceitou o termo, **sem prazo**, até revogar; nasce proibido e o responsável libera em Equipe (`Tenant.dispositivo_confiavel_permitido`); quem tem várias clínicas só usa se todas permitirem; nunca superadministrador; o login assim **não** carimba o código recente, e assinatura, certificados, exportação, TISS e console continuam pedindo; senha trocada e segundo fator refeito revogam na entrada seguinte; ver `docs/governance/dispositivo-confiavel.md`) |
| `tenancy` | `Tenant` (com **CNPJ ou CPF**, um dos dois e único pelo banco, desde a 1.32 — o CNPJ pode ser **alfanumérico** desde a 1.32.3 (`base.validators.normalizar_cnpj`, guardado com as letras) — `documento_rotulo`/`documento_formatado` para mostrar; a declaração de comparecimento imprime só o CNPJ), `Membership`, `ClinicProfile`, `Invitation`, `Lead`, `ClinicMessage` (a clínica falando com quem mantém a instalação), `ContractAcceptance`; **planos, limites, a matriz de permissão e o contrato de adesão** (`contract.py`) o **e-mail de encerramento** (`encerramento.py`: ao encerrar no console, a justificativa vai a cada responsável ativo, pelo remetente da instalação) e a **degustação do Completo** (`degustacao.py`, 1.35: sete dias pela página de vendas, `Tenant.plan` de fato no Completo, contrato do Gratuito, tetos de IA e SMS, e no oitavo dia a volta ao Gratuito com um médico só — ver §5) |
| `patients` | `Patient`, contatos, convênio/`PatientCoverage`, numeração por clínica, foto, **naturalidade** (`naturalidade.py` + catálogo de municípios do IBGE), **forma canônica do nome** (`naming.py`: caixa alta, gravada) e a **migração de cadastro** de outro sistema (`importacao.py` + `import_pacientes_xml`) |
| `catalogs` | **domínios de e-mail descartável** (1.32, `descartaveis.py`: lista pública de ~220 mil domínios baixada pelo worker todo domingo às 03h30, conferida antes de valer — formato, mínimo, queda, sentinelas — e com e-mail aos superadministradores quando falha; `SEMPRE_LIBERADOS` em código e os liberados no console vencem a lista; recusa no cadastro de clínica e no aceite de convite, nunca em conta existente — ver `docs/homologation/cadastro-seguro.md`), CID-10 e **CID-11** (1.44, `cid.py`: a MMS 2025-01 da planilha oficial da OMS que mora em `catalogs/data/`, conferida por SHA-256 e carregada **na subida** como a CID-10; capítulos 1 a 25, sem os códigos de extensão; **o código diz de qual classificação é** — `sistema_do_codigo`, letra e número é CID-10, segunda posição letra é CID-11 —, e por isso o prontuário não ganhou coluna; a busca é de uma classificação por vez, `search_diagnosis_codes(system=…)`, CID-10 por padrão; nada é convertido — ver `docs/homologation/cid-11.md`), espelho da TUSS (sincronizado semanalmente pelo worker, **construído ao lado da ativa** e trocado numa transação — até a 1.29 a busca esvaziava aos domingos —, com a **vigência por código**), **medicamentos da CMED/Anvisa** (26 mil apresentações, com a tarja), **municípios do IBGE** (5.571, para a naturalidade), CEP dos Correios, as **operadoras ativas da ANS** (`OperadoraAns`, 1.105, `import_operadoras_ans` e tarefa semanal: o cadastro de convênio as busca e traz o registro ANS de seis dígitos) e a **lista oficial das substâncias controladas** (Anexo I da Portaria 344/98, `portaria344.py` + `controlados.py` + `import_portaria344`: 16 listas, o receituário de cada uma fixado em código, os adendos guardados como texto para o médico ler — base da classificação da receita do SNCR) |
| `clinical` | `Encounter` em dois tipos (`kind`: prontuário estruturado ou **texto livre**) e, no estruturado, **duas estruturas** (1.41, `Encounter.estrutura`: **primeira consulta**, com queixa e história, ou **seguimento e retorno**, com `evolucao` no lugar das duas e a queixa e a história da primeira consulta ao lado, para ler — campo ao lado de `kind`, e não um terceiro `kind`, porque `kind` decide a tela em vinte e tantos lugares; a evolução entra no `content_hash` **só com texto**, e o hash dos finalizados não muda; os três tipos num botão dividido, `templates/clinical/_novo_atendimento.html` + tag `nd_novo_atendimento`, com o tipo sugerido pela agenda de hoje ou pelo histórico em `clinical/estrutura.py`, e a troca enquanto aberto só se nada some; as **escalas também no texto livre**, na mesma série do gráfico de evolução — ver `docs/homologation/primeira-consulta-e-seguimento.md`), o **resumo do caso** deste atendimento ou de **todos** (1.42, `PatientSummaryView`: do mais recente ao primeiro, o mesmo corpo `_resumo_corpo.html` nas duas folhas, tudo em lote — ver `docs/homologation/resumo-do-prontuario.md`), achados do exame, diagnósticos, medicações, resultados de exame e valores laboratoriais, aditamento (nos **dois** tipos), cópia da consulta anterior (item a item ou **tudo de uma vez**; os **exames** entram por vínculo, `EncounterExamLink`, sem duplicar o registro — 2026-11-26), **busca de paciente por CID** (`por_cid.py`), a **série temporal** em gráfico (`series.py`) e a **migração do histórico do iClin** (`importacao.py` + `import_atendimentos_xml`: texto livre já finalizado, sem cobrança nem resumo de IA, `Encounter.legacy_id`; ver `docs/homologation/migracao-de-atendimentos.md`) |
| `exams` | motor do roteiro de exame em árvore (387 nós, YAML) e as **escalas clínicas** (1.71, `docs/specs/2026-12-03-escalas.md`): 24 escalas sem direito autoral restritivo, por subárea (`AreaDaEscala`), com versão, domínios e itens numéricos; o registro guarda a versão e o texto da opção; as protegidas (MEEM, Epworth, Pfeffer, FOUR, RASS, MG-ADL) ficam `active: false` com os registros antigos visíveis; a EDSS **sugere** o passo pelo formulário de Kurtzke (`exams/edss.py`) e o médico decide; o catálogo é sincronizado em toda clínica no `migrate` (`ops/runtime.py`); a vitrine conta por `base/content.ESCALAS_POR_AREA` |
| `scheduling` | agenda por médico, regras de disponibilidade, **intervalos pontuais** (`RecurringBreak`: o almoço, que não é `buffer_minutes` nem bloqueio de data), bloqueios, feriados, **retorno programado** (`returns.py`), a **forma de cobrança por atendimento** (`Appointment.billing_mode` + `coverage`, 1.30: particular ou convênio escolhido no modal até o check-in, lido por `finance.receivables._price_for`; vazio é a regra antiga), a **lista de espera** (`espera.py`, `PacienteEmEspera`, 1.31: ordem manual guardada por trava por clínica, puxada no modal de marcar numa transação só com a consulta), a **agenda do dia seguinte por e-mail** (`agenda_por_email.py`, 1.36: às `AGENDA_POR_EMAIL_HORA` de Brasília, um e-mail por médico e por clínica com horário, paciente, tipo e confirmação, pela clínica e não pelo médico — servidor dela, senão o da instalação —, uma vez por dia por `AgendaPorEmailEnvio` com `UNIQUE`, renderizado sob `translation.override` porque o worker não tem idioma ativado; desligada pelo próprio médico em `Membership.agenda_por_email`, pelo link do e-mail, com o vínculo na rota), a **marca de teleatendimento** (1.43, `Appointment.teleatendimento`: campo ao lado de `type`, e não um tipo novo — primeira consulta e seguimento acontecem dos dois jeitos; posta ao marcar ou pelas ações `teleatendimento`/`presencial` do horário, sem mexer em `row_version`; a câmera é `templates/scheduling/_tele.html`, incluída pela semana, dia, mês, balcão, ficha e modal — ver `docs/homologation/teleatendimento.md`), a **declaração de comparecimento** (`declaracao.py`) e as **estatísticas do mês** (`estatisticas.py`, contagens para os quatro papéis; atendido = check-in, falta = horário vencido sem check-in, numa função só, `situacao`) |
| `documents` | anexos (com antivírus), **laudos enviados pelo paciente no portal** (`portal_exames.py`: direto ao prontuário, alerta até o ciente do médico), documentos médicos, **assinatura PAdES** via pyHanko, verificação pública por QR, portal de solicitações (com **janela de retorno**, `portal_retorno.py`; o rascunho do pedido só pende de atendimento **de hoje** escrito aqui — senão nasce sem atendimento e sai com a data da emissão; desde a 1.40 o pedido **entra pelos caminhos do resto do sistema** — `pedidos_do_portal.py`: a receita pelo mesmo bloco da tela de emissão, `templates/documents/_campos_da_receita.html`, com os itens do SNCR preenchidos e o formato de `sncr.receita.formato_sugerido`; o relatório pela IA, `?pedido_portal=` em `ai:relatorio-novo`, com a aprovação dando o pedido como atendido; a recusa só com motivo), OCR, arquivo morto; a **LME do medicamento de alto custo** (2026-11-25, `lme.py`, `lme_views.py`, `pdf/lme.py`): o formulário do Ministério da Saúde **preenchido sobre o modelo oficial** (travado por SHA-256, `documents/modelos/`), tipo `lme` com tela própria, **sempre impressa** — `issuance._sign_and_issue` recusa a assinatura digital —, raça/cor e CNS do paciente só no conteúdo da LME (`docs/governance/lme.md`) |
| `communications` | outbox de entrega (e-mail/SMS), links opacos com OTP, campanhas com consentimento, credenciais SMTP/SMS da clínica, e o **WhatsApp da recepção** (1.39, `whatsapp.py`): o texto de lembrete que a clínica escreve em Integrações (`MessagingSettings.whatsapp_texto`, campos numa lista fechada, vazio = padrão do sistema) e o link `wa.me` que o botão **WhatsApp** da agenda e do balcão abre (`scheduling.views.WhatsAppReminderView`, `GET` por causa da CSP, trilha sem telefone nem texto). **Não é canal de entrega**: o sistema não envia WhatsApp, quem envia é a secretária pelo WhatsApp da clínica; em todos os planos. A conexão por QR Code foi recusada — `docs/homologation/whatsapp-da-recepcao.md`. **E o WhatsApp automático pela conta Twilio da própria clínica** (2026-11-25, `whatsapp_twilio.py`, `whatsapp_views.py`, `webhooks.py`): opcional, `DeliveryChannel.WHATSAPP` no mesmo `Delivery`, só modelo aprovado pela Meta em cinco ocasiões, no lugar do SMS de quem deu o aceite próprio (`PatientContact.whatsapp_*`), nada clínico, Auth Token cifrado por clínica, verificação no worker, aviso de status assinado em `/whatsapp/status/<token>/`, e a chave da instalação (`InstallationSettings.whatsapp_twilio_liberado`) **recolhida** até a homologação com uma conta Twilio real (o parecer jurídico saiu: nada a mudar no contrato) — `docs/governance/whatsapp-twilio.md` |
| `finance` | tabela de honorários com vigência, recebíveis, pagamentos, ajustes (tudo em `Decimal`); desde a 1.37 a **forma de pagamento numa lista** (`payments.METODOS`, gravada como rótulo), **várias formas num registro** (até `PAGAMENTO_LINHAS`, tudo ou nada) e **apagar o pagamento digitado errado** (`payments.delete_payment`: refaz o saldo, fica na trilha, recusado com estorno ligado ou repasse feito) |
| `ai` | jobs de IA com revisão médica obrigatória, desidentificação, chat persistente com streaming (Redis Streams + SSE), catálogo de dez provedores, o **relatório do paciente** (`relatorio.py`: a IA redige, o médico revisa e assina), a **consanguinidade que nunca vai ao provedor** (`deidentification.omitir_consanguinidade`, 1.32.2 — ela não é mais marcador da trava; doença rara, genealogia e herança genética são), o **teto de texto** por campo e por pedido (`tools/clinical.MAX_CHARS_POR_CAMPO`) e o **chat que conhece o sistema** (`conhecimento.py`: na conversa sem paciente, trechos do manual e da documentação técnica escolhidos por pergunta — ver §7-H). A leitura de laudo anexado **saiu na 1.18** (§7-F) |
| `sncr` | **numeração do SNCR (Anvisa)** para RCE e RET — **em produção desde 2026-10-29 (1.29)**, ligada no console (`Configuracao.ativo`; nasce desligada em instalação nova), com o link "Numeração SNCR" no menu e o botão **Receita controlada (SNCR)** na Conduta. O pedido de bloco abre o Gov.br por uma **página** (`templates/sncr/entrar.html`), nunca por redirect do POST: a CSP `form-action 'self'` recusaria o salto no navegador. O bloco é **do médico** (`PhysicianProfile`, vale em todas as clínicas dele), o pedido sai pelo login Gov.br e é trocado **na requisição** (o token vive 30 s — exceção deliberada ao §2, ver `docs/sncr/DECISOES.md` I5), o desfecho incerto **nunca** se repete, e cada número é uma linha com `UNIQUE`. A **receita eletrônica** (`receita.py`, `pdf_oficial.py`) sai no modelo da Anvisa, **uma folha e um número por medicamento**. Desde a **1.34**, também a **Notificação de Receita A, B e B2** (decisão D9; retinoide e talidomida ficam fora, e só a página de vendas diz isso): os números saem da **cota que a Vigilância Sanitária libera ao médico**, retirados em **lotes** de 10 (até 50, até 50 por dia, lote novo só com menos de 3 livres — `fluxo._conferir_notificacao`), gravados **como vieram na lista** (`numeracao.registrar_lote`), sem CNPJ no pedido; o incerto é **dado por perdido** pelo médico (não há portal para conferir); cada documento é de um tipo e a lista oficial confere cada medicamento contra ele (`receita._validar_notificacao`); o PDF usa o modelo oficial de cada tipo por um `Leiaute` próprio, com o **QR da consulta do número no SNCR**; não há versão em papel nem contingência (o papel é o talonário da Vigilância). Estado, decisões e onde retomar em `docs/sncr/ESTADO_EXECUCAO.md` |
| `modelos` | **modelos de documento** (1.28): pedido de exames por categoria (laboratório, imagem, neurofisiologia, líquor, cardiologia, sono, outros) e **conjuntos** que abrem um pedido por categoria, relatório, receita e **solicitação de cirurgia** com procedimentos TUSS e materiais. Os do sistema em código (`padrao.py`); os do médico em `ModeloDocumento`, **do usuário e não da clínica** (seguem o médico). A emissão sai da **Conduta** dos dois tipos de atendimento (`emissao.py`): documento pelo caminho de sempre, PDF nos Anexos, e o texto **na conduta** — ou em adendo, se finalizado |
| `tiss` | **faturamento TISS (ANS)** — em implantação, **desligado** (1.30, as quatro sprints; ativação e homologação em `docs/tiss/OPERACAO.md`). Só abre com **três chaves**: plano com `tiss` (Completo e Personalizado, `plans.has_tiss`), clínica liberada (`Tenant.tiss_liberado`: ligada sozinha ao contratar um plano com TISS, inclusive na conversão da degustação, desde 2026-11-17 no NeuroDoc e 1.2.0 no ProntDoc; o console libera ou recolhe à mão) e a chave da instalação (`tiss.Configuracao.ativo`); as duas primeiras viram as capacidades `TISS_*` em `tenancy.context`, a terceira é conferida nas telas e tarefas. Nenhuma capacidade TISS traz `READ_CLINICAL`. Prestador (CNPJ **alfanumérico**, `tiss/validators.py`), credenciamento por operadora com a versão acordada e profissional interno ou externo. **Guias** de Consulta e SP/SADT (`tiss/guias.py`: criar com o que existe, pendências, fechar congela em `snapshot`, revisão, cancelamento) — a consulta do check-in entra **vinculada ao recebível existente** (`ItemGuia.recebivel`, um recebível em no máximo um item) e nunca cria cobrança; um horário tem **no máximo uma guia de Consulta viva**, o marcado como particular não gera guia, cobrança particular não se vincula, e revisão não abre nem fecha com a original em lote (revisão de 2026-11-02); **sem campo de CID** (nenhuma versão o tem); indicação clínica só do médico; impressão no modelo oficial (`tiss/impressao.py`); matriz campo a campo em `docs/tiss/CAMPOS.md`. **Lotes e XML** (Sprint 3): a mensagem `ENVIO_LOTE_GUIAS` é escrita **do snapshot** da guia fechada (`tiss/xml.py`, com as diferenças de cada versão medidas nos XSDs e o hash MD5 do epílogo em ISO-8859-1), validada **pelos bytes** contra o XSD da versão, num lote de até 100 guias do mesmo credenciamento, tipo e versão (`tiss/lotes.py`: plano mostrado antes, guia em no máximo um lote ativo pelo banco, arquivo 0600 gerado no worker e idêntico a cada repetição e download); envio, protocolo e retorno registrados à mão, e **nada disso toca no financeiro**. **Sete versões** do padrão (3.04.00 a 4.03.00), cada uma com o pacote XSD oficial em `tiss/xsd/` conferido por SHA-256 (`MANIFESTO.json`) e parser sem rede nem DTD (`tiss/versoes.py`); as 3.x só exportam para cobrança com o aceite da operadora declarado. A área pede o segundo fator de novo após **10 min** sem uso (requisito 83 do A9) — só ela. Revisão e fontes em `docs/tiss/REVISAO_SPRINT1.md`; onde retomar em `docs/tiss/ESTADO_EXECUCAO.md` |
| `agenda_exames` | **agendas de exame por recurso** (1.30, Sprint 4 do TISS): EEG, ENMG, polissonografia — `Recurso`, `Janela` (pode atravessar a meia-noite), `Bloqueio`, `Reserva` com **exclusão de sobreposição por recurso** no banco. **Não é `Appointment`** e não tem médico de agenda: não consome vaga de médico. Vem no contrato do TISS (`EXAMES_AGENDAR`, `EXAMES_CONFIGURAR`), **sem** a chave da instalação do TISS e sem o segundo fator de dez minutos. A realização cria a cobrança (**terceira origem** de `Receivable`, `reserva_exame`, uma por reserva pelo banco) **só com regra de honorário do próprio procedimento**, casada pelo código TUSS (`finance.pricing.resolve_price_do_procedimento`) — nunca pela regra da consulta e permite a guia SP/SADT (`tiss.guias.criar_guia_do_exame`); lembrete na véspera (`Delivery.reserva_exame`, quarto alvo da entrega) |
| `contratacao` | **contratar e pagar pela página de vendas** (1.46), pelo checkout da Asaas. O pedido grava o preço do catálogo; o **worker** abre o checkout (a chave da API é dele, §2) e a página espera com `meta refresh`; **pago é o aviso `CHECKOUT_PAID` no webhook** (`/asaas/webhook/`, token em `asaas-access-token`, gravado pela chave única do evento e entendido pelo worker), nunca o retorno do navegador. O pagamento **emite convite** (`tenancy.invitations`, plano e periodicidade do pedido, preso ao e-mail, 30 dias) — não muda plano de clínica nenhuma —, e o cadastro e o aceite são os de sempre. Desde a **1.47** os três períodos (12, 6 e 3 meses) são **pagamento único** por Pix ou cartão, sem assinatura; a **renovação** é o mesmo checkout com a clínica no pedido (`Pedido.tenant`), pelo botão de **Organização → Plano e renovação**, e o pagamento abre a `Vigencia` seguinte emendada no fim da atual (`contratacao/vigencias.py`: faixa só para o responsável trinta dias antes, e-mails de 30 e 15 dias e de vencida uma vez cada, **novo "li e aceito" a cada renovação** gravado no pedido (`Pedido.aceite_*`) e sem arrependimento, e **quinze dias depois do fim sem pagamento o Gratuito** — `rebaixar`, com a regra dos médicos da degustação, desfeita pela renovação paga; nenhuma clínica ganha período por migração, e as antigas não mudam — o console registra à mão). Estorno, contestação e atraso vão ao console e por e-mail, **sem suspender nada sozinhos** (cláusula 5). Chave no console (`/instalacao/contratacao/`), nasce desligada e **só liga com o contrato 2.2** (desde a 1.47; a 2.1 dizia que todo plano pago vale 12 meses). Operação em `docs/operations/asaas.md` |
| `notifications` | sino do usuário e os **avisos no celular** (Web Push, 2026-11-27, `push.py` + `webpush.py`): ligados por aparelho na Central, para o que vai ao sino, a mensagem da equipe e o portal; a notificação diz **só o tipo**, nunca o paciente; o envio pelo worker, só para os serviços de push conhecidos (`push.SERVICOS`); o par VAPID cifrado em `InstallationSettings`; **Sair** tira o aparelho; `PWA_PUSH=False` desliga — `docs/homologation/pwa.md`. E os **comunicados do console** (`comunicados.py`, `/instalacao/comunicados/`): aviso do sistema ou propaganda, sem recusa (decisão do titular), ao sino e ao celular; a propaganda só com o contrato `plans.CONTRATO_COM_PROPAGANDA` publicado **e aceito** pela clínica (`docs/governance/comunicados-minuta.md`) |
| `teamchat` | **mensagens internas da equipe** — janela flutuante ao lado do sino, conversa de duas pessoas, presença e entrega ao vivo (Redis Streams + SSE). Não é prontuário, e a tela diz isso; por isso **esquece**: a mensagem vive 72 horas (`services.RETENCAO_HORAS`, apagada de hora em hora) e cada pessoa pode apagar a própria janela antes (`cleared_at`) |
| `audit` | trilha imutável (`record_audit_event`) |
| `reporting` | indicadores, o **Dashboard** (2026-11-19, `painel.py`: perfil da carteira e da atividade por clínica e médico — idade, sexo, UF, município com célula pequena em "Outros", origem, pagamento, convênio, mês a mês e CID só com `READ_CLINICAL` —, CSV agregado por tabela; quem administra escolhe o médico, o médico vê a própria carteira; e o **mailing** dos contatos com consentimento, com o link de descadastro, só pelo responsável, com declaração de uso e código recente) e a **exportação do acervo** (cadastro e prontuário em Markdown e JSON); CSV protegido contra injeção de fórmula, tudo expira em 24 h |
| `integrations` | antivírus, CEP e TUSS; os modelos antigos de captura permanecem apenas como proveniência histórica |
| `events` | outbox de eventos de domínio com dispatcher idempotente e múltiplos consumidores por tópico |
| `ops` | deploy, backup/restauração, saúde, console do superadministrador (inclusive **Operação**, as chaves que se viram sem republicar), geração do compose local |

## 5. Planos, limites e preço

**Fonte única: `tenancy/plans.py`.** Quatro planos (`free`, `basic`,
`complete`, `custom`), cada um com `max_patients`, `max_doctors`,
`price_monthly` **em centavos**, texto de venda e `features`.

- Preço em centavos, nunca em `float` — `158.00 * 12` em ponto flutuante
  dá `1895.9999999999998`.
- `price_monthly` é o **preço cheio** (Básico R$ 85, Completo R$ 175,
  desde 2026-10-30). As **formas de pagamento** (`Periodicidade`,
  `PERIODICIDADES`) derivam dele: **anual com 20% de lançamento**,
  **semestral com 5%**, **trimestral pelo preço cheio** — o desconto só vale
  na forma em que está escrito. `preco_na_periodicidade` devolve o mensal,
  cada pagamento e o total de 12 meses, em centavos, do mesmo mensal
  arredondado. Nenhum desses números é escrito à mão duas vezes.
- **Promoção permanente de início de carreira** (2026-10-31,
  `PROMOCAO_INICIO_DE_CARREIRA`): residentes de neurologia e neurologistas
  com até 2 anos de formados pagam **50% do preço cheio** no Básico e no
  Completo, **só no anual** e **no lugar** dos 20% de lançamento (não
  somados). Preço por `preco_inicio_de_carreira`; a página mostra no bloco
  `#residentes`, no cartão e no FAQ. O convite e o aceite ainda **não**
  registram a promoção — gravam a periodicidade com o preço de tabela.
- Três estados de preço, e a tela distingue os três: grátis (`0`), com
  preço de tabela, e **sem** preço de tabela (`None` — o Personalizado,
  que não é grátis, é combinado).
- `pricing(code)` devolve tudo já formatado; `public_plans()` monta a
  vitrine na ordem de `PUBLIC_ORDER`; `plan_choices()` alimenta o menu do
  formulário de contato — acrescentar um plano aparece nos três.
- **O período é a forma de pagamento** (1.47, contrato 2.2): anual,
  semestral e trimestral valem 12, 6 e 3 meses, cada um pago de uma vez e
  **sem renovação automática**. Vai no **convite**
  (`Invitation.periodicidade`) e fica gravado no **aceite** com o pagamento
  único e o equivalente em 12 meses (`ContractAcceptance.periodicidade`,
  `price_payment_cents`, `price_annual_cents`); o aceite **vence** ao fim do
  período (`contracts.somar_meses`). Renovar pede aceite novo, não tem
  arrependimento, e o preço de tabela muda a critério da PRONTDOC, sem
  índice (2.2, cláusulas 3.2, 13.1 e 4.5). Até a 2.1 o contrato era sempre de
  12 meses e o semestral e o trimestral eram parcelas — quem aceitou nelas
  continua nelas. `check_periodicidade.py` e `check_renovacao.py` cobrem.

**Limites: `tenancy/limits.py`.** Conta paciente **ativo** (arquivar
libera vaga) e médico com o papel. `patient_limit_override` /
`doctor_limit_override` no `Tenant` vencem o plano; nulo cai no plano —
é assim que uma clínica negocia 1.200 pacientes sem virar um quinto plano.
Aviso a partir de 80 %; no limite, bloqueia. **Rebaixar congela: nada é
apagado nem fica inacessível.** A trava vale em seis portas (cadastro
completo, pré-cadastro da agenda, quatro caminhos do papel médico).

**O apoio clínico por IA é recurso de plano** (`clinical_ai` em
`plans.py`): Completo e Personalizado têm; Gratuito e Básico, não. A
vitrine já anunciava isso só no Completo e o servidor não cobrava — uma
clínica no Gratuito tinha a IA inteira. O bloqueio mora em dois lugares, e
os dois são necessários: `capabilities_for` recebe `ai_contracted` e veta
`CLINICAL_AI` (telas, barra lateral, stream SSE, tarefa do chat), e
`ai/context.py::build_ai_authorization` recusa (criação do job, a
reconferência antes de falar com o provedor, e o resumo automático, que
nasce de um evento e não passa por tela). O corte é por plano e não por
cota porque a clínica que configurou a própria chave paga a própria conta
— ver `docs/homologation/ia-por-plano.md`.

Acesso é liberado por **código de convite** (`tenancy/invitations.py`), que
carrega o plano contratado — não há pagamento on-line.

**Degustação de sete dias do Completo** (1.35, `tenancy/degustacao.py`):
qualquer pessoa, pela porta do Gratuito (`StartTrialView`, `/degustacao/`).
A clínica fica **de fato** no Completo (`Tenant.plan`), para nenhuma das
sessenta leituras do plano precisar saber que degustação existe; o aceite é
do **Gratuito**, com a degustação gravada como condição comercial
(`ContractAcceptance.degustacao_*`). Tetos: `TETO_IA` pedidos (tarefas e
perguntas do chat) e `TETO_SMS` mensagens pela chave da instalação. O fim é
a meia-noite de Brasília do sétimo dia, aplicado no `TenantMiddleware`, antes
de toda IA e todo SMS (o worker não passa pelo middleware) e pela tarefa a
cada quinze minutos. No oitavo dia volta ao Gratuito sem apagar nada, e os
médicos além do limite perdem o papel (fica o escolhido em Equipe, ou o mais
antigo; quem não tinha outro papel é suspenso) — anotados em
`degustacao_retirados` e devolvidos por `converter`, que a troca de plano do
console chama. TISS e agenda de exames ficam fora. Ver
`docs/homologation/degustacao.md`.

**A clínica nasce sem médico, e o produto diz isso** (1.25). O cadastro cria
só o responsável, que não abre prontuário. Por isso: o **e-mail de
boas-vindas** (`tenancy/boas_vindas.py`, chamado em
`OrganizationSignupView.post` ao lado da via do contrato), o **aviso
permanente** no alto de toda tela de `/app/` enquanto não houver vínculo
ativo com o papel médico (`nd_sem_medico`, de `tenancy/limits.py::has_doctor`)
e o artigo **Primeiros passos** (`primeiros-passos`, o primeiro de
`base/help_content.py`), para onde os dois apontam. O texto de IA e SMS dos
três segue o plano, lido de `plans.py`. Ver
`docs/homologation/boas-vindas.md`.

**Contrato de adesão: `tenancy/contract.py`.** O CONTRATADO é a **ProntDoc Prontuários Médicos Ltda.**, CNPJ 69.887.146/0001-05 — o mesmo CNPJ da mantenedora no SNCR; o rodapé público e o JSON-LD leem `CONTRATADO`, e `check_contrato` confere que o documento da advogada diz o mesmo.
**Redação da Dra. Karina Albuquerque Freua, OAB/SP nº 450.476** —
não é texto nosso, e correção de redação passa por ela. **Desde a 2.0
(2026-11-10) o documento dela é o arquivo** `tenancy/contrato/contrato-2.0.md`,
lido e renderizado como veio (título, parágrafo, tabela, negrito), e não
mais transcrito em listas Python: quadro-resumo, vinte cláusulas, os
**Anexos I a V e o Aviso de Privacidade**, todos na mesma página
`/contrato/` com âncora (`#anexo-i`… `#aviso-de-privacidade`) e todos no
texto aceito — o hash cobre os sete. **A 2.1 (2026-11-13)** é a 2.0 com o pagamento pelo site — cláusula 4.3, a
Asaas no Anexo II e no Aviso —, em `contrato-2.1.md`. **A 2.2 (2026-11-14)** é
a 2.1 com o período como forma de pagamento, nas decisões da Dra. Karina:
12/6/3 meses pagos de uma vez, avisos de 30 e 15 dias, novo aceite na
renovação e sem arrependimento nela, o Gratuito quinze dias depois do fim,
preço sem índice — em `contrato-2.2.md`; é a que o console exige para ligar o
checkout (§4, `contratacao`). O arquivo dela dizia "Versão 2.2"
(numeração das minutas); publicou-se como **2.0**, sucessora da 1.2.
`VERSAO` identifica a redação, e **nunca se edita uma versão já
aceita**: texto novo é versão nova. Os aceites 1.x ficam com a cópia
arquivada, e a redação 1.2 está também em `tenancy/contrato/contrato-1.2.txt`,
com o SHA-256 dos aceites dela.

O aceite é obrigatório no cadastro, em **duas** caixas — "li e aceito" e
"tenho poderes para contratar por esta clínica" (cláusula 2.3 da 2.0) —, e
grava versão, SHA-256, **cópia integral do texto aceito** (cláusula 2.2),
plano e valor anual, quem aceitou, IP, navegador e os dois
prazos (arrependimento de 7 dias, vencimento no aniversário). Uma via
completa vai por e-mail ao contratante, tirada da cópia arquivada e não
do texto corrente. `/contrato/` é público; `/instalacao/contratos/` lista
os aceites e separa três situações: **texto em vigor**, **versão anterior**
(o normal de um contrato que evolui — conferida pela própria cópia
arquivada, sem alarme) e **texto alterado sem trocar `VERSAO`** (o alerta);
cópia arquivada que não bate com o hash do aceite acende o vermelho.
O que o contrato fixa em matéria de LGPD está em `docs/governance/lgpd.md`
§9. A 2.0 foi conferida contra a instalação antes de publicada e ajustada
onde não batia (`docs/governance/contrato-2.0-pendencias.md`): **mudar
backup, exportação, encerramento ou provedor muda o contrato**, e é versão
nova — `check_contrato` cobra os números reais no texto.

## 6. Ambiente local

```bash
python -m ops.local_compose     # gera compose.yml e os env_files a partir do .env
docker compose up -d --build    # o proprio `app` migra na subida
docker compose exec app python manage.py seed_demo
docker compose exec celery_worker python manage.py import_cmed
docker compose exec app python manage.py import_portaria344
```

**Não rode `manage.py migrate` à mão.** A conexão padrão é o usuário
`neurodoc_app`, que não tem DDL — num banco vazio isso para em
`permission denied for schema public`. Quem migra é o serviço `migrate`
(desde 2026-11-11), que sobe antes do `app`, migra pela conexão
`migrations` (`neurodoc_owner`, sob trava, `ops/runtime.py::migrate_release`)
e termina; é a única entrada com a senha do dono, e o `app` só espera o
esquema ficar pronto. O
`setup_deploy.sh` diz o mesmo em letras garrafais; este arquivo mandava o
contrário, e só não doía porque num banco já migrado o comando é um
no-op.

O `import_cmed` e o `import_portaria344` fecham a lista: **nenhum dos dois**
vem da semeadura. Sem o primeiro, `check_receitas` reprova numa instalação
nova (baixa ~12 MB da Anvisa); sem o segundo — a lista oficial dos
controlados, que mora no repositório —, `check_sncr_receita` e
`check_sncr_contingencia` reprovam. Esta frase citava só o primeiro até a
revisão de 2026-11-02, a primeira bateria inteira sobre um banco zerado
depois do SNCR.

- App em `http://localhost:8000`, via Traefik em `:8080`, caixa de e-mail
  do Mailpit em `http://localhost:8025`.
- **Abrir no celular** (a aderência ao toque não se confere no emulador do
  navegador): ponha `NEURODOC_LAN_HOST=<IP desta máquina no Wi-Fi>` no
  `.env` e regenere. São três travas em série, e o gerador abre as três de
  uma vez — porta publicada em `0.0.0.0`, o IP em `ALLOWED_HOSTS` e a
  origem em `CSRF_TRUSTED_ORIGINS`; abrir só uma dá conexão recusada, 400
  ou login que não passa, nessa ordem. Falta ainda liberar a porta no
  firewall do Windows, **no perfil da rede privada** — assim a regra vale
  em casa e não segue valendo no Wi-Fi do aeroporto. Vazio, que é o
  padrão, mantém tudo preso ao `127.0.0.1`. O Mailpit continua local: não
  há motivo para a caixa de e-mail atravessar a rede.
- `compose.yml` é **gerado** a partir de `docker-stack.yml` — edite o
  stack e regenere, não edite `compose.yml` à mão.
- Segredos ficam em `.secrets/<NOME>` (um arquivo por segredo, lidos por
  `ops/env.py::secret`). `.env` não versionado; `.env.example` é o molde.

**Capturas do manual:** `bash scripts/capturar_ajuda.sh` (pilha local de pé)
roda `ops/preparar_ajuda.py` — a demonstração no estado que o manual descreve,
com operadora e bloco SNCR **fictícios**, só com `RELEASE_ID=dev` — e tira as
57 telas num Chromium dentro do Docker. Nenhuma captura é tirada à mão
(`check_ajuda` §11).

Comandos úteis: `seed_demo`, `issue_platform_invitation`, `import_municipios`,
`create_superadmin`, `install_exam_template`, `import_catalog`,
`sync_tuss`, `import_cmed`, `testar_email`, `prepare_recovery`,
`verify_physician`.

`import_cmed` traz a lista de medicamentos da Anvisa (XLSX, ~12 MB) e roda
**no worker**, que é de quem é o trabalho externo (§2). `--dry-run` lê e
conta sem gravar, que é o que se roda quando a CMED publica um arquivo novo.

## 7. Verificação (o que substitui os testes)

Roteiros em `checks/`, rodados dentro do contêiner. A bateria inteira,
ou só os que interessam:

```bash
docker compose exec app python manage.py rodar_roteiros            # todos
docker compose exec app python manage.py rodar_roteiros planos landing
docker compose exec app python manage.py rodar_roteiros --listar
```

`rodar_roteiros` dá uma linha por roteiro, imprime a saída só de quem
falhou e sai com código 1 se algum falhar — é o que um CI chamaria. Ele lê
`checks/` **de dentro da imagem**; enquanto se escreve um roteiro novo,
continue empurrando o arquivo do disco pela entrada padrão, que é o que
vale na hora:

```bash
docker compose exec -T app python manage.py shell < checks/check_planos.py
```

Cada roteiro **tenta quebrar** o comportamento, imprime seção por seção e
sai com código 1 listando as falhas. Os mais relevantes:

| Roteiro | Cobre |
| --- | --- |
| `check_landing.py` | página de vendas: limites vêm do catálogo, preço fecha a conta **em cada forma de pagamento** (mensal, cada pagamento e total de 12 meses), os valores de 2026-10-30 cravados, lead não se perde com SMTP fora, campo-armadilha, relay aberto, limite por IP; e (2026-11-06) o **Instagram** na faixa, no rodapé (também do manual) e no `sameAs`, e o botão do site do autor sem virar barra (`.btn{display:flex}` do Duralux); e (2026-11-08) o **selo do Startups to Watch** no rodapé, com a imagem **copiada para `static/onboarding/`** porque a CSP só aceita imagem do próprio site |
| `check_planos.py` | limites do plano nas seis portas, override, rebaixamento |
| `check_isolation.py` | vazamento entre inquilinos |
| `check_roles.py`, `check_matrix.py` | matriz de permissão |
| `check_prontuario.py`, `check_roteiro.py` | prontuário e roteiro de exame |
| `check_texto_livre.py` | os dois tipos de atendimento, a cópia entre eles, a grade por abertura/fechamento e o **adendo depois do fechamento** no texto livre — o bloco ausente em rascunho e presente no finalizado, a âncora própria, e o corpo e o `content_hash` intactos depois de gravado |
| `check_mensageria.py`, `check_email.py` | outbox, entrega, reconciliação |
| `check_entrega_documento.py` | a entrega que não pode derrubar a tela: a mensagem de SMS cabe num segmento **com o link real**, a de e-mail continua completa, **o e-mail sai mesmo com o SMS quebrado**, falha inesperada vira entrega marcada e não exceção, a entrega sai pelo worker e o primeiro envio é automático por evento |
| `check_links_de_mensagem.py` | **todo link que sai numa mensagem abre**: nenhum e-mail é enfileirado antes do commit (transação desfeita não manda nada), o link do documento é aberto de verdade, o reenvio troca o link e revoga o anterior, e a verificação de e-mail, o convite e o descadastro respondem |
| `check_chatbot.py`, `check_ia_padrao.py` | IA e chat |
| `check_mensagens.py` | chat da equipe: conversa única por par, participação, fronteira entre clínicas, contador não lido, envio congelado na clínica suspensa |
| `check_mensagens_retencao.py` | o chat da equipe **esquece** (1.19): o vencido some da janela antes da limpeza, a limpeza apaga do banco e **refaz o não lido**, a conversa vazia antiga sai e a recém-aberta fica, "Apagar conversa" vale **só para quem clica** (o colega segue vendo), sem `GET` e com 404 para quem não participa, a trilha sem o texto; e o ícone do som trocado por atributo, não por `.hidden` (que não existe em `<svg>`) |
| `check_rodape_do_documento.py` | a **assinatura no pé da folha** em todo documento, medida pela **posição** do texto na página (e não pela presença): receita curta, as duas vias do controle especial com o quadro abaixo da assinatura, o rodapé que vai **inteiro** para o pé da página seguinte quando o corpo enche a folha, nenhuma folha extra, e (1.21) **cabeçalho e rodapé de página em toda folha** — o timbre no alto e "Página N de M" contado **por via** no pé de cada uma, com a assinatura só na última folha de cada via |
| `check_rce_impressa.py` | a **RCE impressa não é assinada digitalmente** desde **31/10/2026, dia de Brasília** (às 23h30 de 30/10 ainda assina), recusada **no servidor** com a recusa na trilha, sem gastar número; e os **avisos transitórios saíram** (1.29, `documents/rce_impressa.py`, que substituiu `sncr_transicao`) |
| `check_sncr_prontuario.py` | a **receita do SNCR no atendimento** (1.29): o botão na Conduta só com a integração ligada, o formulário já no formato, o saldo do médico, o **uso contínuo** que acompanha a quantidade sem substituí-la, a busca da CMED preenchendo substância, concentração e **forma farmacêutica**, e o pedido de bloco **sem redirecionar para fora** |
| `check_ia_privacidade_confirmada.py` | o **apoio diagnóstico bloqueado pela privacidade** (1.29): fechado por padrão, o motivo à vista, a confirmação do médico reabrindo o mesmo pedido com a decisão na trilha, e a secretária fora |
| `check_sncr_numeracao.py` | o **pedido de bloco do SNCR** contra uma Anvisa simulada: o que impede começar (desligada, sem CNPJ, CRM não validado, secretária), o corpo do manual com `Origin` e `Bearer`, 1.000 números como texto com zeros à esquerda, o retorno do Gov.br que vale **uma vez** e só no navegador que pediu, cada desfecho no estado certo (500/503, tempo esgotado depois de enviar e resposta quebrada são **incertos** e barram pedido novo), bloco irreconhecível ou repetido não utilizável, **duas reservas simultâneas com números diferentes**, o bloco do médico nas duas clínicas, e o token fora da trilha |
| `check_sncr_receita.py` | a **receita eletrônica do SNCR** (Sprint 2, na branch): até 3 medicamentos estruturados, a classificação pela lista oficial com a confirmação do médico na dúvida, **uma folha e um número SNCR por medicamento** (decisão I12 — faltando número para uma folha, nenhuma sai e nenhum é gasto), o PDF escrito sobre o modelo oficial da Anvisa, a **assinatura PAdES real** validada, o número consumido só depois de assinado, e a receita impressa e a simples intocadas |
| `check_sncr_contingencia.py` | SNCR, Sprint 3: a **chave no console** (ligar exige CNPJ válido, `LIGAR` e motivo; desligar é um clique; o ambiente não muda com ela ligada), o **pedido incerto conferido pelo médico** no portal da Anvisa (faixa de exatamente 1.000 números; a que repete número entra não utilizável), a **contingência** "Refazer como receita impressa" sem gastar número, e o aviso de 31/10 apontando a eletrônica quando ligada |
| `check_sncr_notificacao.py` | a **Notificação de Receita A, B e B2** (1.34) contra uma Anvisa simulada e com assinatura real: o pedido sem CNPJ e com o corpo do manual, o lote de 10 (até 50, fora disso recusado sem pedido), a lista como lista **ou** texto, o saldo da cota, lote novo só com menos de 3 livres, o limite de 50 por dia, recusas (sem cota, lista vazia, 204), incertos (500, tempo esgotado, lista irreconhecível) **dados por perdidos** só pelo próprio médico, lote com número repetido não utilizável; a regra de cada tipo (clonazepam na B, metilfenidato na A, sibutramina na B2, a marca pela CMED, o tipo errado apontando o certo, retinoide e talidomida ao talonário); o PDF no modelo oficial **nas posições da Notificação** (e a RCE nas dela), um número por folha, o **QR da consulta no SNCR** (o de treinamento na homologação); papel, contingência e retificação recusados; e as telas |
| `check_portaria344.py` | a **lista oficial das substâncias controladas**: o ato vigente guardado no repositório lido inteiro (16 listas, 780 substâncias, RDC 1.036/2026), o receituário vindo da norma e não do texto, o parser **estrito** (lista faltando ou item fora de sequência não grava nada), e a classificação por **palavra inteira** — o sal conta ("CLORIDRATO DE SERTRALINA" → C1), pedaço de palavra não ("METILTESTOSTERONA" não é testosterona), e a D2 (insumos) fica fora |
| `check_receitas.py` | catálogo CMED e a busca, documento sem atendimento, emissão em papel, e o QR só em documento assinado |
| `check_mobile.py` | aderência ao celular: o bloco de toque existe e pergunta por `pointer: coarse`, campos a 16px, alvo de 40px, tabela embrulhada, calha responsiva; e (2026-11-04) o que saía torto — os avisos `alert-soft-*` **com cor** (não existiam no tema e saíam transparentes, no computador também), o ícone do aviso sem encolher, a gaveta fechada sem sombra na borda, e no celular título e trilha em linhas próprias, botões, cabeçalhos de cartão e linhas de "conteúdo + ações" que quebram, o modal que não alarga a página, o cartão de entrar em 360px, a sombra da tabela que rola e as folhas A4 sem margem de papel; e (2026-11-05) as **abas em pílula no azul do tema** — a folha do Duralux as pinta com o `#0d6efd` do Bootstrap, e a tela de Modelos tinha dois azuis lado a lado. Detalhe em `docs/homologation/mobile.md` |
| `check_backup.py` | restaurador carrega (e pede as faixas da Cloudflare **com** User-Agent), trava única entre backup e arquivo morto, unidades do systemd executáveis, o **backup que falha avisa** os superadministradores pelo worker (`OnFailure=`), e o `deploy.sh` que diz "Nada foi publicado" quando a trava está tomada |
| `check_copia_nuvem.py` | a **cópia dos backups no Cloudflare R2** (2026-11-18, `ops/nuvem.py`, ligada em produção no mesmo dia com o contrato 2.4): a assinatura SigV4 contra os exemplos da AWS; desligada com as chaves vazias e erro quando meio configurada; endpoint fora do R2, balde do outro sistema e credencial aberta, por link ou mal colada recusados sem repetir o segredo; e, contra um R2 falso que confere hash e trava objetos, a pasta inteira com `COMPLETE` por último, a marca sem mudar a data da retenção, a repetição sem reenvio, a queda retomada, e o que **não pode virar copiado** — objeto diferente já lá, arquivo fora do manifesto, conteúdo guardado diferente (pelo `ETag`), servidor fora do ar; o download conferido pelo manifesto; o `backup.sh` e o vigia |
| `check_dispositivo_confiavel.py` | o **dispositivo confiável** (2026-11-18): a clínica nascendo proibida e a caixa forjada sem efeito; permitir com ciência **e** código recente, proibir num clique revogando a equipe, e permitir de novo sem ressuscitar; o termo inteiro com versão e hash e o cookie só em `/accounts/`; a senha bastando no dispositivo, a entrada marcada na trilha e o **acervo pedindo o código** mesmo assim; outro navegador, cookie alheio, token errado e cookie quebrado pedindo o código sem 500; a clínica que proíbe vencendo a que permite, técnico e superadministrador nunca; Minha conta revogando só o seu e só por POST; senha trocada, segundo fator refeito e reset pelo responsável, cada um com o motivo; o banco recusando revogado sem motivo; a trilha sem token nem senha; e a configuração mostrando **só a chave**, com o emissor no QR |
| `check_mensagem_clinica.py` | as duas portas do rodapé do menu: qualquer vínculo escreve, a mensagem fica na clínica de quem escreveu, o texto não vai para a trilha, e o console lê as duas com MFA |
| `check_perimetro.py` | a borda: agente de captura sem CSRF, desidentificação sem comer palavra, IP do visitante atrás do proxy |
| `check_imutabilidade.py` | o que não pode mudar: prontuário finalizado (cópia da consulta anterior e admin), salvamento concorrente, trilha de auditoria, guarda de 20 anos, contador de tentativas do link |
| `check_ia_plano.py` | a IA segue o plano: a capacidade vetada, a autorização do job recusando, o resumo automático que sai por `return` em vez de derrubar o evento, o chat em 404 com o link sumindo junto, e a tela de configuração que explica sem deixar gravar |
| `check_contrato.py` | contrato de adesão: cláusulas obrigatórias, aceite obrigatório no cadastro, prazos gravados, via por e-mail, isolamento e o hash que denuncia texto editado sem troca de versão; no console, o aceite de **versão anterior** sem alarme e a **cópia adulterada** acusada — com superadministrador descartável, porque a base de demonstração não tem um e a seção era pulada |
| `check_painel.py` | o **Dashboard** (2026-11-19): quem abre (secretaria em 404 e sem o item), nada de outra clínica, o médico preso à própria carteira e o `?medico=` do colega ignorado, quem administra escolhendo, os números (faixas e mediana, sexo, UF, a célula pequena no município, origem, convênio vigente, novos, mês a mês), o CID pela última palavra e só para quem lê prontuário, o CSV de cada seção (BOM, sem paciente, na trilha sem números, seção desconhecida em 404), o **lugar** (2026-11-22: "Sao Paulo", "São Paulo" e "SÃO  PAULO" numa linha só com o nome do IBGE, "do" em minúscula, o exterior em "Exterior" na UF sem virar sigla, o cartão e o CSV de **País** com a célula pequena) e o **mailing** (só consentimento válido, um endereço uma vez, o link de descadastro, o escopo do médico, só o responsável, só com a declaração e o código recente, e a porta dos Indicadores recusando-o) |
| `check_horario_fora_da_cadencia.py` | **incluir horário fora da cadência** (2026-11-19, relato de produção): excluir 14h15 e 15h e incluir 14h30 numa grade de 45 min deixa a célula livre no lugar pedido, o período fantasma que ficou em produção não recusa mais, a célula que existe (livre ou ocupada) e o bloqueio de data continuam recusando, desfazer e estender como antes, e a semana, o mês e os livres enxergando a célula |
| `check_exportacao.py` | exportação do acervo: MD e JSON com o conteúdo prometido, quem pode pedir cada um, o POST que tenta furar a matriz, o arquivo escrito pelo worker com a extensão certa, e a versão do produto |
| `check_fuso.py` | o dia que o produto enxerga é o da clínica: varre o repositório inteiro proibindo `timezone.now().date()` e `date.today()` (que devolvem o dia em UTC), e confere que a agenda marca como hoje o dia de Brasília |
| `check_importacao.py` | migração de cadastro: ninguém nasce autorizado a receber mensagem, o responsável homônimo não vira contato extra, a importação pode ser repetida, CPF repetido não derruba nada e ficha daqui não é sobrescrita |
| `check_nome_caixa_alta.py` | o nome numa forma só: os quatro caminhos de criação, o acento que permanece, a busca que continua achando e o nome do parente que não é reescrito |
| `check_mes_e_estatisticas.py` | a visão de mês não mente sobre o passado: `done` para quem foi atendido, `past` para o que ficou vago, **sem mexer na oferta de vaga**; e as estatísticas somam pela mesma grade, separando atendido de falta e de cancelado; e (1.26) **atendido é quem fez check-in** (ou teve atendimento no prontuário), o horário que terminou sem check-in é **falta sem check-in** — lida, nunca gravada —, e a tabela da grade separa horários de pacientes |
| `check_idioma.py` | **tudo que o usuário lê está em português**: varre `messages.*`, `ValidationError`, `label=`, `help_text=` e as exceções que as views mostram com `str(exc)`; deixa passar log e ferramenta de operação, de propósito. A seção 6 pega a frase que não está escrita em lugar nenhum: a recusa de duplicidade que o Django **monta** com os nomes do modelo — todo `ModelForm` que expõe uma restrição de unicidade inteira, em modelo sem nome em português, sobrescreve `validate_unique`. A lista de exceções era escrita à mão e por isso envelhecia — a seção 5 **procura** no código quem devolve `str(exc)` ao usuário e reprova quem não estiver na lista, que foi como três mensagens em inglês apareceram; e (1.30) ela lê também `except modulo.Excecao`, que até ali escapava — e escondia onze textos em inglês da assinatura de documentos |
| `check_paginacao.py` | paginação: **cria volume antes de olhar** (sem passar de uma página, o bloco nem é renderizado e o roteiro não testa nada), a primeira e a última página abrem, e número de página inválido não vira erro 500 |
| `check_csp.py` | política de conteúdo: `script-src` sem `unsafe-inline`, nonce novo a cada resposta e igual ao do HTML, a varredura dos templates atrás de `onclick` e de `<script>` sem nonce, o modo de relatório como padrão, e o coletor com teto por IP |
| `check_declaracao.py` | declaração de comparecimento: o papel **não** carrega CID nem diagnóstico, nega ser atestado com todas as letras, ver não emite (só o POST registra), horário invertido não vira papel, e a fronteira entre clínicas |
| `check_evolucao.py` | série temporal: o eixo do tempo proporcional à data real, a escala usando o próprio domínio, a incompleta fora da linha, unidades diferentes como séries diferentes, e a tela que mostra o número sem interpretá-lo |
| `check_mfa_reconfirmacao.py` | reconfirmar o segundo fator **sem derrubar a sessão**: a tela existe, o `next` volta para onde se estava e não sai do host, código errado não carimba a hora, a tela de certificados pede o código **antes** da senha, e envio cancelado não deixa botão girando |
| `check_relatorio_ia.py` | relatório escrito pela IA: o marcador de desidentificação que não pode chegar ao papel, a identificação que não entra no contexto, o diagnóstico refutado que não vira doença, o recorte declarado, a ponte que cria **rascunho** e não documento emitido, e o texto editado na tela sendo o que vai assinado |
| `check_por_cid.py` | busca de paciente por diagnóstico: a fronteira (a secretária e o gestor não abrem a tela), o código por prefixo com o ponto dispensável, o diagnóstico anotado sem código, e o refutado que não volta — vale a última palavra sobre cada código |
| `check_retorno.py` | retorno programado: meses de calendário sem estourar o fim do mês, um retorno por atendimento, a janela de 20 dias com o dia perdido recuperado, o `notified_at` que barra o segundo e-mail, a recusa do contato respeitada, a redação de cuidado e não de captação, e a fila da secretária |
| `check_portal_retorno.py` | consulta recente no portal: a fronteira dos 180 dias, a escolha do médico vencendo a da clínica, as três portas, sessão aberta antes de ligar a regra, e a tela citando as duas normas do CFM com a redação que consta nelas |
| `check_seo.py` | como o produto aparece na busca: o `<title>` que o template declara chegando à página (ele não chegava), toda rota fora do catálogo saindo `noindex`, as URLs do sitemap (50 desde 2026-11-18, com as dezoito páginas de entrada da busca) abrindo e saindo `index`, a canônica que não segue um `Host:` forjado, o JSON-LD com nonce e com preço lido de `plans.py`, e os ícones respondendo na raiz com os bytes certos; e (2026-11-04) o **301 de `www.`** só na vitrine, o `X-Robots-Tag` fora do catálogo, `hreflang`, um `<h1>` e JSON-LD em toda URL do sitemap, e os dois `llms` conferidos contra a vitrine e o manual | ; e (2026-11-18) a página **de neurologia**, sem prometer "qualquer especialidade", com o ProntDoc no fecho, no FAQ e no JSON-LD, as páginas `/neurologia/<slug>/` e `/recursos/<slug>/` abrindo com as perguntas visíveis e o 404 do slug inexistente, e o `llms.txt` sem "os dados ficam no Brasil" (o servidor é nos EUA)
| `check_exames_do_portal.py` | o **laudo enviado pelo paciente no portal**: só PDF, até 5 por envio e 3 MB cada, onze recusas sem gravar nada, **tudo ou nada**, o formulário de um paciente que não grava na ficha de outro, o arquivo clínico em quarentena sem autor de conta, o aviso ao médico e não à secretária, o **alerta no prontuário** que some no "Ciente" (que a secretária e outra clínica não marcam), e a janela de retorno que barra o pedido e **não** o laudo; e, **com o CSRF ligado** (`Client(enforce_csrf_checks=True)` — o cliente padrão o dispensa, e foi assim que o primeiro envio real foi recusado em produção sem nenhum roteiro reprovar), o login no meio do envio, que encerra a identificação, e o "Encerrar identificação" |
| `check_medicacao_editar.py` | **alterar a medicação** do atendimento pelo lápis: um formulário por linha com prefixo próprio (sem `id_dose` repetido, e o autocomplete preenchendo a dose **daquela** linha), só o campo mudado muda, a trilha com os **nomes** dos campos e não os valores, envio sem mudança sem rastro, e as recusas — finalizado, secretária, outra clínica, medicação de outro atendimento |
| `check_ordem_exames_e_medicacoes.py` | a **ordem das listas do prontuário** (2026-11-19, `clinical/ordem.py`): exames do mais recente ao mais antigo pela **posição** no HTML, **sem data no fim** (a ordem decrescente do PostgreSQL punha o nulo no topo) e o registrado por último em cima no mesmo dia; medicações em uso, depois suspensas, depois concluídas; a mesma ordem na aba, nos dois resumos, na gaveta da consulta anterior, no acervo e na IA, que não perde mais a vaga do exame recente para o sem data |
| `check_revisao_2026_11_20.py` | a **auditoria externa de 2026-11-20**: o segundo fator que só se troca com o código atual (sessão sem código e navegador confiável barrados, a troca apagando o aparelho antigo e revogando os confiáveis), o `/admin/login/` indo ao login do produto e a varredura que reprova `auth_login` novo, o acervo e o mailing baixados só por quem pediu e com o código, o convite pago preso ao e-mail, a imagem da restauração presa ao `.env`, reticências no TISS, pagamento estornado que não se apaga, campanha pausada com a clínica inativa, o PDF do paciente no quadro (`SAMEORIGIN` só no arquivo), o teto de corpo na entrada ASGI, a trilha sem nome de medicamento e de exame, a trava do atendimento nas telas que gravam itens dele e no descarte, quem abriu o prontuário, os avisos do Asaas do outro produto sem conteúdo e o pool Redis do chat; e (seções 17 a 29, a segunda leitura) a imagem do proxy do Docker na restauração, o endereço da IA fora do catálogo, o sanitizador do chat por lista de esquemas, as sessões antigas encerradas, o stream do chat parando com a clínica encerrada, o aviso do Asaas sem pedido guardado sem conteúdo, o token fora do relatório de CSP e do log, o PDF conferido pela estrutura, pagamento recusado em cobrança repassada, o portal com chave nova e paciente arquivado barrado, o convite de equipe em clínica inativa, o `/verificar/` sem cache e o mailing com médico inexistente |
| `check_resumos_aprovados.py` | o **resumo por IA aprovado aparece no atendimento** (1.20): aprovado e editado sim, pendente, recusado, apoio diagnóstico, de outro atendimento e de outra clínica não; nos dois tipos de atendimento; **fora do registro** — texto clínico e `content_hash` intactos —, e a secretária não abre |
| `check_busca_por_nome.py` | a **busca de paciente pelas palavras do nome** (1.20): em qualquer ordem e sem acento (`TRANSLATE` no banco, que não tem `unaccent`), cada palavra obrigatória, o número do prontuário com e sem zeros, a fronteira entre clínicas, e as três portas — agenda, busca rápida, lista — respondendo igual |
| `check_cep_na_edicao.py` | o **CEP novo troca o endereço na edição da ficha** (1.19.1): o preenchimento preserva só o que foi digitado **nesta tela** — a regra antiga, "só escreve em campo vazio", tomava a rua vinda do banco por escolha de quem estava na tela —, número e complemento da casa anterior saem, e o cadastro novo continua sem apagar a rua digitada antes do CEP |
| `check_confirmacao_unica.py` | **uma pergunta por ação**: a confirmação é o modal do sistema (`app.js::initConfirm`), e o `window.confirm` do `nd-inline.js` só vale em página sem o modal — os dois respondiam ao mesmo `data-nd-confirm`, e limpar avisos perguntava três vezes; varre templates e scripts atrás de `window.confirm/alert/prompt` novo |
| `check_estruturado.py` | a tela do prontuário estruturado: as **impressões** dentro da aba de hipóteses (o campo existia no modelo e não era desenhado — e o que vinha da consulta anterior era gravado invisível), **trazer tudo** da consulta anterior numa transação só, e **cada envio voltando para a sua aba** — com a varredura que impede uma aba nova de nascer sem dizer qual é |
| `check_leitura_retirada.py` | a **leitura de laudo pela IA saiu por inteiro** (1.18) e o resto da IA ficou: a caixa, o botão e as rotas `ler-laudo/` e `rascunho/` sumidos, o exame com PDF registrado sem nascer job nem com `run_extraction` forjado, `create_job` recusando o tipo aposentado, e o job antigo que ainda chegar ao worker — direto, pela mensagem velha da fila ou pela retomada — **cancelado com a explicação**; e as duas varreduras que valem para toda tarefa de IA: esquema fora de `ArtifactModel` e prompt sem tipo |
| `check_ia_reserva.py` | a **reserva de IA da instalação** (1.23): desligada não troca; ligada, o principal fora do ar (503) e o tempo esgotado passam para ela, com o artefato gravando **quem respondeu**; a resposta recusada pela validação **não** troca; a clínica com IA própria **nunca** recua; no chat, só antes da primeira palavra; o uso contado e na trilha sem chave nem conteúdo; a **vigilância** com um e-mail por falha e zerada na volta; e o console — chave cifrada que não volta à tela, ligar só verificada, desligar num clique |
| `check_chat_acoes_rapidas.py` | as **ações rápidas do chat** (1.24): os quatro cartões só na conversa com paciente e para quem já abre o chat, `type="button"` fora do formulário e sem `submit` no clique, rascunho preservado e sem duplicar, o texto estático e escapado no atributo, a mensagem pela view de sempre com a tarefa recebendo só identificadores, o prompt com a instrução de sistema acima do pedido e o nome desidentificado (provedor **simulado**), o recorte declarado em cada pedido, o atendimento intacto, nenhum campo nem migração novos, e o CSRF valendo |
| `check_chat_pergunta_unica.py` | a **pergunta do chat vai ao provedor uma vez só** (auditoria de 2026-10, A1): gravada como a view grava e montada como a tarefa monta — antes ela ia no histórico **e** no fim, e na conversa sem paciente virava a própria "pergunta anterior" da busca no manual; com e sem paciente, o id passando de `run_chat_turn` até `build_history`, e quem chama sem o id seguindo igual |
| `check_consultas_fixas.py` | **número de consultas que não cresce com o volume** (auditoria de 2026-10, D1/D2): documentos do paciente (`replaced_by` por linha) e agenda do mês (contatos por horário), medidos com N=2 e N=8 dentro de transação desfeita |
| `check_contato_em_portugues.py` | as recusas do **cadastro de contato** em português e uma vez cada (auditoria de 2026-10, B1): o `ModelForm` chama o `clean()` do modelo, que recusava em inglês — e o `check_idioma` não pegava |
| `check_sms_sem_repeticao.py` | a **nova tentativa do worker não repete mensagem que já saiu** (auditoria de 2026-10, C1/C2): a falha injetada **depois** do envio não manda a confirmação de novo nem mata o link do reenvio de documento, a falha **antes** dele continua sendo tentada de novo, e dois cliques continuam sendo dois envios — com a tarefa rodando a repetição de verdade e o provedor simulado |
| `check_tuss_uma_rodada.py` | **uma sincronização da TUSS por vez** (auditoria de 2026-10, C3): com a trava segura por outra conexão a rodada não chama a ANS nem se reagenda, sozinha roda e se reagenda como antes, e a trava é solta também quando a rodada estoura |
| `check_semana_em_lote.py` | a **agenda da semana carregada em lote** (auditoria de 2026-10, P2): a semana comparada **célula por célula** com `day_grid` dia a dia, num cenário com tudo que mexe na grade, e o número de consultas fixo (6, contra 31–33 antes) |
| `check_rotulos.py` | **todo campo escrito à mão tem nome para o leitor de tela** (auditoria de 2026-10, X1): varre os templates atrás de `<input>`, `<select>` e `<textarea>` sem `aria-label`, sem `<label for>` e fora de `<label>`; o título dos grupos de rádio ligado ao grupo; e o link sem destino do cabeçalho declarado botão |
| `check_cartoes_e_campos.py` | a **proporção das telas** (1.24.1): cartão `stretch-full` empilhado com outro volta à altura do conteúdo (regra no `neurodoc.css`, para as 24 telas que usam a classe), a receita emitida sem cartão esticado, e no **atendimento** o campo de texto com altura fixa e barra de rolagem em vez de crescer |
| `check_relatorio_pelo_sino.py` | o **relatório da IA aberto pelo sino** chega à tela do relatório (1.24.2): o aviso nasce como `ai_report`, o aviso antigo (`ai_job`) é redirecionado pela tela genérica, a genérica não aprova nem rejeita relatório (aprovar é a ponte que cria o rascunho do documento), o resumo segue na genérica, e a tela de espera diz que dá para sair |
| `check_chat_manual.py` | o **chat sem paciente responde pelo manual** (1.18): o índice traz o manual e a documentação técnica e deixa de fora plano de trabalho e histórico de publicação, a busca acha o trecho certo para pergunta de uso (com o radical: "exporto" acha "Exportar"), o trecho chega ao prompt com a fonte, a pergunta de seguimento acha pela anterior, a **conversa com paciente fica só com o prontuário**, e sem trecho o prompt manda dizer que não encontrou |
| `check_intervalos_e_ficha.py` | o **intervalo pontual** da agenda (o almoço, que não é o `buffer_minutes` nem um `ScheduleBlock`) recortando os **três** caminhos — a grade, a lista de horários livres e a validação da reserva —, as quatro recusas do formulário, a vigência que encerra em vez de apagar; a **naturalidade** nos três estados com catálogo do IBGE sugerindo e texto livre aceitando; e a **gaveta da ficha** no atendimento, sem formulário dentro |
| `check_aviso_de_horario.py` | o paciente avisado ao **marcar, remarcar e cancelar**: o `Local` sendo o endereço e não o nome da clínica, o telefone, a falta de endereço declarada em vez de escondida, os três eventos emitidos e consumidos, a idempotência (com volume criado antes, senão passa sobre lista vazia) e o aviso saindo pelo worker |
| `check_servicos_do_inquilino.py` | **IA, SMS e e-mail: a clínica usa o seu, e desligando volta ao padrão** — nos dois sentidos e nos três serviços, com as duas assimetrias deliberadas (desligar SMS com chave gravada é recusa, não retorno; configuração de IA pela metade cai no padrão em vez de quebrar), o corte por plano vindo antes da chave da clínica, e o **nome fantasia** editável sem que razão social e CNPJ saiam do lugar |
| `check_provedor_e_sms.py` | o **padrão da instalação**, que só quem não configurou o seu exercita: o provedor de IA vindo do console e não do `.env`, a verificação que acusa modelo aposentado, a chave lida pelo provedor em vigor, 410 virando "repetir não resolve" e 503 virando "tente de novo", a varredura que impede qualquer view de enviar mensagem de dentro da requisição, o canal indisponível que não se disfarça de paciente sem telefone, e o processo `app` continuando **sem** secret de egresso |
| `check_notificacoes.py` | a caixa de avisos: de quem se trata, para onde leva, quem recebe, "marcar todas" e **"limpar todas"** sem alcançar a caixa de outra clínica ou de outra pessoa, sem `GET`, com confirmação nos dois botões e sem apagar o pedido que o aviso apontava |
| `check_tipo_de_consulta.py` | trocar o tipo de um horário marcado: **só antes da chegada** (o tipo define o preço da cobrança no check-in), **a duração acompanhando o tipo** (encolher libera a célula na grade; esticar só onde cabe, e a recusa não muda nada; encaixe fora da grade; intervalo pós-consulta preservado), a trilha, a rota própria antes da genérica `<action>`, e a fronteira entre clínicas |
| `check_incluir_horario.py` | o botão **Incluir horário** ao lado do dia: o fim vindo da célula × quantidade e as células livres na grade, as recusas (já é atendimento, bloqueio de data, passado, meia-noite), a permissão de configurar **aquela** agenda, e o modal nas três visões |
| `check_excluir_horario.py` | o avesso: **Excluir este horário** no modal de marcar — o horário **some** da grade (`REMOVED_SLOT`, nunca "fechado", nem no mês) e **Incluir horário** no mesmo lugar o reabre em vez de recusar, o extra inteiro é apagado (incluir e excluir é desfazer), o caso relatado (incluir dois, excluir os dois, incluir de novo), só o que está livre fecha (ocupado, bloqueado, passado e inexistente recusados sem gravar), e a mesma permissão de Incluir horário |
| `check_bloquear_horario.py` | **Bloquear este horário**, ao lado de Excluir: a célula **fica** e conta como bloqueada no mês e na estatística (a excluída sai do total), liberar com um clique só o que o modal bloqueou (nem o de Configurar horários, nem o passado, nem o de outro médico), só o livre bloqueia, a fronteira; e a **duração que segue o tipo** nas consultas antigas — a migração `0007` encurta o retorno de 80 min liberando a célula seguinte, sem tocar no passado nem no encaixe, e a remarcação grava a duração do tipo |
| `check_um_envio_por_endereco.py` | **um envio por endereço, e não por contato**: o paciente com dois contatos de mesmo e-mail (caixa e espaço diferentes) ou mesmo celular (com e sem máscara) recebe o aviso de cancelamento, o lembrete e a lista da confirmação manual **uma vez**, registrado no contato do próprio paciente; o contato de outro endereço continua recebendo, e repetir o evento não reenvia |
| `check_idade.py` | a idade ao lado do nome: aniversário, meses abaixo de um ano, ano estimado com "~", e no atendimento **a idade na data dele**; o selo interno "versão N" fora do cabeçalho |
| `check_crm_em_outra_conta.py` | CRM já registrado em outra conta: a recusa em português e com o caminho (convidar a conta onde o registro está), **sem revelar o e-mail** de quem o tem, a unicidade intacta no banco e o convite por conta existente funcionando de ponta a ponta |
| `check_campanha_servidor_proprio.py` | **campanha só pelo servidor da clínica, em qualquer plano**: ativo sem host não conta, o plano não dá nem tira, as portas da tela recusadas no servidor e não só escondidas, o envio que perde o servidor no meio **pausando** em vez de recuar para a instalação, e o e-mail do dia a dia intacto |
| `check_logotipo.py` | o logotipo é o da organização **aberta**: o cache do navegador revalidado em vez de guardado por cinco minutos, o validador que carrega o inquilino, a revalidação com o `ETag` da clínica anterior que não pode dar 304, a varredura atrás de `max-age` novo em URL que não distingue o que serve, e nenhum template remendando o cache por conta própria |
| `check_despachante.py` | a outbox depois da auditoria de 2026-10-09: quem **perdeu a posse** do evento não roda o consumidor nem grava o desfecho, a posse conferida antes de cada consumidor, o consumidor **fora** de transação externa (o token existe para outra conexão antes do SMS sair), falha com nome no log, evento sem consumidor sem gastar tentativa, a idade do aviso pelo `created_at`, o lembrete que não sai para consulta cancelada ou remarcada **e continua saindo para a confirmada**, e o job de IA parado na fila retomado |
| `check_auditoria_lote1.py` | lote 1 da auditoria de 2026-10-09: o PDF de documento médico (a recepção **imprime o emitido** e não abre o rascunho, ninguém o remove pela lista de anexos, a coleta não o apaga, a migração pega o rascunho órfão), a finalização que não grava por cima do autosave, o reenvio com os dois links vivos, o `next` do MFA preso ao domínio, o formulário do portal preso à identificação que o abriu, e a entrega que não sai duas vezes |
| `check_auditoria_lote2.py` | lote 2 da auditoria de 2026-10-09: a IA recusada para quem perdeu o papel médico, a cópia velha da consulta que não desfaz o cancelamento, o DLR com a chave de quem enviou, "ERRO" com HTTP 200 virando falha, exportação vencida sem download e duplicada sem virar falha, o prazo de um dia da retomada de IA que ela mesma não adia, o texto livre que pede motivo para descartar, e a falha de assinatura **na trilha** com o documento ainda pronto para assinar |
| `check_modelos.py` | **modelos e emissão pela Conduta** (1.28): o catálogo do sistema sem exame repetido e **sem imagem em grupo de laboratório**; a lista só para o médico; criar com TUSS lido da linha, editar, copiar, excluir só por POST; o modelo alheio em 404 e o próprio na outra clínica; o conjunto abrindo **um pedido por categoria**; imagem sem indicação recusada sem gravar; em papel, número `PEX-`, PDF com paciente, exames, CID escolhido, **data de Brasília** e sem tarja, um PDF por documento nos Anexos; o texto **na conduta** depois do que havia (ou em **adendo** no finalizado, com hash intacto); assinatura digital, texto livre, cirurgia (`CIR-`), receita; e as recusas — limite da conduta, POST forjado, secretária, outra clínica, formulário genérico |
| `check_excluir_contato.py` | **excluir contato da ficha** (1.27): sem histórico de envio, sai do banco; com histórico, é **encerrado** pela validade que todo caminho de envio já respeita — some da ficha, do balcão, dos retornos e da gaveta, perde as autorizações, os links abertos são revogados, e não volta pela URL de edição; só `POST`, fronteira entre clínicas e entre pacientes, trilha sem dado pessoal |
| `check_boas_vindas.py` | a **clínica nova sabe que precisa de médico** (1.25): o e-mail de boas-vindas no cadastro, depois da via do contrato, com o aviso do perfil médico, o link de `PUBLIC_BASE_URL` (não do `Host:`) e IA/SMS **do plano**; o e-mail quebrado sem derrubar o cadastro; o **aviso permanente** no alto de `/app/` para todo vínculo enquanto não há médico ativo — link de Equipe só para o responsável —, sumindo quando alguém recebe o papel; e o artigo **Primeiros passos**, primeiro do manual, no sitemap e na página inicial sem trocar os cartões |
| `check_tuss_vigencia.py` | o **espelho TUSS** (1.30): a busca responde pela ativa **durante** a rodada, o honorário ligado a código não quebra nada, a substituída fica, conteúdo igual não cria release (nem apaga a ativa), a vigência lida pela data e gravada por código, e o rascunho da 1.29 retomado |
| `check_tiss_liberacao.py` | o **TISS e as três chaves** (1.30): os quatro planos, URL e menu em cada combinação, a matriz sem `READ_CLINICAL`, os **dez minutos** que pedem o segundo fator só na área TISS, configuração só de dono e gestor, operadora de outra clínica recusada no formulário **e no banco**, e o console (ligar com `LIGAR` e motivo, desligar num clique, liberar só com plano que inclua o TISS) |
| `check_forma_de_cobranca.py` | **particular ou convênio por atendimento** (1.30): sem escolha, a regra antiga e determinística; particular com convênio vigente cobra particular; convênio usa **aquela** cobertura; recusa depois do check-in; cobertura alheia recusada no serviço e no banco; `row_version` intacto; o painel em JSON só com convênio, final da carteira e vigência; outra clínica em 404 |
| `check_tiss_versoes.py` | **sete versões, sete pacotes** (1.30): manifesto SHA-256 e o XSD adulterado recusado, o namespace oficial, o **anexo do pedido reprovado** pelos motivos certos, XXE e DTD recusados, o domínio lido do XSD de cada versão (`05` até a 4.00.01, `23` depois), CNPJ alfanumérico, e as regras do credenciamento (registro ANS de seis dígitos, letra no CNPJ só na 4.03.00, versão histórica só com aceite) |
| `check_tiss_guias.py` | **a guia TISS** (1.30, Sprint 2): a consulta do check-in vinculada **sem recebível novo** e nunca em duas guias (serviço e banco), o preenchimento, as pendências, o código TUSS **na data do serviço**, o preço do contrato e o manual com motivo, `05` × `23` pela versão, fechar congela e a impressão segue o snapshot, revisão e cancelamento, indicação só do médico, a página sem prontuário, outra clínica em 404, GET sem efeito e a SP/SADT em duas folhas |
| `check_agenda_exames.py` | **agendas de exame** (1.30, Sprint 4): a polissonografia das 21h às 7h numa linha só e nos dois dias, a sobreposição recusada pelo serviço, pelo banco e com **duas conexões ao mesmo tempo**, encaixe, bloqueio, passado e 24 h, convênio alheio e vencido, o lembrete (versão velha calada, uma entrega por endereço), a realização com **uma** cobrança e nada inventado sem honorário, a guia do exame até o lote válido no XSD, as telas e fronteiras, o TISS desligado sem esconder a agenda, e **nenhuma vaga de médico** consumida |
| `check_periodicidade.py` | **formas de pagamento** (1.30): 20% só no anual, 5% no semestral, preço cheio no trimestral, as contas em centavos fechando (2 semestres e 4 trimestres = o ano), periodicidade desconhecida recusada no convite, o aceite gravando a forma, o total de 12 meses e o valor de cada pagamento daquela forma, a via por e-mail dizendo os dois, e o Gratuito sem valor |
| `check_tiss_lotes.py` | **lotes e XML** (1.30, Sprint 3): Consulta e SP/SADT nas **sete versões** contra o XSD de cada uma (nome do beneficiário só na 3.x, regime só na 4.x, CNPJ com letra só na 4.03.00, 8,2 até a 4.01.00), o anexo, namespace trocado, campo apagado e XXE recusados, o **hash** com vetor em ISO-8859-1 e recalculado do arquivo, o **plano** (100+1, limite da operadora, operadora, tipo, versão histórica, guia em versão antiga), a seleção que mudou não cria nada, o banco recusando guia em dois lotes e lote de 101, arquivo 0600 com os **mesmos bytes** ao gerar e baixar de novo, 23h30 local, falha registrada e repetida com o mesmo número, a tarefa e a retomada, envio/retorno/cancelamento/reapresentação, **nada vira pagamento**, ciclos 15–14 e bissexto, telas e fronteiras, e **duas conexões confirmando o mesmo plano ao mesmo tempo** |
| `check_lista_de_espera.py` | a **lista de espera** (1.31): a ordem (setas, levar à posição, fora da faixa, o vizinho **visível** no recorte do médico, sem buraco quando alguém sai), um paciente aguardando uma vez pelo serviço e pelo banco, **puxar** no modal (horário recusado preserva a espera, paciente trocado não a leva, a de outro médico não entra, a segunda puxada não marca outro horário), o caminho de sempre do modal intacto, secretária e médico, só POST, a fronteira entre clínicas nas rotas, nas opções e no banco, e a trilha sem nome |
| `check_migracao_atendimentos.py` | a **migração do histórico do iClin** (2026-11): as seções (Diagnósticos → impressões, Prescrição e Condutas → conduta, o resto no corpo), o casamento por número **e** nome ou por nome e nascimento, o corte e o dia já escrito aqui, o ensaio que não grava, o atendimento finalizado com o hash certo, **nenhum evento nem cobrança**, a repetição sem duplicar, o alerta nas observações uma vez, e o portal, a cópia da consulta anterior e a tela vendo o migrado |
| `check_cadastro_seguro.py` | o **cadastro seguro** (1.32): a lista descartável conferida antes de valer (formato, mínimo, queda de 30%, sentinelas, não-UTF-8) e gravada pela diferença, a falha que **mantém a anterior** e avisa o superadministrador, a pergunta com subdomínio, maiúscula e os liberados (bol.com.br em código, o do console), as portas de cadastro e de convite sem criar conta nem gastar convite, a trilha com o domínio e sem o endereço, a conta existente convidável; **CNPJ ou CPF** (válido, inválido, repetido, dígitos errados, as três restrições do banco, a via e as telas, a declaração sem o CPF); o **encerramento** avisando só o responsável, pela instalação, e a suspensão calada; e o console da lista |
| `check_autoria_e_conta.py` | **o que é do autor e o que é da conta** (revisão de 2026-11-02): emitir em papel e refazer como impressa só pelo médico que escreveu o rascunho; registro profissional, validação do CRM e segundo fator de quem atende em **mais de uma** organização recusados pela tela da clínica (valem na conta inteira), e quem atende só nela continua como antes. A revisão inteira — o que foi corrigido e o que ficou para decidir — está em `docs/homologation/revisao-2026-11-02.md` |
| `check_ia_o_que_vai.py` | **o que vai à IA** (1.32.2): o trecho de consanguinidade omitido em texto e em JSON (com e sem trema, negado ou não), a trava que não dispara mais por ele e continua disparando por doença rara, o apoio diagnóstico sem o campo estruturado, o pedido bloqueado pela política antiga refeito, a marca de omissão barrada no papel do relatório, e o prontuário que cabe — campo encurtado com a marca, o teto total do relatório declarado no recorte, e o chat com a medicação **antes** dos atendimentos |
| `check_revisao_grupo1.py` | o **primeiro grupo da revisão** (1.32.3): CNPJ alfanumérico cadastrando com as letras e sem virar CPF, SMTP próprio recusado em endereço privado com a tela sem o erro cru, timbre e nome do médico com marcação saindo como texto no PDF, redefinição de senha parando no limite com a mesma tela, `x@localhost` recusado, CPF mascarado para a operação, ficha arquivada fora da lista de espera, migrado do iClin fechando na data da anotação, total da guia acima do campo e caractere de controle virando recusa, encerramento com `error` e sem repetir, e a recusa do convite de equipe na trilha |
| `check_revisao_grupo2.py` | o **restante da revisão** (1.33) e os pedidos de 2026-11-03: segundo fator obrigatório (desligado, aviso antes do prazo, configuração depois, secretária livre, exportação pedindo o código), console pedindo o código nas ações graves e não no desligar, recusa do documento repetido sem dizer que é cliente e o limite do cadastro, conta descartável antiga indo ao login, CRM validado para o papel e a indicação clínica, a espera devolvida ao topo na troca de paciente, convênio vencido recusado e desfeito na remarcação, a nota do médico nas hipóteses, o tipo da consulta na grade e o mais recente no topo |
| `check_agenda_por_email.py` | a **agenda do dia seguinte por e-mail** (1.36): só os horários vivos de amanhã, em ordem, com a confirmação em português e o encaixe; quem recebe (médico ativo com a opção ligada; não quem desligou, o revogado, a secretária nem a clínica encerrada; a suspensa sim); o envio **pela clínica**, sem o vínculo do médico; uma vez por dia; o dia de Brasília às 23h30; a falha registrada sem repetir; a tela de desligar só do próprio médico, com a trilha; e o agendamento. Dentro de transação desfeita, com o envio interceptado, e também com o idioma desligado; e (2026-11-08) o HTML em **duas colunas** (horário; paciente com tipo e confirmação embaixo) — com quatro, o Gmail do celular cortava a da confirmação |
| `check_agenda_balcao_e_mes.py` | os **ajustes da agenda** (1.37): o balcão impresso (botão, cabeçalho só de papel, sem a coluna de ações), **desfazer a confirmação** — a única volta nova, `Confirmado → Agendado`, só por POST, no crachá do balcão e no modal, com a pergunta antes —, o mês com **um `td` vazio por dia de outro mês** e `dd/mm`, o ✓ do confirmado, quem fez **check-in pintado de azul** pelo `data-status` (a célula continua ocupada e clicável) e a falta riscada; e (1.38) os **agendamentos futuros na ficha** do paciente, do mais próximo, sem o passado, o cancelado e o de outro paciente |
| `check_pagamentos.py` | o **pagamento** (1.37): a lista de formas virando o rótulo gravado ("Outro: …" no limite da coluna, o texto livre antigo aceito, `other` lido como "Outro" na tela e na exportação), **várias formas num envio** — tudo ou nada, linha sem valor ignorada —, e **apagar o lançado errado**: saldo e status refeitos, a trilha com valor e forma e sem nome, recusado por `GET`, com id de outra cobrança, com estorno ligado e com repasse feito |
| `check_degustacao.py` | a **degustação do Completo** (1.35): a porta da vitrine (GET sem efeito, campo-armadilha), o aceite do **Gratuito** com a degustação como condição e a via dizendo até quando, o prazo na **meia-noite de Brasília** (23h59 conta, 00h00 não), os tetos de IA (só a pergunta do usuário, o chat que não grava, `create_job` e o resumo automático) e de SMS (só a chave da instalação), a escolha do médico recusando vínculo alheio, o **oitavo dia** pela tela, pelo worker e pela tarefa — escolhido mantido, os outros sem o papel, nada apagado, e-mail uma vez —, o aviso de véspera uma vez em duas rodadas, a conversão devolvendo os médicos e estender só em andamento. Cadastra de endereços de documentação, para não gastar o teto por IP dos outros roteiros |
| `check_processos.py` | os **processos e tarefas por instalação** (2026-11-03): o `entrypoint.sh` recusando número fora da faixa, vazio, letra e sinal (rodando a função no `sh`), o padrão 2 e 2, nenhum número fixo sobrando, as chaves chegando ao contêiner, o script sem CRLF, e os limites do `docker-stack.yml` cabendo os processos |
| `check_documentos_do_atendimento.py` | **"Documentos" no atendimento lista os do paciente** (2026-11-06): o deste atendimento marcado, o de outra consulta com o link para ela, o emitido pela ficha como "Sem atendimento", o de outro paciente fora; e **descartar o rascunho sem atendimento** volta aos documentos do paciente em vez de dar erro 500 depois de já ter apagado |
| `check_whatsapp_recepcao.py` | o **WhatsApp da recepção** (1.39): o telefone no formato do `wa.me` em dez formatos, o nome sem caixa alta, os **campos numa lista fechada** (o `{paciente.__class__}` não atravessa atributo, o desconhecido é recusado ao salvar), a mensagem com e sem endereço e a data de Brasília às 23h30, o contato do próprio paciente primeiro, a rota que redireciona com o texto inteiro e acentuado e grava a trilha **sem** telefone nem texto (cancelado, sem celular, outra clínica e POST recusados), o cartão em **todos os planos** com prévia e o padrão pré-preenchido, e o balcão com o botão só antes da chegada e **sem consulta por linha** |
| `check_portal_unissono.py` | o **pedido do portal pelos caminhos do sistema** (1.40): a receita no mesmo bloco da tela de emissão, com os itens do SNCR preenchidos e o formato da lista oficial (clonazepam → Notificação B, Keppra "simples" → RCE), o incompleto marcado no campo, a recusa da lista oficial voltando com o digitado, o completo virando a receita eletrônica com o uso contínuo booleano inteiro, o SNCR desligado como antes; a recusa só com motivo; a coluna "Por"; o relatório pela IA com o pedido vinculado, **desidentificado** ao provedor, a aprovação atendendo o pedido e o pedido recusado no meio intocado; e a fronteira |
| `check_primeira_e_seguimento.py` | **primeira consulta, seguimento e texto livre** (1.41): o hash dos finalizados recalculando igual (a evolução vazia não entra), os três botões e o valor desconhecido, a aba **Evolução** sem queixa nem história e com o resto, a primeira consulta ao lado, a finalização pedindo a evolução, a **troca** recusada quando esconderia texto, a **sugestão** (agenda antes do histórico), as duas portas e a secretária sem o botão; as **escalas no texto livre** voltando para `#escalas` e entrando na mesma série do gráfico; a evolução lida pela IA, pela exportação, pelo resumo, pela gaveta e pelo descarte; e o **código em casas** nas telas que o pedem |
| `check_resumo_do_caso.py` | o **resumo de todos os atendimentos** (1.42): o mais recente primeiro, pela posição na página; cada atendimento só com a sua medicação, hipótese, escala e adendo; os três tipos como na folha de um; o mesmo número de consultas com 2 e 8 atendimentos; a folha de um atendimento intacta e com o link; os botões nas duas telas e no celular; outra clínica, secretária, trilha, paciente sem atendimento e POST |
| `check_teleatendimento.py` | a **marca de teleatendimento** (1.43): nasce desligada e com o padrão **no banco**; marcar e retirar só por POST, sem mudar versão, situação, tipo nem horário, com a trilha e sem ser alternador; o concluído, o cancelado e a falta recusados; outra clínica em 404; a câmera na semana, no dia e no mês **só no botão do horário marcado**, o crachá no balcão, a ficha, o modal com um botão de cada vez; a caixa ao marcar; remarcar leva a marca e trocar o paciente a retira; e o e-mail da agenda dizendo por extenso, sem SVG |
| `check_teleconsulta_link.py` | o **teleatendimento por vídeo** (NeuroDoc 1.58 / ProntDoc 1.12.0): o link do vídeo exigindo a marca e fora da trilha, só `http`/`https` de até 500 caracteres (`javascript:`, texto solto e link enorme recusados, sem erro 500 pela tela), o envio pelo worker só pelo botão (link + orientações + endereço do termo, só ao e-mail do paciente), o nome da plataforma pelo domínio, a página pública do termo abrindo sem login, e as recusas (concluído/cancelado, outra clínica, sem link, sem e-mail) |
| `check_whatsapp_twilio.py` | o **WhatsApp pela Twilio da clínica** (2026-11-25), contra uma Twilio **simulada**: a assinatura do aviso pelo vetor da documentação e pelo SDK oficial (porta, token errado, parâmetro adulterado); nascer desligado; a tela só para quem configura, o token cifrado e fora da tela e da trilha, salvar sem virar "operacional"; a verificação (conta, número ONLINE, credencial trocada na Twilio); os modelos (aprovado, pendente, variáveis a menos); as quatro chaves; o lembrete no lugar do SMS, pela conta da clínica, sem texto livre nem nome de médico ou paciente, sem reenviar no mesmo evento; o aviso de status (repetido, fora de ordem, assinatura errada, outra conta, outra clínica, 413, GET); o isolamento entre clínicas; recusa, 503 e 401 no envio; o aceite revogado e o contato encerrado; o aviso de horário e o documento com o link `/d/`; a consulta periódica; o teste sem guardar o celular; a rotação da chave-mestra; e suspender, recolher e apagar |
| `check_lme.py` | a **LME do medicamento de alto custo** (2026-11-25, `documents/lme.py`, `documents/pdf/lme.py`): o modelo do Ministério travado por SHA-256 e com todo campo usado; a validação (cada item obrigatório, CNES/CNS/CPF, CID-10, os "sim" sem complemento, quantidade, sete linhas, texto que **não cabe** recusado, medicamento fora da lista aceito); o PDF **sem campos nem botões**, uma página, cada valor **dentro do retângulo** do seu campo pela posição do texto e as caixas certas marcadas; a **assinatura digital recusada no servidor** sem número gasto e com a trilha; o papel com número `LME-` e a data de Brasília; o envio por link recusado; as telas (aviso de sempre impressa, rascunho criado e recusado, sem "Assinar e emitir", botões na Conduta, na ficha e em Emitir documento, secretária e outra clínica de fora, "a partir desta" só do mesmo paciente, o genérico que não emite LME) e o preenchimento inicial |
| `check_cid11.py` | a **CID-11 ao lado da CID-10** (1.44): o código dizendo de qual classificação é, conferido contra as duas cargas inteiras; a planilha da OMS pelo SHA-256, sem o capítulo X, com a hierarquia e o residual que a OMS não traduziu; a busca **sem dizer o sistema continuando CID-10**, e uma classificação por vez; a tela de três abas; a hipótese nos tipos de atendimento com o POST antigo valendo; pacientes por diagnóstico nas duas; o rótulo nos documentos; a leitura estrita (curta, sem coluna, código repetido ou fora da forma não gravam nada); e a subida que não sobrepõe nem derruba |
| `check_contratacao.py` | o **checkout da Asaas** (1.46), com a Asaas simulada (ela recusa `localhost` no retorno): o corpo de cada período (pagamento único, sem assinatura, desde a 1.47), as recusas antes de pagar (e-mail descartável ou com conta, sem declarar a leitura), o worker abrindo o checkout, o webhook (token, repetição gravada uma vez), o convite emitido pelo pagamento e a clínica nascendo no plano pago, cobranças seguintes sem suspender nada, o console que só liga com o contrato 2.2, a vitrine e o FAQ nos dois estados, e a chave da API só no worker |
| `check_renovacao.py` | a **vigência por período e a renovação** (1.47, contrato 2.2): o primeiro período no aceite, a faixa só para o responsável nos trinta dias, a renovação **com aceite novo** (sem a caixa, 400; com ela, versão, hash e texto no pedido) e recusada fora da janela e com o checkout desligado, o segundo clique reaproveitando o pedido, o pagamento emendando o período no fim do atual, os e-mails de 30 e 15 dias e de vencida uma vez cada, **o Gratuito com dezesseis dias e não com catorze** (o médico mais antigo fica, os outros sem o papel) e a **volta** pela renovação, as clínicas sem período, de plano trocado e encerradas fora da regra, e o console (registro à mão, que devolve o plano a quem foi ao Gratuito) |
| `check_data_do_documento.py` | a **data do documento** é a da emissão (1.32.2): o rascunho e o emitido de uma consulta de dez dias atrás saem com a data de hoje |
| `check_intercambio_prontdoc.py` | os **achados do ProntDoc que valiam aqui** (intercâmbio de 2026-11-17, `docs/intercambio/`): a conduta anterior que acrescenta, recusar a IA com o prontuário alterado (e aprovar ainda não), o sino do apoio diagnóstico indo à aba de hipóteses, valor de exame com "%" passando, CID com id inexistente sem erro 500, "Analisar de novo" que pede análise nova quando o caso mudou, o finalizado sem análise nova e só de leitura, **todo** formulário do atendimento salvando o texto antes nos dois tipos, o Ctrl+S que não cai no primeiro formulário da aba, e a vitrine sem atestado nem "quem viu o quê" |
| `check_campanha_html.py` | a **campanha em HTML com CSS** (2026-11-22, `communications/email_html.py`): a limpeza (script, evento, `javascript:` com entidade e com tab, iframe, formulário, `object`, SVG, `meta` e `base`; CSS com `expression()` escrito com comentário, `url(javascript:)`, `@import`, `@font-face`, `-moz-binding` e `position`; a fuga de dentro do `<style>`; imagem só `https:`), o rodapé depois do corpo com cor própria e o nome escapado, a versão em texto com os links, o formulário (texto ou HTML, HTML que não sobra, teto do Gmail, gravado limpo), o envio em duas partes com o link de descadastro **de cada contato** nas duas e o HTML gravado por fora limpo de novo, a campanha só em texto como antes, e as telas — prévia com política própria e só emoldurável pelo site, outra clínica em 404, alteração só em rascunho e com trilha sem conteúdo, e o teste mandando o HTML; e os **cliques**: links do HTML e do texto trocados por `/c/<token>/` igual para todos, `mailto` e descadastro diretos, o destino sempre o gravado (sem redirecionador aberto), o mesmo visitante contando uma vez, robô, mensageiro, script e `HEAD` sem contar, prévia e teste sem contagem; e **excluir**: recusado enquanto envia, sem `GET`, outra clínica em 404, lista e links juntos, trilha só com os números e o link entregue respondendo 404 |
| `check_sncr_lista_de_pedidos.py` | a **lista curta de pedidos do SNCR** (2026-11-22): no painel no máximo `PEDIDOS_NO_PAINEL` pedidos comuns, os mais recentes, o **incerto sempre** — mesmo o mais antigo — com os botões de conferir, o link do histórico com o total; o histórico paginado, do mais recente, com os botões, página inválida sem erro; sem pedido, sem o link; o pedido de outro médico fora e a secretária sem acesso |
| `check_indicadores_por_tipo.py` | o **painel de indicadores** (2026-11-22): consultas atendidas por tipo pela agenda (check-in, em atendimento e concluído contam; falta, cancelado, futuro e outra clínica não), a **taxa de falta** com o check-in como atendido, a **receita por tipo** (primeira consulta, seguimento, retorno, cada procedimento pelo código TUSS, a consulta sem horário pela regra de honorário e sem nada em "sem tipo", cancelada, outro mês e outra clínica fora, **o total fechando com a receita por competência**, sem linha de procedimento para quem não cobra), a tela com os cartões e o quadro, e a **naturalidade** (Brasil só com cidade ou UF de nascimento, "Não informado" para o BR padrão vazio, célula pequena, UF de nascimento, CSV) |
| `check_editar_exame_diagnostico.py` | **editar o exame e o diagnóstico já lançados** (NeuroDoc 1.57 / ProntDoc 1.11.0): o lápis por linha como na medicação, mudar a certeza da hipótese (suspeita↔confirmada), a trilha só com o nome do campo e nunca o conteúdo, e as recusas — finalizado, secretária, outra clínica, item de outro atendimento |
| `check_portal_no_menu.py` | **o que chega pelo portal sai do sino** (2026-11-26): o pedido feito pelo `portal.submit` de verdade sem aviso, o grupo **Portal** no menu com Solicitações e Exames enviados e os contadores amarelos (o total é a soma), a secretária sem o grupo, a clínica B sem contar o pedido da A, e o item Assinatura sem acender na tela nova |
| `check_ia_propria_liga.py` | a **IA própria da clínica** (2026-11-26): o liga/desliga com os campos escondidos desligado, o endereço sem preenchimento automático e a chave com `new-password`, desligar guardando a chave e voltando ao padrão da instalação, e **Remover chave e configuração** apagando a linha inteira só por POST, só para quem configura, na trilha sem a chave e sem tocar a outra clínica |
| `check_integracoes_liga.py` | **SMS e e-mail da clínica** (2026-11-26): os três liga/desliga (SMS, servidor da clínica, remetente por médico, com id próprio por médico) e os blocos escondidos desligados; **remover** a chave do SMS (o nome da mensagem, o e-mail e o texto do WhatsApp intactos), o servidor de e-mail da clínica (de volta ao padrão, sem tocar o SMS) e o remetente do médico (só o dele; o de outra clínica em 404); só por POST, só para quem configura, trilha sem segredo, a outra clínica intacta; e desligar sem remover guardando a chave |
| `check_desfazer_checkin.py` | **desfazer o check-in** (2026-12-01): volta a "Agendado" com a cobrança da chegada **apagada** (não cancelada, que ficaria presa ao horário), a trilha sem nome, e depois trocar o paciente e o tipo, refazer o check-in **com o valor recalculado** e cancelar; a cobrança de zero se desfaz; as recusas sem mudar nada (pagamento — e a tela levando à cobrança —, ajuste, repasse, nota fiscal, atendimento aberto, em atendimento, agendado); `unconfirm` não serve de atalho; a recusa de cancelar em português com o caminho; só POST, outra clínica em 404, o botão no balcão e no modal |
| `check_autorizacoes_na_agenda.py` | as **autorizações por canal** no modal de marcar (2026-12-01): no pré-cadastro o WhatsApp com data e procedência e só com telefone, e-mail e SMS como antes, tudo desmarcado sem autorizar nada e o modal antigo pela caixa única; no paciente cadastrado o estado sem telefone nem e-mail na resposta, outra clínica em 404, aplicar no contato do próprio paciente (o do parente intacto), desmarcar o WhatsApp preservando a data do aceite, a trilha sem dado pessoal, nada sem o estado carregado **daquele** paciente, horário recusado sem mudar autorização, paciente sem contato sem erro; e o WhatsApp no lugar do SMS na entrega |
| `check_unidade_unica_igual.py` | **a clínica com uma unidade não vê diferença nenhuma** (regra UN-01 de `docs/specs/2026-12-02-unidades.md`, escrito e rodado sobre o código de **antes** das unidades): o timbre do PDF (inclusive a clínica que nunca abriu a identidade, sem o bloco da clínica), o emitente do SNCR, o aviso de horário por e-mail e SMS, o botão WhatsApp, o `{{1}}` do Twilio e a declaração, com a identidade preenchida, vazia e ausente — roda a cada entrega das unidades |
| `check_unidades_fundacao.py` | a **fundação das unidades** (Entrega 1, 2026-12-02): uma principal por clínica com o lugar da identidade, nenhuma linha que precisa de unidade sem ela, o banco recusando segunda principal, principal arquivada, nome repetido e — nas dez tabelas — **unidade de outra clínica** (chave composta, até por `UPDATE`); o carimbo do `save()` (o atendimento pelo horário, o documento pelo atendimento, a retificação pelo original, a cobrança pela origem, férias sem unidade); a principal criada na primeira leitura e o espelho da identidade (o logotipo sozinho não copia); o aviso, o WhatsApp, a declaração, o timbre e o SNCR com o endereço **da unidade do horário**; o **feriado municipal** pela cidade da unidade; a **grade que cruza outra** recusada na tela; e o **"Sem prazo"** publicando |
| `check_unidades_cadastro.py` | o **cadastro das unidades** (Entrega 2, 2026-12-02): a tela só do responsável (secretária em 404) e o item no menu; criar com nome repetido em outra caixa, CNPJ de **outra raiz** e CNES torto recusados no campo, e a filial com a **mesma raiz digitada com máscara** aceita e gravada sem ela; a trilha sem o endereço; o **limite do plano** (três no Completo, uma no Básico, a quarta recusada pela tela e pelo serviço, arquivar libera, reativar acima do limite recusado, o desvio vencendo o plano); trocar a **principal** levando o endereço à identidade da clínica, a principal e a unidade com grade ou horário não se arquivando com o motivo, editar a principal pela tela; **onde atua** (uma, todas = nenhuma, de outra clínica recusada) sem restringir acesso; a **unidade atual** (seletor só com duas, POST e nunca GET, id de outra clínica ignorado, `next` de fora ignorado, a troca de clínica a esquecendo, o padrão de quem atua numa só); e o nome **"Clínica — Unidade"** só com duas ou mais |
| `check_unidades_agenda.py` | a **agenda por unidade** (Entrega 2): a grade de cada unidade só com as regras dela e a célula dizendo de qual é; a grade que cruza a de **outra unidade** recusada dizendo qual; **"Substituir" numa unidade sem encerrar a outra**; a célula decidindo o lugar da marcação, o encaixe na unidade de quem marca, **remarcar trocando o lugar**; incluir e excluir horário com a unidade, férias do médico; a semana, o dia e o balcão com o seletor, o "todas" preservado na navegação e o nome da unidade nas células; o médico que atua só numa fora da agenda da outra; Configurar horários pedindo a unidade e gravando a escolhida; a clínica de uma unidade sem nada disso; e o **feriado municipal** sugerido pela cidade da unidade em que o médico tem grade |
| `check_unidades_papel.py` | o **papel e as mensagens por unidade** (Entrega 2): o aviso de horário, o WhatsApp da recepção e o `{{1}}` do Twilio com **"Clínica — Unidade"** e o endereço e o telefone da unidade do horário, e a clínica de uma unidade com o nome de sempre; o atendimento aberto fora da agenda e o documento sem atendimento **na unidade atual**, o documento de um atendimento na unidade dele, com o timbre dela; e o **CNES da unidade** na LME |
| `check_unidades_relatorios.py` | **financeiro, relatórios, TISS e exames por unidade** (Entrega 3, 2026-12-03): a cobrança com a unidade da origem; o filtro do Financeiro (sem nada a clínica inteira, com a unidade só ela, id de outra clínica ou ilegível = todas, **a sessão intacta**), o detalhe da cobrança; as duas planilhas recortadas com "Unidade" na última coluna; os Indicadores (receita, caixa, atendidos, pacientes, receita por tipo, faltas) e o aviso da tela com a carteira da clínica; o Dashboard (carteira de quem passou pela unidade, unidade de outra clínica ignorada, **mailing igual com e sem unidade**); o acervo; o TISS (o credenciamento da unidade, o de qualquer, **o de outra unidade nunca sozinho**, a guia sem unidade como antes, o formulário só com unidades desta clínica); o equipamento com unidade; e a clínica de uma unidade sem seletor nem coluna nova |
| `check_lme_cadastro.py` | **CNES e CNS no cadastro** (2026-12-03): o dígito do CNS (provisório e definitivo, com máscara; dígito errado, 14 dígitos, começo inválido e vazio recusados); o CNS no registro profissional pela Equipe gravado só com os dígitos, sem derrubar a validação do CRM e sem o número na trilha; o CNES na Identidade gravado na unidade principal (torto recusado, com pontuação aceito, a secretária fora); a LME abrindo com os dois; e a primeira LME do **próprio** médico ensinando o cadastro vazio, sem sobrescrever o que já está lá, com o cadastro vencendo a última LME |
| `check_unidades_endurecimento.py` | **o endurecimento das unidades** (Entrega 4, 2026-12-03): a coluna `unidade` obrigatória no banco nos cinco modelos em que o lugar sempre existe e anulável nos outros cinco, o banco recusando o nulo por `UPDATE`; o carimbo do `save()` e o formulário do equipamento sem o campo ainda gravando na principal; a **tela de Identidade** abrindo com o lugar da principal, gravando nela com a trilha da unidade (nomes dos campos, sem valores) e **sem escrever o lugar no perfil**, o e-mail inválido sem gravar, salvar sem mudar sem trilha nova; e o perfil editado à mão sem mudar o aviso de horário |
| `check_escalas_catalogo.py` | as **escalas clínicas** (1.71): só escalas livres ativas e as protegidas fora sem apagar o registro antigo (e o POST delas em 404); as contas conferidas com casos à mão (ALSFRS-R com 5a **ou** 5b, SARA com a média dos lados, FTM, CHA₂DS₂-VASc, HAS-BLED, ABCD²); a **EDSS** sugerindo pelo formulário de Kurtzke e gravando o passo do médico; a versão e o texto da opção no registro; o gráfico com a direção e as escalas do roteiro; a gaveta com busca e subáreas; e a **vitrine** contando pelo catálogo, sem citar escala que saiu |
| `check_pwa.py` | o **aplicativo instalado (PWA), Etapa 1** (2026-11-27, `base/pwa.py`): `/app/` levando à tela inicial de cada papel (era 404 depois do login), o manifesto com `id` e os atalhos que os quatro papéis abrem, `/sw.js` na raiz e sem cache, o worker tratando só navegação `GET` de `/app/` e `/accounts/` e guardando **só** a `/offline/` (nunca uma tela do sistema), o botão de emergência `PWA_SERVICE_WORKER=False` servindo um worker que se apaga, a `/offline/` sem script nem arquivo externo e `noindex`, o manifesto e o worker fora das telas do paciente, e o artigo `instalar-app` no sitemap, no menu e no login |
| `check_push.py` | os **avisos no celular** (PWA Etapa 2, 2026-11-27): a cifra **byte a byte** contra o exemplo da RFC 8291 e o aparelho abrindo o que o servidor cifrou; a assinatura VAPID conferida com a pública, `aud` só a origem, prazo nas 24 h da Apple; o par gerado uma vez e cifrado; a inscrição só para serviço conhecido (`http`, porta, usuário, servidor interno e domínio parecido recusados) e chave válida, passando para quem entra no aparelho, dez por pessoa; as rotas só `POST`, com CSRF, cada um com os seus aparelhos, trilha sem o endereço; o disparo depois do commit (sino, equipe sem quem mandou, sem quem está on-line e uma por conversa a cada dois minutos, portal só para quem lê prontuário); o corpo aberto dizendo **só o tipo**; 404/410 apagando, cinco falhas apagando, endereço fora da lista sem `POST`; o worker do aparelho abrindo só endereço do site; **Sair** tirando só aquele aparelho; e `PWA_PUSH`/`PWA_SERVICE_WORKER` calando tudo |
| `check_comunicados.py` | os **comunicados do console** (2026-11-27): a propaganda travada abaixo de `CONTRATO_COM_PROPAGANDA` e, liberada, só para a clínica cujo **último** aceite a prevê; a validação (título e texto com teto, link só do próprio site, plano, clínica e papel); os destinatários (vínculo ativo, encerrada fora, suspensa só no aviso, cada filtro); o console só com o segundo fator, a prévia sem gravar, enviar pedindo o código recente, a trilha sem o texto; o envio com uma linha no sino por vínculo, o celular com título e começo do texto, sem repetir; e a página escapada, só para quem recebeu, chegando pelo sino |
| `check_exames_da_consulta_anterior.py` | os **exames da consulta anterior** (2026-11-26): um item por exame com data e tipo, aceitar **vincula** (nenhum `ExamResult` novo, a IA lendo os mesmos), recusar não, aceitar duas vezes não duplica; a tela e os dois resumos mostrando o trazido e a consulta de origem; de retorno em retorno, o recusado não volta e o que já está não vira item; id de exame de outro paciente não vincula e o banco recusa exame de outra clínica; retirar só o vínculo, só por POST, recusado no finalizado, para a secretaria e para outra clínica; e o descarte do rascunho levando os vínculos |
| `check_precadastro_e_livres.py` | o **nascimento no pré-cadastro** e os **livres por tipo** (NeuroDoc 1.57 / ProntDoc 1.11.0): a data informada no pré-cadastro gravada com o motivo "a completar na recepção" retirado (e mantida sem data), e as estatísticas do mês trazendo quantas consultas de cada tipo cabem no tempo livre |
| `check_compressao.py` | a **compressão do HTML na saída** (2026-11-20, `base/compressao.py`): a vitrine comprimida para quem aceita gzip e inteira para quem não, descomprimida igual e com o nonce da CSP batendo com o cabeçalho; `Vary: Accept-Encoding`; stream (SSE do chat) e download nunca comprimidos; imagem, PDF e resposta curta intactos, com o ETag forte preservado; JSON, CSV e SVG comprimidos; e o middleware antes de todos os que mexem no corpo |
| `check_telas_lentas.py` | o **registro de telas lentas** (2026-11-20, `base/lentidao.py`): resposta rápida não grava; lenta grava a rota pelo nome, o método, o status, o tempo e as consultas, e **nunca** o endereço nem a busca; stream não entra, limite 0 nem mede; falha ao gravar não derruba a resposta; uma tela de verdade entra com a rota; a limpeza de 30 dias e o resumo por rota; o console em 404 para anônimo, não superusuário e superusuário sem o código; e o middleware depois dos estáticos |
| `check_operadoras_ans.py` | o **catálogo de operadoras da ANS** (1.30): zero à esquerda, acento, colunas faltando, lista curta que não grava, a que sai fica inativa e não apagada, a busca por palavras e pelo registro sem os zeros, e a rota |
| `check_instalacao.py`, `check_super.py` | instalação limpa e console |

Ao mexer em preço ou plano, `check_landing.py`, `check_planos.py` e
`check_periodicidade.py` são obrigatórios — o primeiro confere que cada
forma de pagamento fecha a conta e que o número anunciado é o do catálogo.

## 7-A. Versão do produto

**`base/version.py`.** `VERSION` é a versão do produto — o primeiro deploy
é a **1.0**. Não confundir com `RELEASE_ID`, que é o SHA do commit
publicado: aquele identifica um *build* e muda a cada publicação; este
identifica o *produto* e é o número que aparece num chamado de suporte,
numa nota de versão e num contrato.

Maior quando quebra algo para quem já usa; menor quando entra
funcionalidade sem quebrar. Correção sem funcionalidade nova não mexe em
nenhum dos dois — o `RELEASE_ID` já a identifica.

Aparece no rodapé do aplicativo e da página pública (`nd_versao`, do
processador de contexto), em `/instalacao/` ao lado do build, no retorno
do `operational_ping` e na saída do deploy. O módulo não importa nada de
propósito: `ops/deploy.py` roda no host, fora do Django.

## 7-B. Exportação do acervo

**`/app/reporting/acervo/`**, no menu de administração da clínica. É o que
cumpre a cláusula 13.1 do contrato de adesão — obter os dados em formato
de uso comum — e sai só em **Markdown e JSON**:

- **JSON** para levar a outro sistema: estrutura preservada, inclusive as
  listas (contatos, convênios) que não cabem numa célula.
- **Markdown** para ler: o cadastro vira uma ficha por paciente, e o
  prontuário vira um documento agrupado por paciente e em ordem de data,
  com o texto de cada anotação. Tabela com uma coluna de vinte mil
  caracteres é tecnicamente uma exportação e praticamente ilegível.

Reaproveita o motor de `reporting` inteiro: fila no worker, arquivo
privado com 0600, expiração em 24 h, trilha de auditoria.

**Quem pode.** A capacidade é declarada **por relatório**, em
`reporting/apps.py`, e conferida em `request_export` — não na view, porque
o nome do relatório chega pelo POST. O cadastro exige
`MANAGE_ORGANIZATION` (só o dono, que é a CONTRATANTE do contrato); o
acervo clínico exige `MANAGE_ORGANIZATION` **e** `READ_CLINICAL`, porque
um dono que não é médico não abre prontuário na tela e não pode baixar
todos num arquivo. Recusa entra na trilha como `reporting.export_denied`.

## 7-C. Consulta recente no portal

**`documents/portal_retorno.py`.** O portal público recebe pedido de
receita, relatório e exame — os três são ato médico. Duas normas do CFM
sustentam a recusa, e elas se encaixam:

- **Código de Ética Médica** (Res. CFM nº 2.217/2018), **art. 37**: é
  vedado prescrever "sem exame direto do paciente, salvo em casos de
  urgência ou emergência e impossibilidade comprovada de realizá-lo". O
  **parágrafo único** remete o atendimento a distância à regulamentação
  do CFM.
- **Res. CFM nº 2.314/2022, art. 6º, § 2º** — a regulamentação que o
  parágrafo único anuncia: consulta presencial com o médico assistente
  "em intervalos não superiores a **180 dias**".

**O prazo não é configurável, e isso é a decisão.** Ele é o da norma —
`PORTAL_RECENT_VISIT_DAYS = 180`, em dias e não em meses de calendário,
porque seis meses dão 181 a 184 dias e seriam mais permissivos que o texto
citado. Um prazo configurável faria a tela de bloqueio citar uma resolução
que diz 180 dias logo acima de um prazo que a contraria, com o paciente
lendo as duas coisas na mesma folha.

**O que se escolhe é barrar ou não:**

| Onde | Campo | Estados |
| --- | --- | --- |
| Identidade da clínica → portal | `ClinicProfile.patient_portal_requires_recent_visit` | sim / não (padrão **sim**) |
| Fila de solicitações do portal | `Membership.patient_portal_requires_recent_visit` | sim / não / **nulo** = seguir a clínica |

A escolha do médico que atendeu vence a da clínica — é dele a
responsabilidade do art. 37. Nulo é um terceiro estado, e é o que permite
o responsável mudar o padrão e a mudança valer para quem não se
manifestou. **Não barrar não impede ninguém de prescrever:** o pedido
chega à fila como qualquer outro, e a decisão continua do médico.

**O envio de laudo de exame não passa por ela** (1.16, `documents/portal_exames.py`): mandar o resultado de um exame não é pedir ato médico. Por isso a identificação de quem é barrado não é mais descartada — o pedido continua recusado nas três portas, e a mesma sessão abre `/solicitacoes/<slug>/exames/`. Detalhe em `docs/homologation/exames-pelo-portal.md`.

Conta **qualquer** atendimento, inclusive em rascunho — rascunho significa
que o médico abriu a ficha durante a visita. Confere em **três portas**:
identificação, abertura do formulário e envio; a do envio existe porque
entre abrir a sessão e enviar cabe o médico mudar a opção.

`check_portal_retorno` cobra a fronteira exata (180 passa, 181 não), a
precedência das escolhas, as três portas, e que a tela **cite as duas
normas com a redação que consta nelas** — inclusive uma asserção contra a
exceção inventada "emergência comunicada ao CRM", que o art. 37 não tem.

## 7-D. Chaves que se viram sem deploy

**`base.models.InstallationSettings`** — uma linha só, e a tela é
`/instalacao/operacao/` (superusuário com MFA). Duas chaves moram nela:

| Chave | O que faz |
| --- | --- |
| `ai_provider`, `ai_model`, `ai_base_url` | O provedor de IA **padrão**, de toda clínica que não configurou o seu. Com a verificação que pergunta ao provedor se o modelo ainda existe |
| `ai_reserva_*` | O provedor de IA **reserva** (1.23): provedor, modelo e **chave cifrada no banco**, gravados no console. Responde sozinho quando a chamada ao principal **falha** — só para quem usa o padrão da instalação, nunca para a clínica com IA própria, e nunca quando a resposta chega e é recusada pela validação. Nasce desligado, liga só verificado, e cada uso entra na trilha (`ai.reserva_usada`) e na proveniência do artefato. Ver `ai/providers/__init__.py::reserva_utilizavel` |
| `ai_base_url_allowlist` | Endereços de API que a instalação libera **além** do catálogo, para provedor de IA próprio (Ollama, vLLM). Vazio = só o catálogo |
| `documents_gc_dry_run` | Ensaio da coleta semanal de arquivos apagados. `True` conta e registra sem apagar |

**Por que o provedor de IA entrou aqui, e é o caso mais caro dos três.**
Ele morava no `.env`, e em 2026-08-26 a NVIDIA aposentou o modelo
apontado lá: `410 Gone` em toda chamada. Ficou **quarenta dias** assim,
porque não havia tela mostrando o padrão, nem verificação conferindo-o
contra o catálogo do provedor, e trocá-lo exigia republicar. Quem pagou
foi a segunda clínica — a única que depende do padrão, por não ter chave
própria. `ai/providers/catalog.py` já avisava, por escrito, que digitar
identificador de modelo é a forma mais comum de a IA falhar em produção;
a tela **da clínica** foi construída para evitar isso, e o padrão da
instalação ficou de fora.

**Vigiado de hora em hora desde a 1.23** (`ai.tasks.vigiar_ia_da_instalacao`):
a verificação que só rodava no botão passou a rodar sozinha, e manda e-mail a
todo superadministrador na passagem para a falha (e uma vez por dia enquanto
durar). Foi a peça que faltou nos quarenta dias.

**A chave do principal não se edita no console, e isso é desenho e não esquecimento.**
Ela é credencial, mora em secret, e o processo `app` não recebe nenhuma
(§2). Quem pode trocar o modelo não precisa poder ler a chave — e é por
isso também que a verificação é **tarefa do worker**: a tela não tem como
perguntar ao provedor. Ver `docs/homologation/padrao-da-instalacao.md`.

**O `.env` semeia, o banco decide.** `AI_BASE_URL_ALLOWLIST` e
`DOCUMENTS_GC_DRY_RUN` valem para criar a linha na primeira vez; depois
disso quem manda é o console, e mexer no `.env` não muda mais nada. A tela
diz isso com todas as letras — regra dessas, descoberta por tentativa,
custa uma madrugada.

**Por que no console e não só no `.env`.** Não é conveniência: é que
*desligar demorava*. Uma trava que só se solta editando arquivo, regerando o
runtime e republicando não serve de freio de emergência — e as duas são
exatamente isso.

**A assimetria é deliberada.** Voltar a coleta ao ensaio é **um clique**:
parar de apagar é a direção segura, e uma pergunta a mais ali custaria o
tempo que importa. Autorizar o apagamento exige digitar `APAGAR` e escrever
o motivo, que vai para a trilha — do outro lado há arquivo clínico que não
volta. `check_decisoes.py` cobra as duas direções.

## 7-E. Como o produto aparece na busca

**`base/seo.py` é o catálogo, e dele saem quatro coisas ao mesmo tempo:**
o `<title>` padrão e a `description` de cada página, o
`<meta name="robots">` de **todas** elas, as linhas do `sitemap.xml` e o
grafo JSON-LD. Fonte única pela mesma razão dos preços — e por uma a
mais: um sitemap que anuncia página marcada `noindex` é o erro clássico
do gênero, e com as duas coisas lendo a mesma lista ele não tem onde
nascer.

**As páginas de entrada da busca** (2026-11-18, trazidas do ProntDoc): `base/paginas_seo.py` tem nove áreas da neurologia (`/neurologia/<slug>/`) e nove recursos (`/recursos/<slug>/`), num template só (`onboarding/tematica.html`); o catálogo as monta em `_DINAMICAS`, e elas entram no sitemap, no JSON-LD (com `FAQPage` das perguntas visíveis) e no `llms.txt`. Toda frase descreve o que o produto faz; título até 70 e descrição de 70 a 175 caracteres. O NeuroDoc é de neurologia e neurocirurgia: as outras especialidades vão ao ProntDoc (`content.PRONTDOC`), na vitrine, nas páginas e no rodapé.

**A lista é de permissão.** `PAGINAS` enumera o que pode ser indexado —
a raiz, a ajuda, os 24 artigos do manual, as perguntas, o contrato e o
formulário de verificação em branco. **Tudo que não está lá sai
`noindex, nofollow`**, inclusive `/verificar/<token>/`, que mostra tipo
de documento, médico e data. Rota nova nasce privada; escrita ao
contrário, a primeira a vazar seria a que ninguém lembrou de listar.

**O `<title>` não mora em `partials/head.html`.** Morava, e não
funcionava: aquele arquivo entra por `{% include %}`, e **bloco não
atravessa include** — toda página do produto serviu
`<title>NeuroDoc</title>` a vida inteira, inclusive a de vendas, que
declara o próprio título três linhas acima. Agora o `<title>` está no
`<head>` de cada shell (`base.html`, `base_auth.html`,
`base_public.html`), onde o `{% block title %}` do filho chega, com o
catálogo de padrão.

**Endereço absoluto vem sempre de `PUBLIC_BASE_URL`**
(`seo.absoluta`), nunca do `Host:` da requisição — que é um cabeçalho do
cliente, e com ele um pedido forjado faria a página declarar que o
original está em outro domínio.

**O JSON-LD precisa do nonce.** `script-src` não tem `unsafe-inline`, e
a política aplicada não distingue um bloco de JSON de um bloco de código:
sem `nonce="{{ nd_csp_nonce }}"` o navegador descarta o grafo inteiro em
silêncio.

**`robots.txt`, `sitemap.xml`, `favicon.ico`, os ícones do aplicativo
instalável, `site.webmanifest` e o cartão do Open Graph são servidos na
raiz** por `base/seo_views.py`, e não por `{% static %}`: o estático vai
para `/static/<sha>/`, e esses endereços não podem mudar a cada
publicação — o navegador pede `/favicon.ico` sem ler o HTML, e o WhatsApp
guarda a imagem do cartão pela URL.

**Os ícones são gerados, não desenhados à mão.**
`python scripts/gerar_icones.py` escreve `static/brand/` inteiro de uma
geometria só; o resultado vai versionado. Duas variantes da mesma marca,
e a razão é tamanho: em 16 px o traçado de pulso some no antialiasing, e
por isso o `.ico` e o SVG da aba levam só o monograma.

**Subdomínio volta ao domínio principal, só na vitrine** (2026-11-04,
`base/middleware.py::HostCanonicoMiddleware`): o roteador aceita
`*.neurodoc.app.br` de propósito (DEC-15), e `www.` servia o site inteiro.
O catálogo e os arquivos da raiz pedidos por subdomínio saem com **301**;
`/app/` e o resto, não — o cookie de sessão é host-only. O mesmo middleware
põe `X-Robots-Tag: noindex` em tudo fora do catálogo (o PDF não tem onde
levar `<meta>`), menos `/static/`. Toda página pública declara `hreflang`
`pt-BR`/`x-default` e tem **um** `<h1>`. `/llms.txt` e `/llms-full.txt` (o
manual inteiro) saem das mesmas fontes da vitrine.

`GOOGLE_SITE_VERIFICATION` e `BING_SITE_VERIFICATION` no `.env` emitem as
meta tags do Search Console e do Bing Webmaster. Vazio não emite nada. Detalhe e homologação em
`docs/homologation/seo.md`; o roteiro é `check_seo.py`.

## 7-F. O que a IA devolve: forma e conteúdo

> **A leitura de laudo anexado saiu na 1.18.** Em uso real ela falhou mais
> do que leu — de cinco pedidos em produção, três falharam e nenhum valor
> chegou ao prontuário. Saíram a caixa do formulário, o botão, as rotas, a
> tela do rascunho, as duas tarefas do grafo e os esquemas delas; os dois
> valores ficam em `AIJobKind` porque há histórico no banco
> (`ai/models.py::TIPOS_APOSENTADOS`), e o que chegar ao worker é
> cancelado com a explicação. **A lição abaixo continua valendo** para as
> tarefas que ficaram — resumo, apoio diagnóstico e relatório —, e as
> varreduras dela moram agora em `check_leitura_retirada.py`.

**`ai/schemas.py` é o contrato de saída, e ele distingue duas coisas que
pareciam uma.** **Forma** é como o modelo serializou — lista no lugar de
texto, `null` no lugar de `""`, número sem aspas. **Conteúdo** é o que o
prontuário não pode deixar de cumprir: faixa de referência vinda do
laudo, nada de probabilidade numérica, nenhum marcador de
desidentificação no papel.

`ArtifactModel`, base de todo esquema, normaliza a **forma** antes da
validação; os `field_validator` rodam em modo `after` e guardam o
**conteúdo** exatamente como antes. Misturar as duas custou caro nos dois
sentidos possíveis: em 2026-10-05 uma leitura de laudo inteira — trinta e
um analitos corretos — foi descartada porque `unreadable_sections`, o
campo que diz o que **não** foi lido, voltou `[]` em vez de `""`.

Três regras saem daí; as duas primeiras têm varredura em
`check_leitura_retirada.py`:

- **esquema novo herda de `ArtifactModel`**, inclusive o aninhado — o
  campo fora de forma costuma estar dentro da lista, não ao lado dela;
- **prompt novo declara o tipo de cada campo.** Dos seis prompts, os dois
  únicos que não declaravam eram os dois de leitura de documento, e eram
  os dois que nunca tinham tido um sucesso;
- **`response_format: json_schema`** vai junto do pedido nas tarefas de
  `STRUCTURED_OUTPUT_TASKS`, com recuo se o provedor recusar o parâmetro:
  "suporta `json_schema`" é propriedade do modelo, não do provedor. O
  conjunto está **vazio** desde a 1.18 (as duas que pediam eram as
  leituras de laudo); o mecanismo ficou para a próxima.

**Recusa é explicada em dois lugares, e os dois são necessários.** O
médico lê a mensagem em português na linha do exame; `failure_diagnostics`
no `AIJob` guarda qual campo, que tipo veio e que tipo se esperava. Ele
**não** guarda a resposta crua, de propósito: o que falta ao diagnóstico
é a forma, não o conteúdo, e guardar conteúdo clínico criaria um depósito
novo com retenção e acesso próprios para pensar. Detalhe em
`docs/homologation/leitura-de-laudo-por-ia.md`.

## 7-G. O que é do inquilino, e o que é da instalação

Três serviços externos seguem a **mesma cadeia**, e vale conhecê-la antes
de mexer em qualquer um: **médico → clínica → instalação** para o e-mail
(`communications/email.py::resolve_sender`), e **clínica → instalação**
para SMS (`smsdev.resolve_api_key`) e IA (`ai/providers/get_chat_model`).

A regra em uma frase: **a clínica que configurou o seu fala com o
contrato dela; a que desligou volta ao padrão, e não fica sem o
serviço.** Desligar é dizer "usem o de vocês", não "não usem nenhum".

Duas assimetrias, e as duas são decisão:

- **desligar o canal de SMS com chave gravada é recusa**, não retorno ao
  padrão: a clínica que desliga o SMS está dizendo "não mande SMS". Sem
  chave gravada, volta ao padrão — que é o caso de quem nunca configurou;
- **configuração de IA pela metade cai no padrão** em vez de quebrar
  (`AIProviderSettings.is_usable` exige ligada, com chave e com modelo):
  faltando qualquer uma, o pedido falharia no provedor, e a falha lá
  chega ao médico como erro genérico no meio do atendimento.

**O corte por plano vem antes de tudo isso.** `has_sms` e
`has_clinical_ai` são conferidos antes mesmo de ler a chave da clínica —
o Gratuito não manda SMS nem com chave própria. **E-mail não é recurso de
plano**, de propósito: gateá-lo tiraria do Gratuito a verificação de
conta, a recuperação de senha e a entrega de documento.

**A comunicação em massa é a exceção que não recua.** Campanha está em
todos os planos e sai **só** pelo servidor SMTP da própria clínica —
nunca pela cadeia até a instalação. "Servidor próprio" é
`communications/email.py::clinic_own_server`: configuração ativa **e com
host**; remetente ativo sem host sai pelo SMTP da instalação e não
conta. Conferido em quatro portas (a tela, `marketing.guard`, cada
fatia, que **pausa** se o servidor sumir no meio, e
`send_email(require_own_server=True)`). O motivo não é comercial: a
reputação do servidor da instalação é de todas as clínicas, e uma
campanha em filtro de spam levaria junto a confirmação de conta e a
recuperação de senha de quem não tem nada com ela.
`check_campanha_servidor_proprio.py` cobre.

E o que é do inquilino também na identidade: o **nome fantasia**
(`Tenant.trade_name`) é editado em Identidade da clínica, enquanto razão
social e CNPJ continuam vindo do convite — editá-los faria o contrato de
adesão apontar para um nome que ninguém assinou.

`check_servicos_do_inquilino.py` cobre a tabela inteira; o caso que deu
origem a ela está em `docs/homologation/padrao-da-instalacao.md`.

## 7-H. O chat que conhece o sistema

**`ai/conhecimento.py`.** Na conversa **sem paciente**, o chat de apoio
também tira dúvida de uso do NeuroDoc. Para cada pergunta, a busca escolhe
até quatro trechos do **manual** (`base/help_content.py`, com 30% de
vantagem: é escrito para quem está na tela) e da **documentação técnica**
(`docs/homologation/` e `docs/governance/`), e eles vão no prompt com a
fonte. É RAG, e a busca é **por palavras (BM25 sobre o radical, sem
acento)**, não por embeddings — pelos mesmos motivos de o chat entregar
fatos em vez de oferecer ferramentas: não depende do provedor (embedding
é outra chamada, que metade do catálogo não tem), o corpus é pequeno e
fala a língua da tela, e o índice é montado na memória do texto que está
na imagem, sem base vetorial para manter.

Três fronteiras, todas em `check_chat_manual.py`:

- **conversa com paciente não recebe o manual** — ali a janela é do
  prontuário;
- **o que o `build_chat_prompt` devolve como `contexto` continua sendo só
  prontuário** — é o que a auditoria e o `check_chatbot` leem como dado de
  paciente enviado; o manual vai só na mensagem de sistema;
- **plano de trabalho e histórico de publicação ficam fora do corpus**
  (`docs/releases/`, `docs/superpowers/`): descrevem como o sistema *foi*
  feito, e o modelo os leria como descrição do que ele *é*.

**O corte de pontuação é medido, não chutado** (`PONTUACAO_MINIMA = 5`):
pergunta de uso fica entre 7 e 15, pergunta clínica pura entre 4 e 6, e as
faixas se tocam — a documentação cita doenças como exemplo. Por isso o
prompt diz que os trechos valem só para pergunta sobre o sistema, e que a
de neurologia os ignora. Sem trecho nenhum, o prompt manda dizer que não
encontrou no manual, em vez de descrever uma tela de memória.

## 8. Deploy

Docker Swarm, imagem publicada por SHA do commit, Traefik com Let's
Encrypt (DNS-01 pela Cloudflare, §2). `scripts/deploy.sh` → `ops/deploy.py`,
com trava de execução. **A porta de entrada é `DEPLOY.md`.**

- **`--skip-build` não é rollback.** Ele republica a imagem de
  `.runtime/last-successful.json`, que é a da publicação **atual**. Voltar
  versão é `docker service rollback` nos **três** serviços da aplicação
  (`app`, `celery_worker`, `celery_beat`) — só o `app` deixaria worker e
  beat no código novo. Ver `docs/operations/rollback.md`.
- **Nunca commite na VPS.** O deploy faz `git pull --ff-only`, e um commit
  local trava a publicação seguinte. A nota da versão é escrita aqui e
  chega lá pelo `pull`.
- Três temporizadores do systemd: backup diário, limpeza de chaves de
  assinatura e o firewall da Cloudflare.
- **Capacidade por instalação, no `.env`** (2026-11-03): `APP_WORKERS`
  (processos por cópia do `app`, 1–16) e `WORKER_CONCURRENCY` (tarefas
  simultâneas do worker, 1–32), conferidos pelo `ops/entrypoint.sh` antes de
  subir; vazio é 2 e 2. Produção: **4 e 6**, com os limites do
  `docker-stack.yml` subidos junto (app 2 núcleos e 1,5 GB por cópia, worker
  2 núcleos). Cada processo do `app` atende **uma** requisição por vez (view
  síncrona numa thread), então mais processos só rendem com CPU para eles.
  O banco ficou em 1 núcleo de propósito: ele é atualizado `stop-first`, e
  mudar o limite reinicia o PostgreSQL com o sistema fora do ar — e ele
  usava 7% de CPU. `check_processos.py` cobre; o que a VPS aguenta e como
  ajustar está em `docs/operations/capacidade.md`.

- **Passo a passo do zero:** `docs/operations/primeiro-deploy.md`, e
  `scripts/setup_deploy.sh` para fazê-lo sozinho numa VPS limpa (retoma de
  onde parou; não reimplementa build/push/stack — chama `ops/deploy.py`).
- Mecanismo, rollback, backup/restauração (cifrado com `age`) e
  monitoramento: `docs/operations/`.
- `RELEASE_ID` é o SHA e entra no caminho dos estáticos
  (`/static/<sha>/`); `dev` no ambiente local.
- `SECURE_HSTS_SECONDS` começa em `0` **de propósito** — ligue só depois
  de o HTTPS estar comprovadamente funcionando; o navegador guarda a
  instrução e não há como voltar atrás.
- **`CSP_ENFORCE` nasce `True` no `.env.example`** desde 2026-11-17 (antes
  `False`: uma instalação que seguisse o molde nascia só relatando). Com
  `False` a política sai como `Content-Security-Policy-Report-Only`, o
  navegador obedece normalmente e **avisa** em `/csp-report/` o que teria
  bloqueado — útil para investigar. Ao contrário do HSTS, **este dá para
  voltar**: `False` e republicar. O padrão do código (`core/settings.py`)
  continua `False`, e o ambiente local fica em `False`. **O deploy completa o
  `.env` da VPS com o molde**: chave ausente lá herda o valor daqui. Ver
  `base/csp.py` e `docs/homologation/csp.md`.

  **Em produção, HSTS e CSP estão ligados desde 2026-10-02**
  (`SECURE_HSTS_SECONDS=31536000`, `CSP_ENFORCE=True`); o que começa
  desligado é o padrão do código, para instalação nova.

  A consequência prática para quem escreve tela: **nada de `onclick` nem
  de `<script>` sem nonce**. Atributo de evento não é coberto por nonce, e
  mantê-lo exigiria `unsafe-inline`, que desliga a proteção inteira. Os
  comportamentos vivem em `static/duralux/nd-inline.js` atrás de atributos
  `data-nd-*`; bloco `<script>` inline leva `nonce="{{ nd_csp_nonce }}"`.
  `check_csp.py` varre os templates e reprova quem esquecer.

## 9. Onde procurar o resto

- **`README.md`** — a porta do repositório: o que é o produto, o histórico
  de versões com o que entrou em cada uma, arquitetura, ambiente local,
  verificação, deploy e o índice da documentação. É o que um desenvolvedor
  novo (ou um auditor) abre primeiro; este arquivo aqui é o que ele abre
  depois, para mexer no código.
- **`docs/ESTADO-ATUAL.md` — leia primeiro.** O retrato do sistema no dia
  em que entrou em uso real: o que está provado, o que está aberto, e as
  lições que custaram caro. É o arquivo que responde "onde estamos" a
  quem (ou ao que) chega agora.
- `docs/CODEBASE_MAP.md` — o mapa do código gerado pela Cartographer
  (2026-10-18, v1.15; atualizado em 2026-10-24, v1.24.2, e em 2026-11-02, v1.32.1): o que cada módulo exporta, os fluxos em diagrama,
  as pegadinhas e a tabela "para mexer em X, abra Y". É síntese de
  leitura, não especificação — onde divergir deste arquivo ou do código,
  vale o código.
- **`docs/GRAFO.md` — o grafo do código (graphify), leia antes de codar
  algo que atravesse módulos.** Quem chama quem, o raio de impacto, as
  espinhas (`record_audit_event`, `Membership`, `Tenant`) e o **traçado do
  vínculo até a permissão** (middleware → `AccessContext` →
  `capabilities_for` → view, e os pontos fora da requisição que relêem o
  vínculo), com as armadilhas de leitura (bundle do Duralux, arestas
  inferidas, caminho mais curto que não é fluxo). O grafo não é versionado:
  `scripts/grafo_codigo.py` o reconstrói em `graphify-out/`, só o código e
  sem tokens. Camadas: regras (este arquivo) → mapa (`CODEBASE_MAP.md`) →
  grafo → código.
- `PRD.md` — a especificação completa (matriz de permissão §4, roteiro de
  homologação §21).
- `docs/index.md` — índice da documentação técnica por sprint.
- `docs/governance/lgpd.md` — a matriz de tratamento (finalidade × base legal
  × medida técnica), operadores e transferência internacional, as medidas
  técnicas com o roteiro que verifica cada uma, e onde cada exigência
  jurídica ficou tratada. **Sem pendências desde 2026-09-21**: o contrato
  de adesão da advogada (§9) é o instrumento do art. 39, e o §6 registra a
  decisão do controlador de que nada ali bloqueia a operação.
- `docs/decisions.md` — decisões e pendências com dono e condição de
  liberação (P-02 VPS real e P-05 certificado real foram encerradas —
  a produção está no ar e o certificado A1 real assina; P-09 e P-11
  seguem abertas; P-08 foi encerrada com a retirada da captura local; P-06 e P-07 foram resolvidas em
  2026-09-21 — a primeira pelo contrato de adesão da advogada, a segunda
  por decisão de escopo sobre o SNCR).
- `docs/specs/2026-09-12-planos-e-limites.md` — as dez decisões de plano,
  com a alternativa recusada.
- `design_system/design-system.html` — o tema Duralux real, servido
  localmente; `docs/design-system.md` cataloga os tokens. **O produto tem
  um tema só, o claro** — o escuro foi removido: um prontuário lido ao lado
  do paciente não ganhava nada com ele, e cada tela nova passava a ter duas
  versões para conferir.
