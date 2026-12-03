"""A versão do produto. Uma linha, e o motivo de ela existir.

**Não confundir com `RELEASE_ID`.** São dois números com trabalhos
diferentes, e o sistema precisava dos dois:

- `RELEASE_ID` é o SHA do commit publicado. Identifica **um build**, muda
  a cada publicação, entra no caminho dos estáticos e serve para responder
  "qual código exatamente está rodando neste servidor?". É de quem opera.
- `VERSION` é a versão do **produto**. Muda quando o que a clínica recebe
  muda de forma que importe para ela, e serve para responder "que
  NeuroDoc é este?". É de quem usa, de quem vende e de quem escreve a
  documentação — e é o número que aparece num e-mail de suporte, num
  contrato e numa nota de versão.

Um SHA não responde a segunda pergunta: `2436d01` não diz a ninguém se
faltam funcionalidades, e ninguém o repete ao telefone.

**Regra de incremento.** A partir da entrega imediatamente posterior à
1.0, funcionalidade compatível avança a versão menor (1.1, 1.2...). Uma
mudança relevante e incompatível avança a maior (2.0, 3.0...). Correção sem
funcionalidade nova não muda `VERSION`: o `RELEASE_ID` já identifica o
build exato, e uma terceira casa que muda toda semana deixa de ser lida.

Por decisão de produto, a retirada da captura local, o campo narrativo do
exame e a agenda visual ainda compõem a consolidação da 1.0.

A **1.1** é a primeira atualização funcional depois da publicação: retorno
programado, busca de paciente por diagnóstico, a evolução em gráfico, a
declaração de comparecimento emitida no balcão, e a política de conteúdo
entrando em modo de relatório. Nenhuma delas muda o que já existia — por
isso a versão menor, e não a maior.

A **1.2** traz o nome do paciente numa forma só (caixa alta, gravada) e a
migração de cadastro de outro sistema. O nome muda de aparência para quem
já usa, mas nada deixa de funcionar — busca, documento e mensagem seguem
achando e imprimindo o mesmo paciente —, então a versão menor avança e a
maior não.

A **1.5** é a primeira entrega que muda o que o produto mostra a quem
ainda não é cliente: título, descrição, canônica e dados estruturados em
toda página, `robots.txt` e `sitemap.xml` na raiz, a família de ícones da
marca, o cartão de compartilhamento, e a seção que diz que o sistema
serve a qualquer especialidade. Nada do que já existia muda de
comportamento — por isso a menor.

Ela carrega também a correção de um defeito antigo que nenhuma versão
tinha: o `<title>` nunca chegava à página, porque o bloco que o definia
morava dentro de um `{% include %}`. Fosse só isso, não mudaria a versão.

A **1.6** fecha duas entregas que tinham a mesma causa: o servidor fazia a
coisa certa e a tela não mostrava. O atendimento de texto livre aceitava
adendo desde sempre e a tela não oferecia o bloco; o campo de impressões
existia no modelo e nenhuma aba do estruturado o desenhava — a ponto de o
que vinha da consulta anterior ser gravado invisível. Entra também o
"trazer tudo" da consulta anterior, que é função nova de verdade, e é ele
que faz a versão menor avançar: as outras duas, sozinhas, seriam correção.

Mora em código, como os preços e o contrato, e pelo mesmo motivo: mudá-la
é um commit com autor e data. Este módulo não importa nada de propósito —
`ops/deploy.py` roda no host, fora do Django, e precisa ler a versão para
carimbá-la na publicação.
"""

#: A versão do produto. O primeiro deploy é a 1.0.
#:
#: A **1.12.3** fecha o lote 2 da mesma auditoria: IA pelo papel
#: clínico, consulta relida sob trava, SMS conferido com a chave de quem
#: enviou, exportação vencida e duplicada, prazo da retomada de IA,
#: descarte de texto livre e a falha de assinatura na trilha.
#:
#: A **1.12.2** fecha o lote 1 da auditoria independente de 2026-10-09:
#: o PDF de documento médico (a recepção imprime o emitido, e só), a
#: finalização sobre o autosave, o reenvio com link morto, o `next` do
#: MFA, o pedido do portal na ficha errada e o envio duplicado.
#:
#: A **1.12.1** corrige o despachante da outbox e os consumidores dele,
#: a partir da auditoria externa de 2026-10-09: posse do lease, consumidor
#: fora de transação externa, lembrete que não sai para consulta cancelada
#: e job de IA parado na fila retomado. Terceira casa pela mesma regra da
#: 1.6.1: quem pediu a auditoria é quem usa, e o suporte precisa
#: distinguir quem já tem a correção.
#:
#: A **1.12** põe a assinatura do médico (com o QR) e o quadro da farmácia
#: no rodapé da folha, em todo documento. Muda o que a clínica imprime, e
#: por isso a casa menor, e não uma correção.
#:
#: A **1.11** acrescenta "limpar todas" à caixa de notificações, no sino e
#: na central. Funcionalidade compatível, casa menor.
#:
#: A **1.10** é da recepção: o tipo de um horário marcado passa a se
#: trocar no próprio modal da agenda, antes da chegada e sem mexer no
#: horário. Entra junto a recusa de CRM já registrado em outra conta, que
#: saía em inglês e sem dizer o caminho. Funcionalidade compatível, casa
#: menor. Depois da 1.9 vem a 1.10, e não a 2.0: a casa maior é para o que
#: quebra, e nada quebrou.
#:
#: A **1.9** abre a comunicação em massa a **todos os planos**, com uma
#: condição que vale para todos: o servidor SMTP da própria clínica.
#: Funcionalidade nova para o Gratuito e o Básico, e por isso a casa menor.
#: Uma coisa deixa de funcionar, e é deliberado: a clínica com remetente
#: próprio e **sem** servidor não dispara mais campanha — ela saía pelo
#: SMTP da instalação, que entrega a confirmação de conta de todas as
#: outras. Não chega a ser incompatível no sentido da casa maior: nada é
#: apagado, a campanha antiga continua legível, e cadastrar o servidor
#: devolve tudo.
#:
#: A **1.8** é a entrega de véspera de venda: intervalo pontual na agenda,
#: naturalidade do paciente, os dados de cadastro numa gaveta durante o
#: atendimento, aviso automático de horário marcado e cancelado, e o nome
#: fantasia nas mãos do inquilino. Funcionalidade compatível — nada do
#: que existia mudou de comportamento —, por isso a casa menor.
#:
#: A **1.7** troca o provedor de IA padrão da instalação pelo console, com
#: verificação contra o catálogo do provedor: é funcionalidade nova para
#: quem administra a instalação, e por isso a casa menor avança. Vem de
#: dois defeitos do mesmo tipo -- tudo que só quem depende do padrão da
#: instalação exercita estava quebrado.
#:
#: A terceira casa aparece contra a regra escrita acima, e de propósito:
#: a 1.1.1 corrigiu o dia errado na agenda, que a 1.1 publicou; a 1.6.1,
#: o logotipo da clínica anterior que ficava no cache do navegador depois
#: de trocar de organização; a 1.6.2, a leitura de laudo descartada
#: inteira por um campo vazio fora de forma. Dizer "1.6" para as três
#: faria o chamado de suporte não distinguir quem já tem a correção de
#: quem ainda vê o defeito -- que é exatamente o que a versão existe para
#: responder. Nos três casos o defeito foi relatado por quem usa, que é a
#: condição: correção que ninguém notou não precisa de casa nova.
#: A **1.13** é da recepção outra vez: trocar o tipo do horário passa a
#: mudar a duração (encolher libera as células; esticar só onde couber),
#: o botão "Incluir horário" ao lado do dia nas três visões da agenda, e a
#: idade do paciente ao lado do nome na ficha e no prontuário. A troca de
#: tipo muda de comportamento, mas no sentido que quem usa esperava -- o
#: antigo era relatado como defeito --, e nada deixa de funcionar: casa
#: menor.
#: A **1.14** acrescenta o avesso do "Incluir horário": excluir o horário
#: livre do próprio modal de marcar. Funcionalidade nova, nada muda para
#: quem não a usa: casa menor.
#: A **1.14.1** corrige o que o médico achou testando a 1.14 no mesmo
#: dia: o horário excluído aparecia "fechado" (no mês, o dia inteiro) e
#: Incluir horário no mesmo lugar era recusado. Agora ele some e volta.
#: A **1.14.2**: o aviso de cancelamento chegava duas vezes na mesma
#: caixa quando o paciente tinha dois contatos com o mesmo e-mail. Um
#: envio por endereço, em todo envio automático.
#: A **1.15**: "Bloquear este horário" ao lado de Excluir -- o bloqueado
#: conta na estatística, o excluído não --, liberado com um clique na
#: célula; e a consulta futura gravada com a duração de outro tipo volta à
#: do seu (migração `scheduling/0007`), com a remarcação seguindo o tipo.
#: A **1.16**: o paciente envia laudos de exame em PDF pelo portal, que
#: entram direto no prontuário com tipo, data e local, e acendem um alerta
#: para o médico até ele marcar "Ciente" (migração `documents/0008`, só de
#: expansão); e a lista de anexos ganha a data de envio antes do nome.
#: A **1.16.1** corrige o que o primeiro envio real mostrou: o formulário
#: aberto antes de um login no mesmo navegador era recusado pelo token CSRF,
#: e a identificação do portal sobrevivia ao login. Entrar no sistema agora
#: encerra a identificação, a recusa no portal explica e oferece o caminho
#: de volta, há "Encerrar identificação" nas telas do portal, e os textos
#: dizem que ele também recebe laudos.
#: A **1.16.2** é de texto: a urgência manda ao serviço de urgência e
#: emergência mais próximo (e não à clínica), o rodapé do portal deixa de
#: oferecer remarcar consulta, que ele não faz, e a página de vendas e a
#: central de ajuda passam a contar que o portal também recebe laudos.
#: A **1.17**: alterar uma medicação do atendimento pelo lápis ao lado da
#: lixeira, no lugar -- mudar a dose não exige mais excluir e incluir de
#: novo, nem perde o "em uso desde", a indicação e a observação. E toda
#: confirmação passa a ser só o modal do sistema: o `nd-inline.js` fazia a
#: mesma pergunta pela caixa do navegador, antes e depois do modal.
#: A **1.18**: o chat de apoio sem paciente passa a responder também sobre o
#: uso do sistema, pelos trechos do manual e da documentação técnica que a
#: busca escolhe para cada pergunta (`ai/conhecimento.py`). E a leitura do
#: laudo anexado pela IA sai: falhava mais do que lia (migração `ai/0009`,
#: só de dados, encerra o que ela deixou pendente).
#: A **1.19**: o chat da equipe esquece -- a mensagem é apagada 72 horas
#: depois de enviada, e "Apagar conversa" limpa a janela de quem clica
#: (migração `teamchat/0002`, só de expansão). E o botão de som passa a
#: trocar o ícone de verdade, e toca uma amostra ao ser ligado.
#: A **1.19.1**: o CEP novo troca o endereço também na edição da ficha
#: (antes só preenchia campo vazio, e a rua da casa antiga ficava).
#: A **1.20**: o resumo por IA aprovado aparece no atendimento (antes só
#: o aviso do sino levava a ele); a busca de paciente acha pelas palavras
#: do nome em qualquer ordem e sem acento; e a recusa de duração na agenda
#: diz como resolver.
#: A **1.21**: todo PDF com cabeçalho e rodapé em todas as folhas; a
#: assinatura continua só na última folha de cada via.
#: A **1.21.1**: transição do SNCR — a partir de 31/10/2026 a Receita de
#: Controle Especial deixa de ser assinada digitalmente sem numeração do
#: SNCR (sai para assinar e carimbar), com aviso na tela da receita.
#: A **1.22**: a integração com o SNCR publicada **desligada** -- a receita
#: eletrônica no modelo da Anvisa, uma folha e um número por medicamento,
#: a numeração por médico pelo Gov.br, a lista oficial das controladas e a
#: chave no console. Nada muda para as clínicas até ser ligada
#: (`docs/sncr/ATIVACAO.md`). Migrações `catalogs/0009` e `sncr/0001`, só
#: de expansão.
#: A **1.23**: a IA da instalação vigiada de hora em hora, com e-mail ao
#: superadministrador quando falha, e o **provedor reserva** configurado no
#: console (chave cifrada no banco), que responde sozinho quando a chamada
#: ao principal falha -- só para quem usa o padrão da instalação. Nasce
#: desligado. Migração `base/0003`, só de expansão.
#: A **1.24**: quatro ações rápidas no chat com paciente, que só escrevem o
#: pedido no campo (revisar diagnóstico, revisar evolução, preparar retorno,
#: explicar ao paciente); e a auditoria incremental de 2026-10 -- a pergunta
#: do chat uma vez só ao provedor, a nova tentativa do worker que não repete
#: SMS, a TUSS uma por vez, a agenda da semana em lote, consultas fixas em
#: documentos e no mês, recusas do contato em português, o pedido do médico
#: que não manda sobre as regras do relatório e rótulos para o leitor de
#: tela. Sem migração.
#: A **1.24.1**: cartões da receita na altura do conteúdo (a regra vale para
#: toda coluna que empilha cartões), campos do atendimento que rolam em vez
#: de crescer, aviso por e-mail quando o backup falha, e três correções de
#: operação -- a restauração com User-Agent, o deploy que diz por que não
#: publicou e a dica de rollback nos três serviços.
#: A **1.24.2**: o relatório da IA aberto pelo sino chega à tela do
#: relatório (abria a genérica, com os campos do resumo em branco), e a tela
#: genérica deixa de aprovar relatório sem gerar o documento.
#: A **1.30**: a fundação do TISS -- forma de cobrança por atendimento,
#: catálogo das operadoras da ANS no cadastro de convênio, o espelho TUSS
#: que não esvazia a busca e guarda a vigência, e o módulo TISS (três
#: chaves, configuração, sete versões do padrão) desligado. Migrações só
#: de expansão.
#: A **1.31**: a lista de espera da agenda -- montada e ordenada pela
#: recepção e pelo médico, puxada no modal de marcar. Migração só de
#: expansão.
#: A **1.32**: o cadastro seguro -- e-mail descartável recusado no
#: cadastro (lista semanal com aviso quando falha), organização de pessoa
#: física com CPF, e o e-mail com a justificativa ao encerrar a clínica.
#: Migrações só de expansão.
#: A **1.32.1**: a revisão de 2026-11-02 -- código inteiro relido depois
#: das versões 1.29 a 1.32, com instalação zerada, rastreador de telas e a
#: bateria completa; doze falhas críticas corrigidas (cobrança em dobro no
#: TISS, exame cobrado como consulta, receita do portal com data antiga,
#: paciente errado no pré-cadastro, autoria e conta). Uma migração de
#: expansão (`tenancy.0021`, padrão no banco para o CPF).
#: A **1.32.2**: as três decisões do responsável sobre a revisão -- a
#: consanguinidade não vai à IA nem a trava, a data do documento é a da
#: emissão, e o prontuário cabe no pedido de IA. Sem migração.
#: A **1.33**: o restante da revisão -- segundo fator obrigatório para dono
#: e médico, CRM validado para o papel, a lista de espera no cancelamento e
#: o prontuário com a nota do médico, o tipo da consulta e o mais recente no
#: topo.
#: A **1.34**: a Notificação de Receita A, B e B2 eletrônica com a numeração
#: do SNCR -- o lote retirado da cota que a Vigilância Sanitária libera ao
#: médico, o modelo oficial de cada tipo, um número por folha e o QR da
#: consulta no SNCR. Migração só de expansão (`sncr.0002`).
#: A **1.35**: a degustação de sete dias do Completo, aberta a qualquer
#: pessoa pela página de vendas -- contrato do Gratuito, tetos de IA e SMS,
#: e no oitavo dia a volta ao Gratuito com um médico só. Migração só de
#: expansão (`tenancy.0022`).
#: A **1.36**: a agenda do dia seguinte por e-mail a cada médico, às 19h,
#: pelo servidor de e-mail da clínica ou da instalação. Migrações só de
#: expansão (`tenancy.0023`, `scheduling.0010`).
#: A **1.37**: ajustes do uso real — o balcão impresso, a confirmação que se
#: desfaz, o mês só com o mês e quem chegou em azul, o pagamento apagado e o
#: pagamento em várias formas, e na receita do SNCR o nome comercial e o "uso
#: contínuo" sem número. Sem migração.
#: A **1.38**: os agendamentos futuros na ficha do paciente. Sem migração.
#: A **1.39**: o WhatsApp da recepção -- o botão que abre a conversa com o
#: paciente no WhatsApp da clínica, com o lembrete no texto que ela escreveu.
#: O sistema não envia nada. Migração só de expansão (`communications.0011`).
#: A **1.40**: o portal integrado -- a receita pedida pelo portal sai pela
#: receita eletrônica do SNCR (o mesmo bloco da tela de emissão, com os itens
#: preenchidos e o formato que a lista oficial indica), o relatório pedido
#: pelo portal é escrito com apoio de IA e a aprovação atende o pedido, e a
#: recusa exige motivo dito no próprio campo. Sem migração.
#: A **1.41**: primeira consulta e seguimento -- o seguimento e retorno troca
#: queixa e história pela Evolução (com as duas da primeira consulta ao lado,
#: para ler), os três tipos num botão só, as escalas também no texto livre
#: (na mesma série do gráfico de evolução) e o código do segundo fator em
#: casas. Migração só de expansão (`clinical.0013`).
#: A **1.42**: o resumo de todos os atendimentos do paciente numa folha, do
#: mais recente ao primeiro, ao lado do resumo deste atendimento. Sem
#: migração.
#: A **1.43**: a marca de teleatendimento no agendamento -- a secretária
#: marca ao agendar ou no horário já marcado, e a câmera aparece na semana,
#: no dia, no mês, no balcão, na ficha e na agenda por e-mail. Migração só
#: de expansão (`scheduling.0011`, com o padrão no banco).
#: A **1.44**: a CID-11 ao lado da CID-10 -- busca de códigos, hipóteses dos
#: três tipos de atendimento, pacientes por diagnóstico e o rótulo nos
#: documentos. A carga entra na subida, da planilha da OMS; o prontuário não
#: ganha coluna (o código diz de qual classificação é).
#: A **1.45**: o contrato de adesão 2.0 da Dra. Karina, com os Anexos I a V
#: e o Aviso de Privacidade, lido do arquivo dela (`tenancy/contrato/`).
#: Sem migração.
#: A **1.46**: o checkout da Asaas -- o Básico e o Completo contratados e
#: pagos na página de vendas, o convite emitido pelo aviso de pagamento.
#: Publicada desligada; liga com o contrato 2.1. Migração só de expansão
#: (app novo `contratacao`).
#: A **1.47**: a forma de pagamento vira o período -- trimestral, semestral
#: e anual valem 3, 6 e 12 meses, cada um pago de uma vez --, e a renovação
#: pelo sistema (Organização -> Plano e renovação), com avisos de 30 e 15
#: dias e novo aceite. Sem renovação automática; quinze dias depois do fim
#: sem pagamento, o Gratuito. Contrato 2.2. Migração só de expansão
#: (`contratacao.0002`).
#: A **1.48** (2026-11-17): segurança relatada por @meirakalile-ship-it (admin
#: sem leitura de prontuário, certificado revogado descartado, sessão de
#: assinatura de até 4 h, rodapé sem "ICP-Brasil", limite no código de
#: recuperação, trilha sem TRUNCATE nem texto do médico), modelo pesado da IA
#: para apoio diagnóstico e relatório, parcelamento sem juros no cartão
#: (contrato 2.3) e TISS liberado ao contratar. Migração só de expansão
#: (`audit.0005`, `ai.0010`, `documents.0010`, `base.0004`).
#: A **1.49** (2026-11-18, junto com o ProntDoc 1.4.0): contrato 2.4 (aprovado
#: pela Dra. Karina) e a cópia diária dos backups cifrados no Cloudflare R2
#: (`ops/nuvem.py`), ligada em produção com ele; o vigia avisa se a última
#: cópia passar de 26 horas. Sem migração.
#: A **1.50** (2026-11-18, junto com o ProntDoc 1.5.0): **dispositivo confiável** --
#: entrar só com a senha no dispositivo em que a pessoa aceitou o termo, sem
#: prazo, até revogar; nasce proibido em toda clínica e o responsável decide
#: (`accounts/dispositivo_confiavel.py`); e a tela de configurar o segundo
#: fator mostrando só a chave, com o nome do sistema no QR. Migração só de
#: expansão (`accounts.0005`, `tenancy.0024`).
#: A **1.51** (2026-11-18): a **vitrine repaginada** sobre a do ProntDoc —
#: efeitos de rolagem e de cursor, copy de vendas, a IA, o portal com o
#: WhatsApp, o SNCR, o TISS e o estruturado ou texto livre em destaque, o
#: código aberto citado de leve —, o NeuroDoc como produto de neurologia
#: (as outras especialidades vão ao ProntDoc), e **dezoito páginas de
#: entrada da busca** (`base/paginas_seo.py`: nove áreas da neurologia e nove
#: recursos) no sitemap, no JSON-LD e no `llms.txt`. Sem migração.
#: A **1.52** (2026-11-19, junto com o ProntDoc 1.6.0): **Dashboard** no menu (`reporting/painel.py`,
#: `/app/reporting/dashboard/`) -- o perfil da carteira e da atividade por
#: clínica e por médico: idade, sexo, UF e município (célula pequena em
#: "Outros"), origem, pagamento, convênio, atendimentos e pacientes novos por
#: mês e CID (só para quem lê prontuário, pela última palavra do médico), cada
#: tabela em CSV agregado; quem administra escolhe o médico, o médico vê a
#: própria carteira. E o **mailing**: os e-mails de quem consentiu, com o link
#: de descadastro de cada um, só pelo responsável, com a declaração de uso e o
#: segundo fator recente. Junto, a correção da agenda: incluir horário fora da
#: cadência deixava um período invisível e recusado. Sem migração.
#: A **1.53** (2026-11-20, junto com o ProntDoc 1.7.0): a **auditoria externa**
#: conferida e corrigida -- segundo fator só se troca com o código atual (e a
#: troca de celular passou a trocar de verdade), o `/admin/login/` vai ao
#: login que pede o código, acervo e mailing baixados só por quem pediu e com
#: o código, convite pago preso ao e-mail, imagem da restauração presa ao
#: `.env`, pagamento estornado que não se apaga, reticências no TISS,
#: campanha pausada com a clínica inativa, PDF do paciente no quadro, a
#: corrida ao finalizar travada, trilha sem nome de medicamento e de exame,
#: teto de 40 MB no corpo da requisição; e **quem abriu o prontuário**, na
#: trilha e na ficha (adoção do PD-M02 do ProntDoc). Na segunda leitura,
#: no mesmo dia: restauração, IA da instalação, sanitizador, sessões antigas,
#: portal, travas e logs (`accounts/0006` encerra uma vez as sessões que nunca
#: passaram pelo código).
#: A **1.54** (2026-11-20, junto com o ProntDoc 1.8.0): o **registro de telas
#: lentas** -- toda resposta acima de `TELAS_LENTAS_MS` (500 ms) grava a rota
#: pelo nome, o tempo e as consultas, sem dado que identifique, por 30 dias, e
#: o console mostra por rota em `/instalacao/telas-lentas/`
#: (`base/lentidao.py`). Uma migração (`base/0005_telalenta`), só acrescenta.
#: A **1.55** (2026-11-22, junto com o ProntDoc 1.9.0): a **campanha em HTML com
#: CSS** -- corpo em HTML ao lado do texto simples, limpo por lista de
#: permissão (`communications/email_html.py`, com `nh3`) ao gravar e de novo
#: ao enviar, o rodapé de descadastro fora do HTML de quem escreve, a versão
#: em texto gerada quando não há uma, a prévia num quadro `sandbox` com
#: política própria e o rascunho que pode ser alterado. E os **cliques
#: contados por link** (`/c/<token>/`, o mesmo para todos, sem guardar quem
#: clicou nem IP; robô e pré-visualização não contam) e **excluir a
#: campanha** de verdade (não enquanto envia). Duas migrações
#: (`communications/0012` e `0013`), só acrescentam. E ainda: o painel do
#: SNCR com lista curta de pedidos (os incertos sempre) e o histórico
#: paginado (`sncr:historico`); no Dashboard, o município somado sem
#: diferença de acento e caixa (nome do IBGE), o exterior em "Exterior" na
#: UF e o cartão **País**.
#: A **1.56** (2026-11-22, junto com o ProntDoc 1.10.0): o **painel de indicadores
#: completo** -- cartões de **seguimentos** e **retornos** pelo tipo da agenda
#: com check-in, as consultas atendidas por tipo, e a **receita por tipo de
#: atendimento** (primeira consulta, seguimento, retorno e cada procedimento
#: pelo código TUSS, com quantidade, valor, médio e %, fechando com a receita
#: por competência; `reporting.operations.receita_por_tipo`); a **taxa de
#: falta** contando o check-in como atendido (saía "sem dados"); e no
#: Dashboard a **naturalidade** (país de nascimento, com a célula pequena, e
#: a UF de nascimento dos brasileiros). Sem migração.
#: A **1.57** (2026-11-25, junto com o ProntDoc 1.11.0): quatro ajustes de
#: dentro do atendimento e da agenda, todos sem migração. (1) **Editar o
#: exame e o diagnóstico já lançados** pelo lápis da linha, como nas
#: medicações — inclusive mudar a certeza da hipótese de **suspeita para
#: confirmada** e voltar; a trilha guarda o **nome** do campo que mudou,
#: nunca o conteúdo clínico, e a edição é recusada em atendimento
#: finalizado, para a secretária, em outra clínica e em item de outro
#: atendimento (`clinical.DiagnosisUpdateView`, `ExamResultUpdateView`).
#: (2) Nos **indicadores**, o **% de cada subtipo** de consulta ao lado do
#: valor (primeira consulta, seguimento, retorno, procedimento). (3) A
#: **data de nascimento no pré-cadastro** da agenda, para a idade aparecer:
#: quando informada, grava a data e tira o motivo "a completar na recepção"
#: (`scheduling.services.quick_register_patient`). (4) Nas **estatísticas
#: do mês**, ao lado dos horários livres, **quantas consultas de cada tipo
#: cabem** no tempo livre, pela divisão inteira do tempo livre de cada
#: médico pela duração do tipo, somada entre os médicos
#: (`scheduling.estatisticas`).
#: A **1.58** (2026-11-25, junto com o ProntDoc 1.12.0): o **teleatendimento
#: por vídeo com link e termo**. No horário marcado como teleatendimento, um
#: **campo para colar o link do vídeo** (Meet, Teams, cockpit do Einstein, o
#: que a clínica usar) e o botão **"Enviar link"**, que manda ao e-mail do
#: paciente o link, as orientações (local bem iluminado e reservado, preferir
#: computador, conferir a conexão) e o aviso de que participar implica
#: concordar com o **termo de consentimento** — numa **página pública**
#: (`/termo-teleconsulta/`, redação da Dra. Karina, aceite por participação,
#: sem assinatura por paciente). O e-mail sai pelo worker, **só pelo botão**
#: (a confirmação comum da agenda não muda) e só com o link preenchido; o
#: link não vai para a trilha (pode carregar token da sala). Uma migração
#: (`scheduling.0013`), só acrescenta a coluna `teleatendimento_link`
#: (`scheduling.set_teleatendimento_link`, `communications.enviar_link_teleconsulta`).
#: A **1.59** (2026-11-25, junto com o ProntDoc 1.13.0): o **WhatsApp
#: automático pela conta Twilio da própria clínica** (BYO), opcional e
#: desligado por padrão: modelos aprovados pela Meta em cinco ocasiões
#: (lembrete, marcado, remarcado, cancelado, documento), no lugar do SMS de
#: quem deu o **aceite próprio de WhatsApp** (`PatientContact.whatsapp_*`), sem
#: dado clínico; credenciais cifradas por clínica, verificação no worker,
#: aviso de status com a assinatura da Twilio e a chave da instalação no
#: console, que nasce recolhida (`docs/governance/whatsapp-twilio.md`). Três
#: migrações aditivas (`communications.0014`, `patients.0014`, `base.0006`).
#: A **1.60** (2026-11-25, junto com o ProntDoc 1.14.0): a **LME** — o laudo do
#: medicamento de alto custo (CEAF) — no **modelo do Ministério da Saúde**
#: (revisão 2026-03, travado por SHA-256), preenchida com os dados do
#: paciente, até seis medicamentos com a quantidade de seis meses, CID-10,
#: anamnese, tratamento prévio e o atestado de capacidade (responsável),
#: a partir da Conduta, da ficha e da tela "Emitir documento". **Sempre
#: impressa, assinada à mão e carimbada**: o servidor recusa a assinatura
#: digital (`documents/lme.py`, `docs/governance/lme.md`). Migração só de
#: opções do campo, sem DDL (`documents.0011`).
#: A **1.61** (2026-11-26, junto com o ProntDoc 1.15.0): **trazer os exames da
#: consulta anterior**, item a item por escolha do médico, como **vínculo** ao
#: mesmo registro (`clinical.EncounterExamLink`) e nunca cópia — não duplica a
#: lista do paciente, a curva de evolução nem o que a IA lê; e o **prompt de
#: sistema do relatório por IA**, escrito como um médico experiente escreve, em
#: primeira pessoa só nos atendimentos de quem assina (`ai/relatorio.py` marca a
#: autoria). Migração só acrescenta uma tabela (`clinical.0014`).

#: A **1.62** (2026-11-26, junto com o ProntDoc 1.16.0): o grupo **Portal** no menu, no
#: lugar do sino — Solicitações e **Exames enviados** (lista nova, com paciente,
#: quem enviou, laudo, prontuário e Ciente), cada um com o contador amarelo —; e o
#: **liga/desliga** com **remover a credencial** na IA própria, no SMS e no e-mail
#: da clínica e do médico (antes, campo em branco mantinha e nada apagava). Sem
#: migração.

#: A **1.63** (2026-11-27, junto com o ProntDoc 1.17.0): o **aplicativo instalado (PWA),
#: Etapa 1** — `/app/` deixa de dar 404 depois do login (o ícone instalado abria
#: ali), o manifesto com identidade fixa e os atalhos Agenda e Pacientes, o
#: service worker que só mostra a tela **sem internet** e não guarda nenhuma tela
#: do sistema (`base/pwa.py`, botão de emergência `PWA_SERVICE_WORKER`), o
#: manifesto fora das telas do paciente, e **Instalar o app** no menu, no login e
#: num artigo da ajuda com o botão "Instalar agora". Sem migração.

#: A **1.64** (2026-11-27, junto com o ProntDoc 1.18.0): o **aplicativo instalado,
#: Etapa 2 — avisos no celular** (Web Push). Ativado por aparelho na Central de
#: notificações; chegam o que vai ao sino, a mensagem da equipe (para quem não
#: está com o sistema aberto, uma por conversa a cada dois minutos) e o pedido e o
#: exame do portal (para quem lê prontuário). A notificação diz **só o tipo**,
#: nunca o paciente. Cifra e assinatura escritas sobre `cryptography` e `httpx`,
#: sem dependência nova (`notifications/webpush.py`, conferida contra a RFC 8291);
#: o par VAPID gerado na primeira vez e guardado cifrado na configuração da
#: instalação; o envio pelo worker, só para os serviços de push conhecidos;
#: **Sair** desliga o aparelho; `PWA_PUSH=False` desliga só os avisos. E os
#: **comunicados do console** (`/instalacao/comunicados/`): aviso do sistema ou
#: propaganda, para todas as clínicas, um plano, uma clínica ou um papel, ao sino
#: e ao celular, com prévia de quantos recebem e o código do segundo fator para
#: enviar; a **propaganda travada** até o contrato 2.5 (minuta com a Dra. Karina,
#: `docs/governance/comunicados-minuta.md`). Migrações `base.0007`,
#: `notifications.0003` e `0004`.

#: A **1.65** (2026-11-27): o **contrato 2.5** (aprovado pela Dra. Karina),
#: que prevê os comunicados comerciais e libera a **propaganda** no console para
#: cada clínica que o aceitar; a IA descrita como está (só a OpenRouter) e a
#: **Z.AI fora** do roteamento da IA da instalação (empresa chinesa, servia o
#: modelo da reserva); e o **Ativar neste aparelho** que não fica mais preso em
#: silêncio no app instalado do Android (prazo e instrução em cada passo).
#: Sem migração.

#: A **1.66** (2026-12-01, junto com o ProntDoc 1.21.0): **desfazer o check-in** feito
#: por engano (no modal do horário e no balcão: volta a "Agendado" e apaga a
#: cobrança da chegada, recusado com pagamento, atendimento aberto ou guia TISS),
#: e as **autorizações por canal** no modal de marcar — WhatsApp, e-mail e SMS,
#: uma caixa para cada, no pré-cadastro e no paciente já cadastrado, com o
#: WhatsApp gravado com data e procedência. Sem migração.

#: A **1.67** (2026-12-02, junto com o ProntDoc 1.22.0): a **fundação das unidades**
#: (Entrega 1 de `docs/specs/2026-12-02-unidades.md`, que revê a DEC-16). Toda
#: clínica ganha a sua **unidade principal**, com o endereço, o telefone e o
#: e-mail copiados da identidade, e o papel e as mensagens passam a ler o lugar
#: da unidade — com uma unidade, sem mudar uma vírgula (`check_unidade_unica_igual`).
#: Horário, regra de horário, atendimento, documento, cobrança e agenda de exame
#: gravam a unidade, com a chave composta no banco. Nada novo na tela ainda. E
#: três correções que valem para todos: o **feriado estadual e municipal** passa
#: a ser oferecido pela cidade da unidade (lia uma configuração que nenhuma tela
#: gravava), a **grade que cruza outra** do mesmo médico é recusada com o caminho
#: (sumia metade das células sem aviso), e **"Sem prazo (até eu mudar)"** em
#: Configurar horários funciona (era recusado como "obrigatório"). Migrações em
#: `tenancy`, `scheduling`, `clinical`, `documents`, `finance`, `agenda_exames` e
#: `tiss`.

#: A **1.68** (2026-12-02, junto com o ProntDoc 1.23.0): **várias unidades na mesma
#: clínica** (Entrega 2 de `docs/specs/2026-12-02-unidades.md`). Organização →
#: **Unidades** (criar, editar, tornar principal, arquivar), com o limite do plano
#: (uma no Gratuito e no Básico, **até três no Completo**, sem teto no
#: Personalizado, e o desvio no console); em Equipe, **onde cada um atua** (não
#: restringe acesso); a **unidade atual** num seletor no cabeçalho, só com duas ou
#: mais. A agenda por unidade: Configurar horários publica a grade numa unidade
#: ("Substituir" só mexe nela; o médico não fica em duas unidades no mesmo
#: horário), a semana, o dia, o mês e o balcão mostram uma unidade ou todas, e a
#: marcação grava o lugar da célula (o encaixe, a unidade atual; remarcar para
#: outra unidade troca o endereço do aviso). O papel e as mensagens dizem
#: **"Clínica — Unidade"** e o endereço de onde o paciente é atendido; o
#: atendimento e o documento sem horário ficam na unidade atual; a LME usa o
#: CNES da unidade. Com uma unidade, nada muda. Migração em `tenancy`.
#: Na mesma versão, a **página de vendas como sistema de gestão**: o herói, a
#: busca, o JSON-LD e o `llms.txt` dizem "gestão completa"; a seção "Em todos
#: os planos" (`content.GESTAO`) vem antes dos diferenciais, e cada cartão
#: abre com a agenda de pacientes e lista só o que o plano acrescenta.

#: A **1.69** (2026-12-03, junto com o ProntDoc 1.24.0): **financeiro, relatórios e TISS
#: por unidade** (Entrega 3 das unidades). O Financeiro, os Indicadores e o Dashboard
#: escolhem a unidade ao lado do período (`tenancy.unidades.do_filtro`: filtro da tela,
#: padrão a clínica inteira, sem tocar na sessão); as planilhas ganham "Unidade" no fim;
#: a carteira ativa, a idade e o mailing continuam da clínica; o acervo diz a unidade;
#: `tiss.guias._credenciamento_para` prefere o prestador da unidade da guia e nunca
#: escolhe sozinho o de outra; o equipamento da agenda de exames tem unidade. Sem
#: migração; com uma unidade, nada muda.

#: A **1.70** (2026-12-03, junto com a 1.69 e o ProntDoc 1.25.0): **unidades, Entrega 4 —
#: endurecimento**. A unidade é obrigatória no banco em `Appointment`,
#: `AvailabilityRule`, `MedicalDocument`, `Receivable` e `Recurso` (migração que
#: preenche antes de exigir); fim da escrita dupla — a Identidade grava o lugar na
#: principal (`ClinicProfileForm.lugar()` → `unidades.editar`) e o `ClinicProfile`
#: deixa de ser escrito nele. Voltar à 1.69 funciona; a antes da 1.67, não.

#: A **1.71** (2026-12-03): **escalas clínicas refeitas**
#: (`docs/specs/2026-12-03-escalas.md`). Só escala sem direito autoral restritivo
#: (decisão da Dra. Karina): saem MEEM, Epworth, Pfeffer, FOUR, RASS e MG-ADL — os
#: registros antigos continuam no atendimento, só não se aplicam mais. Entram
#: CHA₂DS₂-VASc, CHA₂DS₂-VA, HAS-BLED, ABCD², Fahn-Tolosa-Marín, Schwab e England,
#: AIMS, MRC, PHQ-9, GAD-7, GDS-15, ECOG, Karnofsky, dor numérica, TUG e a EDSS com o
#: passo **sugerido** pelo formulário de Kurtzke (1983) — o médico decide. A
#: ALSFRS-R corrigida pelo original (5a/5b, BiPAP, sem faixas inventadas). Subárea,
#: versão, domínios e itens numéricos em `ExamScale` (migração `exams.0005`); o
#: registro guarda a versão e o texto da opção; gaveta com busca e opções lado a
#: lado; gráfico com a direção (subir é melhor ou pior) e as escalas do roteiro.
#: O catálogo é sincronizado em toda clínica na publicação (`ops/runtime.py`).
#: A vitrine conta as escalas por `content.ESCALAS_POR_AREA`, conferida contra o
#: catálogo. Só no NeuroDoc: o ProntDoc não tem o módulo de escalas.

#: A **1.72** (2026-12-03, junto com o ProntDoc 1.26.0):
#: CNES da clínica e CNS do médico **no cadastro**, puxados pela LME (2026-12-03):
#: o CNES na Identidade da clínica (vai à unidade principal, que a LME já lia) e o
#: CNS no registro profissional (`PhysicianProfile.cns`, migração `accounts.0007`,
#: dígito do DATASUS em `documents.lme.cns_valido`); a primeira LME que o próprio
#: médico salva com CNS válido preenche o cadastro dele quando vazio, sem nunca
#: trocar o que já está lá. `check_lme_cadastro`.

VERSION = '1.72'

#: Nome do marco, quando houver. Aparece ao lado da versão nas telas de
#: instalação; vazio não mostra nada, e é o padrão — inventar um apelido
#: para cada correção é ruído.
CODENAME = 'checkout'


def version_display():
    """Como a versão aparece para uma pessoa: `1.0` ou `1.0 (apelido)`."""
    return f'{VERSION} ({CODENAME})' if CODENAME else VERSION
