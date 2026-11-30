# FísicaFlow

O FísicaFlow é uma plataforma gratuita de apoio ao estudo de Física. Ela reúne materiais, simuladores e ferramentas para organizar a rotina de estudos. A proposta é ajudar estudantes a relacionar os conceitos da disciplina com situações do dia a dia.

> **Situação do projeto:** em desenvolvimento, como Projeto Integrador.

## Para quem é este projeto?

Este repositório é destinado a estudantes, docentes, pessoas desenvolvedoras e qualquer pessoa interessada em conhecer ou contribuir com o projeto. As instruções abaixo buscam explicar os passos sem exigir experiência prévia com Flask.

## O que você encontra na plataforma

- **Materiais de Física:** tópicos com explicações, resumos, exemplos e recursos de apoio. Docentes podem cadastrar e editar conteúdos.
- **Simulados:** questões de múltipla escolha com correção automática.
- **Simuladores:** experiências interativas no navegador para explorar variáveis e observar seus efeitos.
- **Organização dos estudos:** recursos de metas, tarefas, agenda e sessões de foco.
- **Acompanhamento:** progresso e recursos de pontos, equipes e ranking.

O FísicaFlow complementa o Google Sala de Aula. Ele não gerencia turmas, entregas ou notas escolares.

## Acessibilidade e inclusão

Queremos que as informações deste projeto sejam compreensíveis e que a plataforma possa ser usada pelo maior número possível de pessoas. Este README usa linguagem direta e apresenta os comandos por sistema operacional. Se encontrar uma barreira de acesso, uma instrução confusa ou um problema de acessibilidade na plataforma, abra uma issue neste repositório descrevendo o que aconteceu e, se puder, os passos para reproduzir o problema.

Esta intenção não significa que todos os recursos já atendam a um padrão de acessibilidade. A acessibilidade da interface deve ser avaliada e aprimorada continuamente.

## Tecnologias

- **Servidor:** Python e Flask.
- **Interface:** HTML, CSS, JavaScript e Canvas.
- **Banco de dados:** PostgreSQL na configuração usada pelo projeto; SQLite e MySQL também são aceitos.
- **Acesso:** integração OAuth2 com o SUAP.

## Executar no seu computador

### Antes de começar

Instale o Python e o Git. O projeto usa um ambiente virtual para manter as dependências isoladas de outros projetos Python. Os comandos abaixo usam `python`; em alguns sistemas, pode ser necessário usar `python3`.

### 1. Obter os arquivos

Se você já usa Git, clone o repositório e entre na pasta criada:

```bash
git clone <endereço deste repositório>
cd Plataforma-Fisica
```

O endereço pode ser copiado na página do repositório, no botão **Code**. Se não quiser usar Git, baixe o repositório como arquivo ZIP pela página e extraia os arquivos.

### 2. Criar e ativar um ambiente virtual

No Windows, pelo PowerShell:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

No Windows, pelo Prompt de Comando:

```bat
python -m venv venv
venv\Scripts\activate.bat
```

No macOS ou Linux:

```bash
python3 -m venv venv
source venv/bin/activate
```

Quando o ambiente estiver ativo, o nome `venv` costuma aparecer no início da linha do terminal.

### 3. Instalar as dependências

Com o ambiente virtual ativo, execute:

```bash
python -m pip install -r requirements.txt
```

### 4. Iniciar a aplicação

```bash
python -m flask --app run run --debug
```

Abra [http://127.0.0.1:5000](http://127.0.0.1:5000) no navegador. Para encerrar a aplicação, volte ao terminal e pressione `Ctrl+C`.

## Configurar o acesso pelo SUAP

O login pelo SUAP precisa de credenciais OAuth2. Elas não são necessárias para instalar as dependências, mas são necessárias para usar esse método de login.

1. Faça uma cópia do arquivo `.env.example` e chame a cópia de `.env`, na pasta principal do projeto.
2. Inclua na cópia as credenciais fornecidas ao registrar a aplicação OAuth2 no SUAP:

   ```dotenv
   SUAP_CLIENT_ID=seu_client_id
   SUAP_CLIENT_SECRET=seu_client_secret
   ```

3. Cadastre no SUAP o endereço de retorno correspondente ao endereço usado no navegador:
   - `http://127.0.0.1:5000/login/suap/callback`, ou
   - `http://localhost:5000/login/suap/callback`.

   Esses endereços são diferentes para o SUAP. Cadastre o que corresponde ao endereço usado. Em um ambiente publicado, configure o endereço HTTPS do site, mantendo o final `/login/suap/callback`.

O arquivo `.env.example` reflete a configuração PostgreSQL usada atualmente no projeto. Para SQLite, defina `CURRENT_DATABASE=sqlite`; nesse modo, o aplicativo cria `app.db` na pasta do projeto e não precisa das variáveis de conexão. Para PostgreSQL ou MySQL, preencha `DB_USERNAME`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` e `DB_NAME`. Nunca compartilhe credenciais nem publique o arquivo `.env`; o `.env.example` contém apenas campos de exemplo.

### Importar turmas do Google Sala de Aula

Para habilitar a importação, registre um cliente OAuth 2.0 no Google Cloud, ative a Google Classroom API e configure a URL de retorno da aplicação. Em desenvolvimento local, use `http://127.0.0.1:5000/professor/google-classroom/callback` (ou o mesmo endereço com `localhost`, se esse for o host usado no navegador). Coloque o ID e o segredo do cliente no `.env` como `GOOGLE_CLASSROOM_CLIENT_ID` e `GOOGLE_CLASSROOM_CLIENT_SECRET`. Gere também uma chave de criptografia e defina `GOOGLE_TOKEN_ENCRYPTION_KEY`, conforme a instrução no `.env.example`.

O professor conecta a conta Google, escolhe uma turma ativa e revisa a lista de estudantes antes de confirmar. A importação cria a turma no FísicaFlow e registra convites para os endereços de e-mail disponíveis. Cada estudante precisa aceitar o convite na opção **Turmas**. A integração consulta apenas turmas e listas de estudantes; não importa atividades nem notas.

## Organização dos arquivos

```text
app/
├── models/       # Estruturas dos dados
├── services/     # Regras e operações da aplicação
├── templates/    # Páginas apresentadas no navegador
├── static/       # Estilos, scripts e imagens
└── routes.py     # Endereços e páginas da aplicação
run.py            # Inicialização da aplicação
requirements.txt  # Dependências Python
README.md         # Este guia
```

## Equipe

**Estudantes**

- Débora Alice de Oliveira Santos
- Maria Helen Moreno de Araújo
- Joanny Câmara Maranhão

**Orientação**

- Bruna Raissa Gomes dos Santos Batista
- Leo Moreira Silva
- Adorilson Bezerra
