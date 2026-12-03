"""Artigo da central de ajuda sobre as unidades da clínica.

**O mesmo arquivo nos dois produtos** (NeuroDoc e ProntDoc): o texto recebe o
nome do produto, e `help_content.py` de cada lado o inclui. Mudou um passo
aqui, copie o arquivo inteiro para o outro repositório.

Desenho e decisões em `docs/specs/2026-12-02-unidades.md`. Os números do
plano vêm de `tenancy/plans.py`, nunca escritos aqui.
"""


def artigo(produto):
    """O artigo `unidades`, no formato de `help_content.ARTICLES`."""
    from tenancy.plans import PlanCode, max_unidades, plan_label

    completo = max_unidades(PlanCode.COMPLETE)
    passos = [
        ('**O que é uma unidade.** É um endereço onde a clínica atende: tem o seu '
         'telefone, a sua agenda e o seu endereço no papel e nas mensagens ao paciente. '
         'Pacientes, prontuário e financeiro continuam **da clínica**: o paciente atendido '
         'em duas unidades tem uma ficha só, com o prontuário inteiro.'),
        (f'**Quantas.** O plano {plan_label(PlanCode.COMPLETE)} permite até {completo} '
         f'unidades; o {plan_label(PlanCode.CUSTOM)}, quantas forem combinadas. Unidade '
         'arquivada não conta.'),
        ('**Cadastrar.** Em **Organização → Unidades**, preencha o nome (como a equipe e o '
         'paciente reconhecem o lugar: "Paulista", "Moema"), o endereço, o telefone e, se '
         'houver, o CNPJ da filial e o CNES. A unidade que já existia se chama **Principal** '
         '— renomeie à vontade. O endereço da principal é também o da Identidade da clínica.'),
        ('**Os horários de cada unidade.** Em **Configurar horários**, escolha a **unidade** '
         'antes de publicar a grade: segunda e quarta na Paulista, terça em Moema. '
         '"Substituir" troca só a grade daquela unidade. O médico não pode estar em duas '
         'unidades no mesmo horário: a grade que se cruza com a de outra unidade é recusada.'),
        ('**A agenda.** Com mais de uma unidade, aparece um seletor no alto da tela, ao lado do '
         'nome da clínica: é a **unidade atual**, a que a agenda e o balcão mostram primeiro. Na '
         'barra da agenda dá para escolher **Todas as unidades** — cada horário mostra onde é. '
         'Marcar num horário livre grava a unidade dele; o encaixe fora da grade fica na '
         'unidade atual. Remarcar para um horário de outra unidade troca o lugar, e o aviso ao '
         'paciente leva o endereço novo.'),
        ('**Onde cada um atua.** Em **Equipe**, no acesso de cada pessoa, marque as unidades '
         'em que ela atua. Isso define a unidade que ela vê primeiro e em que agenda o médico '
         'aparece — **não restringe** o que ela pode abrir. Nenhuma marcada é o mesmo que todas.'),
        ('**O papel e as mensagens.** A receita, o relatório e os demais documentos saem com o '
         'endereço da unidade do atendimento (ou da unidade atual, quando não há atendimento); '
         'a declaração de comparecimento, com o da unidade do horário. Os avisos ao paciente '
         'dizem "Clínica — Unidade" e trazem o endereço e o telefone de onde ele vai ser '
         'atendido. O que já foi emitido não muda.'),
        ('**Financeiro e relatórios por unidade.** No **Financeiro**, nos **Indicadores** e no '
         '**Dashboard**, escolha a unidade ao lado do período: a competência, o caixa, as '
         'planilhas, a receita, os atendimentos e as faltas mostram só o que aconteceu nela. '
         'Sem escolher, os números são da clínica inteira, como sempre. Ver uma unidade aqui '
         'não troca a unidade em que você está marcando, e quem via o financeiro continua vendo '
         'o de todas. A carteira ativa e a idade são do paciente, que é da clínica; o mailing '
         'também. As planilhas ganham a coluna **Unidade** no fim.'),
        ('**Convênio (TISS) e agenda de exames.** No cadastro do **prestador**, diga de qual '
         'unidade é aquele CNES (em branco, ele serve a qualquer uma): a guia de um horário usa o '
         'credenciamento do prestador da unidade do horário, e nunca o de outra unidade sozinho '
         '— nesse caso a guia pede para você escolher. No cadastro de cada **equipamento** da '
         'agenda de exames, diga em que unidade ele está: o lembrete e a guia do exame saem '
         'com o lugar dele.'),
        ('**Arquivar.** Unidade que deixou de ser usada se arquiva, não se apaga: o que '
         'aconteceu nela continua com o endereço dela. Antes, remarque os horários futuros e '
         'encerre a grade dela — a tela diz o que falta. A principal não se arquiva: torne '
         'outra a principal antes.'),
    ]
    return {
        'slug': 'unidades',
        'title': 'Clínica com mais de uma unidade',
        'summary': 'Vários endereços na mesma clínica, cada um com agenda e telefone, '
                   'e o paciente com uma ficha só.',
        'audience': 'Responsável e recepção',
        'steps': [(texto.replace('{p}', produto), '', '') for texto in passos],
    }
