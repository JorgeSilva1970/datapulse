"""Textos de ajuda da interface."""
GUIDES = {
    "ingestao": """
Traz os dados para a camada **raw**, exatamente como estão na origem.

1. **Ficheiro** — CSV, Excel, JSON, GeoJSON ou Parquet. Codificação e separador são detetados.
2. **Base de dados** — PostgreSQL, MySQL/MariaDB ou SQL Server, com um `SELECT`. Use um utilizador só de leitura na origem.
3. **API** — endereço que devolva JSON ou CSV, com paginação e autenticação opcionais.

**Modo de carga:** *Substituir tudo* para listas completas; *Acrescentar* para registos sempre novos; *Atualizar por chave*
quando a origem traz registos novos e alterados.""",
    "limpeza": """
Transforma **raw → staging** com uma receita que fica guardada e volta a ser aplicada em cada execução.

1. Veja o **perfil**: tipos detetados, vazios, inválidos e possíveis dados pessoais.
2. Ajuste a **receita** coluna a coluna. As sugestões são automáticas, mas confirme as assinaladas como ambíguas.
3. **Simule** para ver o que sai e o que é rejeitado; depois **guarde e execute**.

Linhas que não cumprem a receita vão para a **quarentena**, com o motivo. Se passarem do limite, a tabela não é publicada.""",
    "setor": """
Adapta a aplicação ao seu negócio: o setor orienta o esquema, os indicadores e as respostas do agente.

1. Escolha o setor e descreva o negócio numa ou duas frases.
2. Veja que processos e dimensões são habituais e o que lhe falta.
3. Descarregue modelos de ficheiro, carregue um **exemplo fictício** ou crie os **indicadores** com os seus dados.

Se o seu setor não estiver na lista, escolha *Outro* e descreva-o: tudo o resto funciona da mesma forma.""",
    "esquema": """
A aplicação analisa as tabelas limpas e propõe o desenho do *data warehouse*. Não altera nada até carregar em **Gerar**.

1. Escolha as tabelas e carregue em **Analisar**.
2. Confirme os **papéis** (facto = acontecimentos com medidas; dimensão = quem, o quê, onde) e as **relações**.
3. Compare **estrela** e **floco de neve**, veja o diagrama e gere os modelos e testes.

Com dois ou mais factos a partilhar dimensões, o resultado é uma **constelação**, em qualquer dos estilos.""",
    "diagrama": """
Mostra as tabelas do warehouse e as ligações entre elas. **PK** = chave primária, **FK** = chave estrangeira; o pé de galinha indica o lado «muitos».
Linha tracejada = relação com severidade «aviso».

As ligações vêm dos testes **Existe noutra tabela**, na página Qualidade: criar um teste desses acrescenta a ligação ao diagrama.""",
    "modelos": """
Escreva um `SELECT` em SQL PostgreSQL; a aplicação cria a tabela.

- **warehouse** — lógica de negócio: factos (`fct_`) e dimensões (`dim_`). Lê de staging e warehouse.
- **marts** — tabelas prontas para dashboards e para o agente.

As dependências são deduzidas do próprio SQL: basta escrever `staging.tabela`. Cada gravação cria uma versão que pode repor.""",
    "qualidade": """
Um teste é uma regra que os dados têm de cumprir **antes** de a tabela ser publicada.

- **erro** — bloqueia a publicação, mantém a versão anterior e trava o que depende dela.
- **aviso** — publica, mas assinala na execução.

Comece pelas chaves (únicas e não vazias) e pelas relações entre tabelas.""",
    "execucao": """
Executa tudo pela ordem das dependências: origens agendadas → limpeza → modelos.
Se um passo falha, só os que dependem dele são ignorados; os restantes ramos continuam.
No Render, o *cron job* faz esta mesma execução todos os dias.""",
    "dashboard": """
Crie gráficos a partir das tabelas **marts** e guarde-os no painel. A leitura por IA usa apenas os dados visíveis nos gráficos.""",
    "agente": """
Pergunte em linguagem natural. O agente consulta os dados com SQL só de leitura e mostra as consultas que fez.

Pode também pedir-lhe que **construa**: *«propõe uma tabela de vendas por cliente»*, *«que testes faltam?»*, *«porque falhou a última execução?»*.
As propostas só são aplicadas depois de as aprovar.""",
}
