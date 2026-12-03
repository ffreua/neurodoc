from django import forms
from django.contrib.auth.password_validation import validate_password

from .models import CAMPOS_DO_LUGAR, ClinicProfile, Role, Unidade

#: Texto que explica cada papel na hora de concedê-lo.
#:
#: O nome do papel não diz o que ele abre. "Gestor" e "Secretaria" soam
#: parecidos para quem está cadastrando a equipe, e a diferença — quem vê
#: faturamento, quem não vê — só aparece depois, quando alguém abre uma tela
#: que não devia. A matriz do PRD resumida aqui é o que torna a escolha
#: informada no momento em que ela é feita.
ROLE_HELP = {
    Role.OWNER: 'Administra a organização: convida, concede papel e revoga vínculo. '
                'Não lê prontuário — a menos que também tenha o papel de médico.',
    Role.DOCTOR: 'Atende, lê e escreve prontuário, emite e assina documento. '
                 'Assinar exige ainda o registro profissional verificado.',
    Role.SECRETARY: 'Recepção: agenda, cadastro de paciente, contato e cobrança. '
                    'Não abre prontuário, exame nem anexo clínico.',
    Role.MANAGER: 'Operação da clínica: indicadores, financeiro e credenciais de '
                  'provedor (SMS, e-mail, IA). Não abre prontuário.',
}


def _role_choices():
    return [(value, f'{label} — {ROLE_HELP[value]}') for value, label in Role.choices]


class CollaboratorInvitationForm(forms.Form):
    email = forms.EmailField(label='E-mail')
    roles = forms.MultipleChoiceField(
        label='Papéis', choices=_role_choices, widget=forms.CheckboxSelectMultiple,
    )

    def clean_email(self):
        """Recusa o e-mail descartável já no convite, salvo de conta que existe.

        No convite, e não só no aceite: quem convida é quem pode trocar o
        endereço, e o convidado que descobrisse a recusa depois de clicar no
        link não teria o que fazer. A conta que já existe passa — a regra é da
        porta de entrada (`catalogs/descartaveis.py`), e quem já usa o
        sistema não é barrado por uma lista de terceiros.
        """
        from accounts.models import User
        from catalogs.descartaveis import MENSAGEM_RECUSA, e_descartavel

        email = self.cleaned_data['email'].strip().lower()
        if e_descartavel(email) and not User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(
                MENSAGEM_RECUSA.replace('Use outro e-mail válido', 'Peça outro e-mail válido à pessoa convidada'),
                code='email_descartavel',
            )
        return email


class MembershipRolesForm(forms.Form):
    """Troca os papéis de um vínculo que já existe.

    Existe porque a equipe muda sem que as pessoas mudem: a secretária passa
    a cuidar do financeiro, o médico assume a administração. Sem isto, a
    única saída era revogar o vínculo e convidar de novo — o que apaga a
    trilha de quem fez o quê e obriga a pessoa a criar acesso outra vez.
    """

    #: `required=False` para que a recusa seja a mensagem escrita abaixo.
    #: Com `required=True` o Django rejeita antes de `clean_roles` rodar e
    #: responde "Este campo é obrigatório.", que não diz o que fazer com um
    #: vínculo que não deve mais ter acesso.
    roles = forms.MultipleChoiceField(
        label='Papéis', choices=_role_choices, widget=forms.CheckboxSelectMultiple,
        required=False,
    )

    def clean_roles(self):
        roles = self.cleaned_data.get('roles')
        if not roles:
            # Vínculo sem papel nenhum entra no sistema e não alcança nada:
            # é um acesso que existe e não serve. Revogar é a ação para
            # isso, e ela é explícita.
            raise forms.ValidationError(
                'Escolha ao menos um papel. Para tirar o acesso, revogue o vínculo.',
            )
        return roles


class PhysicianProfileForm(forms.ModelForm):
    """Registro profissional do médico, para o cabeçalho e para a assinatura.

    Estes campos não são enfeite de PDF: CFM 2.381/2024 exige identificação
    do médico emissor em todo documento — nome, CRM e UF —, e o RQE quando
    houver especialidade registrada. Sem eles a montagem do documento
    quebra ao procurar `physician_profile`, o que hoje acontece **na hora de
    assinar**, com o atendimento já finalizado.
    """

    #: Com folga para a máscara ("700 0000 0000 0005"): o limite de 15 do
    #: modelo recusaria o número digitado como está no cartão antes de
    #: `clean_cns` tirar os espaços.
    cns = forms.CharField(
        label='CNS do médico', required=False, max_length=20,
        help_text='Cartão Nacional de Saúde, 15 dígitos. Vai preenchido na LME.',
        widget=forms.TextInput(attrs={'inputmode': 'numeric', 'maxlength': '20',
                                      'placeholder': '000 0000 0000 0000'}),
    )

    class Meta:
        from accounts.models import PhysicianProfile

        model = PhysicianProfile
        fields = [
            'professional_name', 'crm_number', 'crm_state', 'rqe',
            'professional_phone', 'professional_email', 'professional_address', 'cns',
        ]
        labels = {
            'professional_name': 'Nome profissional',
            'crm_number': 'CRM',
            'crm_state': 'UF do CRM',
            'rqe': 'RQE',
            'professional_phone': 'Telefone profissional',
            'professional_email': 'E-mail profissional',
            'professional_address': 'Endereço profissional',
        }
        help_texts = {
            'professional_name': 'Como assina — é o nome que sai no documento.',
            'rqe': 'Registro de Qualificação de Especialista, se houver.',
        }
        widgets = {
            'crm_state': forms.TextInput(attrs={'maxlength': '2', 'placeholder': 'SP'}),
            'professional_phone': forms.TextInput(attrs={'inputmode': 'tel'}),
        }

    def clean_cns(self):
        from documents.lme import cns_valido

        numero = ''.join(c for c in (self.cleaned_data.get('cns') or '') if c.isdigit())
        if numero and not cns_valido(numero):
            raise forms.ValidationError(
                'Este número não é um CNS válido: são 15 dígitos, começando por 1, 2, 7, 8 ou 9 '
                '(confira no cartão ou em cns.saude.gov.br).')
        return numero

    def clean_crm_state(self):
        return (self.cleaned_data.get('crm_state') or '').upper()

    def __init__(self, *args, tenant_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant_id = tenant_id

    def clean_crm_number(self):
        number = (self.cleaned_data.get('crm_number') or '').strip()
        if not number.isdigit():
            raise forms.ValidationError('O CRM é só o número, sem UF nem pontuação.')
        return number

    def validate_unique(self):
        """CRM já registrado em outra conta: dizer o que fazer, em português.

        O registro profissional é da **pessoa**, e não da clínica: mora na
        conta (`User`), e uma conta atende em quantas clínicas tiver
        vínculo. O CRM é único no sistema inteiro, e essa unicidade fica —
        é ela que impede alguém de abrir uma clínica gratuita, cadastrar o
        CRM de outro médico, validar a si mesmo (o responsável valida) e
        assinar documento no nome dele.

        O que estava errado era a recusa. Vinha da restrição do modelo,
        com os nomes dos campos em inglês ("Physician profile com este Crm
        number..."), e não dizia o caminho certo, que existe: convidar a
        conta onde o registro já está. Foi assim que apareceu, em
        2026-10-08 — o médico abriu uma segunda clínica com outro e-mail e
        não conseguiu ser médico nela.

        A mensagem **não** diz de quem é a outra conta. CRM é público;
        o e-mail de quem o tem não é, e a tela seria uma consulta "CRM →
        e-mail" aberta a qualquer responsável de clínica.
        """
        from accounts.models import PhysicianProfile

        number = self.cleaned_data.get('crm_number')
        state = self.cleaned_data.get('crm_state')
        if not number or not state:
            return super().validate_unique()
        outro = (
            PhysicianProfile.objects.filter(crm_number=number, crm_state=state)
            .exclude(pk=self.instance.pk).select_related('user').first()
        )
        if outro is None:
            return super().validate_unique()

        from tenancy.models import Membership, MembershipStatus

        na_equipe = self.tenant_id is not None and Membership.objects.filter(
            tenant_id=self.tenant_id, user_id=outro.user_id, status=MembershipStatus.ACTIVE,
        ).exists()
        if na_equipe:
            mensagem = (
                f'O CRM {number}/{state} já está no registro de outra pessoa desta '
                'equipe. Se é a mesma pessoa, dê o papel de médico ao vínculo dela, '
                'em "Acesso", em vez de cadastrar o registro de novo.'
            )
        else:
            mensagem = (
                f'O CRM {number}/{state} já está registrado em outra conta do NeuroDoc. '
                'Cada médico tem uma conta só, e ela pode atender em várias clínicas: '
                'se o registro é seu, convide para esta clínica o e-mail da conta onde '
                'ele está, com o papel de médico, e aceite o convite entrando com '
                'aquela conta. Se você não reconhece a outra conta, fale com o suporte.'
            )
        self.add_error('crm_number', mensagem)


class ClinicProfileForm(forms.ModelForm):
    """Identidade da clínica — o que sai no cabeçalho do documento.

    **`trade_name` mora no `Tenant` e é editado aqui**, fora do `Meta`
    deste `ModelForm`. A separação é real e vale explicar: a razão social
    e o CNPJ são o que a clínica é perante a Receita, chegam pelo convite
    e não se editam; o nome fantasia é como ela se apresenta ao paciente
    — na receita, no cabeçalho do documento, no menu do sistema — e muda
    quando a clínica decide mudar.

    Estavam juntos no cadastro da organização, e o efeito era que a tela
    dizia "não se editam aqui" sobre os três. Quem quisesse corrigir o
    nome que o paciente lê precisava pedir a quem administra a
    instalação.

    **O endereço, o telefone e o e-mail são da unidade principal**, e
    também ficam fora do `Meta` (Entrega 4 de
    `docs/specs/2026-12-02-unidades.md`, regra E4-2). A tela é a mesma de
    sempre para quem usa, mas o lugar tem uma fonte só: com o perfil e a
    unidade guardando cada um o seu endereço, a cópia entre os dois era
    o que podia divergir. Os campos vêm do modelo da unidade, com os
    limites dela, e a view os grava por `unidades.editar`.
    """

    trade_name = forms.CharField(
        label='Nome fantasia', max_length=255, required=False,
        help_text='Como a clínica se apresenta ao paciente: é este nome que sai na '
                  'receita, no cabeçalho do documento, no menu do sistema e nas '
                  'mensagens. Vazio usa a razão social.',
        widget=forms.TextInput(attrs={'placeholder': 'Ex.: Consultório Dr. Fulano'}),
    )

    address_line = Unidade._meta.get_field('address_line').formfield(
        label='Endereço', widget=forms.TextInput(attrs={'placeholder': 'Rua, número, complemento'}),
    )
    address_district = Unidade._meta.get_field('address_district').formfield(label='Bairro')
    city = Unidade._meta.get_field('city').formfield(label='Município')
    state = Unidade._meta.get_field('state').formfield(
        label='UF', widget=forms.TextInput(attrs={'maxlength': '2', 'placeholder': 'SP'}),
    )
    postal_code = Unidade._meta.get_field('postal_code').formfield(
        label='CEP', widget=forms.TextInput(attrs={'placeholder': '01310-100'}),
    )
    phone = Unidade._meta.get_field('phone').formfield(
        label='Telefone', widget=forms.TextInput(attrs={'inputmode': 'tel', 'placeholder': '(11) 3333-0000'}),
    )
    email = Unidade._meta.get_field('email').formfield(
        label='E-mail de contato',
        help_text='Aparece no cabeçalho do documento. Não é o remetente do '
                  'sistema — esse fica em Mensageria.',
    )

    #: A ordem em que os campos aparecem. `trade_name` nasce fora do
    #: `Meta.fields`, e sem isto cairia no fim do formulário -- depois do
    #: encarregado de dados, longe do bloco que fala de identidade.
    #: O CNES do estabelecimento, da unidade principal como o endereço: sem
    #: ele aqui, a clínica de uma unidade só não tinha onde informá-lo, e a LME
    #: o pedia a cada vez. Fica fora de `CAMPOS_DO_LUGAR`, que a migração das
    #: unidades e a cópia do perfil usam (o perfil nunca teve CNES).
    cnes = forms.CharField(
        label='CNES', required=False, max_length=12,
        help_text='O cadastro do estabelecimento no CNES (7 dígitos), se houver. '
                  'Vai preenchido na LME e na guia TISS.',
        widget=forms.TextInput(attrs={'inputmode': 'numeric', 'maxlength': '7'}),
    )

    field_order = [
        'trade_name', 'address_line', 'address_district', 'city', 'state',
        'postal_code', 'phone', 'email', 'cnes', 'website',
        'dpo_name', 'dpo_email', 'dpo_phone',
    ]

    def __init__(self, *args, tenant=None, principal=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.tenant = tenant
        if tenant is not None and not self.is_bound:
            self.fields['trade_name'].initial = tenant.trade_name
        if principal is not None and not self.is_bound:
            for campo in CAMPOS_DO_LUGAR:
                self.fields[campo].initial = getattr(principal, campo)
            self.fields['cnes'].initial = principal.cnes

    def lugar(self):
        """O endereço, o telefone, o e-mail e o CNES digitados — para a unidade principal."""
        dados = {campo: self.cleaned_data.get(campo) or '' for campo in CAMPOS_DO_LUGAR}
        dados['cnes'] = ''.join(c for c in (self.cleaned_data.get('cnes') or '') if c.isdigit())
        return dados

    def clean_trade_name(self):
        return (self.cleaned_data.get('trade_name') or '').strip()

    class Meta:
        model = ClinicProfile
        fields = ['website', 'dpo_name', 'dpo_email', 'dpo_phone']
        labels = {
            'website': 'Site',
            'dpo_name': 'Encarregado de dados (nome)',
            'dpo_email': 'E-mail do encarregado',
            'dpo_phone': 'Telefone do encarregado',
        }
        help_texts = {
            'dpo_name': 'Quem responde por dados pessoais nesta clínica. A LGPD '
                        '(art. 41, §1º) manda divulgar o contato publicamente, e é '
                        'para cá que o paciente escreve para exercer um direito. '
                        'Pode ser você.',
            'dpo_email': 'Publicado no portal do paciente. Enquanto estiver vazio, '
                         'o portal diz que o canal ainda não foi designado — em vez '
                         'de prometer um endereço que não existe.',
        }

    def clean_state(self):
        return (self.cleaned_data.get('state') or '').upper()


class ClinicPortalForm(forms.ModelForm):
    """Publicação do portal de solicitações.

    Separado do cabeçalho do documento porque as duas telas fazem coisas de
    natureza diferente. Trocar o CEP corrige uma impressão; ligar o portal
    publica na internet um endereço que aceita CPF e data de nascimento de
    pacientes. Misturar as duas coisas num botão "Salvar" só faz a segunda
    acontecer por acidente.
    """

    class Meta:
        model = ClinicProfile
        fields = ['patient_portal_enabled', 'patient_portal_notice',
                  'patient_portal_requires_recent_visit']
        labels = {
            'patient_portal_enabled': 'Publicar o portal de solicitações',
            'patient_portal_notice': 'Aviso exibido no portal',
            'patient_portal_requires_recent_visit':
                'Recusar pedidos de quem não consulta há mais de 180 dias',
        }
        help_texts = {
            'patient_portal_enabled': 'Enquanto estiver desligado, o endereço responde '
                                      'como inexistente — nem a existência da clínica é '
                                      'confirmada a quem o acessa.',
            'patient_portal_requires_recent_visit':
                'O prazo é o da Resolução CFM nº 2.314/2022 (art. 6º, § 2º) e não se '
                'configura. Quem consultou há mais tempo vê uma tela explicando a norma '
                'e como agendar, em vez do formulário. Padrão da clínica — cada médico '
                'pode decidir diferente para os pacientes dele.',
            'patient_portal_notice': 'Prazo de resposta, o que este canal não atende, '
                                     'orientações. Aparece antes do formulário.',
        }
        widgets = {
            'patient_portal_notice': forms.Textarea(attrs={
                'rows': 3,
                'placeholder': 'Ex.: pedidos são respondidos em até 3 dias úteis. '
                               'Este canal não atende urgências.',
            }),
        }


class AcceptInvitationAccountForm(forms.Form):
    email = forms.EmailField(label='E-mail')
    password1 = forms.CharField(label='Senha', widget=forms.PasswordInput)
    password2 = forms.CharField(label='Confirme a senha', widget=forms.PasswordInput)

    def clean_email(self):
        from catalogs.descartaveis import validar_email_de_cadastro

        email = self.cleaned_data['email'].strip().lower()
        # Conta que já existe não é barrada pela lista: o serviço responde
        # "este e-mail já possui conta, faça login", que é o caminho dela.
        # Antes a recusa de descartável vinha primeiro e mandava a pessoa
        # trocar um e-mail que ela não precisava trocar (revisão de
        # 2026-11-02, C6).
        from accounts.models import User

        if not User.objects.filter(email__iexact=email).exists():
            validar_email_de_cadastro(email)
        return email

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get('password1')
        password2 = cleaned.get('password2')
        if password1 and password2 and password1 != password2:
            self.add_error('password2', 'As senhas não coincidem.')
        if password1:
            try:
                validate_password(password1)
            except forms.ValidationError as error:
                self.add_error('password1', error)
        return cleaned


class ClinicMessageForm(forms.Form):
    """Fale com a NeuroDoc / Envie sugestões.

    Dois campos e nenhum anexo, de propósito. Um campo de arquivo aqui
    viraria, no primeiro mês, exame de paciente no console de quem opera o
    servidor — e essa é a linha que o produto inteiro não atravessa. O que
    se manda daqui é texto sobre o sistema.
    """

    subject = forms.CharField(
        label='Assunto', max_length=140,
        widget=forms.TextInput(attrs={'placeholder': 'Em poucas palavras'}),
    )
    body = forms.CharField(
        label='Mensagem', max_length=4000,
        widget=forms.Textarea(attrs={
            'rows': 6,
            'placeholder': 'Conte o que aconteceu, ou o que faria diferença na sua rotina.',
        }),
    )

    def clean_subject(self):
        assunto = (self.cleaned_data.get('subject') or '').strip()
        if len(assunto) < 3:
            raise forms.ValidationError('Escreva um assunto.')
        return assunto

    def clean_body(self):
        texto = (self.cleaned_data.get('body') or '').strip()
        if len(texto) < 10:
            raise forms.ValidationError('Escreva um pouco mais — assim não dá para ajudar.')
        return texto


class UnidadeForm(forms.ModelForm):
    """Uma unidade da clínica: o nome e o lugar (`docs/specs/2026-12-02-unidades.md`).

    Os rótulos são os da Identidade da clínica, porque são os mesmos campos —
    o endereço que sai no papel e o telefone que o paciente liga. O CNPJ e o
    CNES são do estabelecimento; a validação (raiz do CNPJ, sete dígitos do
    CNES) mora no modelo, que a tela e o serviço chamam do mesmo jeito.
    """

    class Meta:
        model = Unidade
        fields = [
            'nome', 'address_line', 'address_district', 'city', 'state', 'postal_code',
            'phone', 'email', 'cnpj', 'cnes',
        ]
        labels = {
            'nome': 'Nome da unidade',
            'address_line': 'Endereço',
            'address_district': 'Bairro',
            'city': 'Município',
            'state': 'UF',
            'postal_code': 'CEP',
            'phone': 'Telefone',
            'email': 'E-mail de contato',
            'cnpj': 'CNPJ da filial',
            'cnes': 'CNES',
        }
        help_texts = {
            'nome': 'Como a equipe e o paciente reconhecem o lugar: "Paulista", "Moema". '
                    'Com mais de uma unidade, as mensagens dizem "Clínica — Unidade".',
            'cnpj': 'Só se esta unidade é filial com CNPJ próprio — com a mesma raiz '
                    '(os oito primeiros caracteres) do CNPJ da clínica. Vazio usa o da clínica.',
            'cnes': 'O cadastro do estabelecimento no CNES, se houver. Vai na LME e na guia TISS '
                    'do que for atendido aqui.',
        }
        widgets = {
            'nome': forms.TextInput(attrs={'placeholder': 'Ex.: Paulista'}),
            'address_line': forms.TextInput(attrs={'placeholder': 'Rua, número, complemento'}),
            'state': forms.TextInput(attrs={'maxlength': '2', 'placeholder': 'SP'}),
            'postal_code': forms.TextInput(attrs={'placeholder': '01310-100'}),
            'phone': forms.TextInput(attrs={'inputmode': 'tel', 'placeholder': '(11) 3333-0000'}),
            'cnpj': forms.TextInput(attrs={'placeholder': '00.000.000/0002-00'}),
            'cnes': forms.TextInput(attrs={'inputmode': 'numeric', 'maxlength': '7'}),
        }

    #: Com máscara cabe 18 caracteres; a coluna guarda 14. Sem isto, quem
    #: digitava "11.444.777/0002-42" levava "no máximo 14 caracteres" antes de
    #: a máscara sair (achado pelo `check_unidades_cadastro`).
    cnpj = forms.CharField(
        label='CNPJ da filial', max_length=18, required=False,
        widget=forms.TextInput(attrs={'placeholder': '00.000.000/0002-00'}),
    )

    def __init__(self, *args, tenant_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cnpj'].help_text = self.Meta.help_texts['cnpj']
        # A clínica antes de validar: a regra do CNPJ (mesma raiz da clínica)
        # mora no modelo e pergunta por ela. Sem isto, toda filial era
        # recusada como "organização cadastrada por CPF".
        if tenant_id is not None and not self.instance.tenant_id:
            self.instance.tenant_id = tenant_id

    def clean_nome(self):
        return ' '.join((self.cleaned_data.get('nome') or '').split())

    def clean_cnpj(self):
        from base.validators import normalizar_cnpj

        return normalizar_cnpj(self.cleaned_data.get('cnpj') or '')

    def clean_state(self):
        return (self.cleaned_data.get('state') or '').upper()

    def dados(self):
        """Só os campos da tela, para o serviço gravar e a trilha contar."""
        return {campo: self.cleaned_data.get(campo, '') or '' for campo in self.Meta.fields}
