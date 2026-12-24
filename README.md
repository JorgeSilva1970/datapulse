# 🔄 DataPulse — da origem ao insight

Plataforma Python de ingestão, ETL, qualidade, análise e agente IA. Segue os três pilares do vídeo *Data By Design* (Kahan Data
Solutions) — origens, núcleo central, insights — e acrescenta testes antes de publicar, quarentena, linhagem e aprovação humana.

## Arquitetura
```
 ORIGENS                    NÚCLEO CENTRAL (PostgreSQL)                         INSIGHTS
 Ficheiros ─┐          ┌─ raw ──► staging ──► warehouse ──► marts ─┐        ┌─ Dashboard
 Bases dados├─ ingestão┤   │ texto   │ receita    │ SQL        │ SQL  ├────────┼─ Agente IA (só leitura)
 APIs ──────┘          └───┘         ▼            ▼            ▼     ┘        └─ Laboratório SQL · CSV/Excel
                                quarantine   escrever → testar → publicar
                    meta: origens · receitas · modelos e versões · testes · execuções · auditoria
 VS Code → GitHub (testes em cada push) → Render (web + cron diário + PostgreSQL)
```

| Decisão | Razão |
|---|---|
| **Uma base PostgreSQL com esquemas** | Simples de operar no Render; o disco do serviço web é efémero, por isso nada fica em ficheiros |
| **raw guarda tudo como texto** | Preserva zeros à esquerda e formatos; uma mudança na origem não quebra a carga |
| **Receitas e modelos declarativos** | Repetíveis, versionados e exportáveis em JSON |
| **Escrever–testar–publicar** | Se um teste falha, os dashboards continuam com a última versão boa |
| **SQL PostgreSQL em todo o lado** | Em local corre em DuckDB, sem instalar nada; a tradução é automática |
| **O agente propõe, a pessoa aprova** | Nenhuma alteração ao pipeline é feita só pela IA |

## Executar em local (VS Code)
```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
streamlit run app.py
```
No painel inicial, carregue em **Carregar projeto de demonstração**. Testes: `pip install pytest` e `python -m pytest -q`.

Para testar o agente com a API real, preencha `ANTHROPIC_API_KEY` no `.env` e execute `python -m jobs.testar_agente`.

## Publicar (GitHub → Render)
```bash
git init && git add . && git commit -m "DataPulse 1.0"
git branch -M main
git remote add origin https://github.com/JorgeSilva1970/datapulse.git
git push -u origin main
```
Crie antes o repositório vazio `datapulse` no GitHub. Depois, no Render: **New → Blueprint** → repositório. Indique `APP_PASSWORD`
(sem ela, a app não abre) e `ANTHROPIC_API_KEY`. A `APP_SECRET_KEY` é gerada automaticamente.

**Custos:** os planos do `render.yaml` são pagos. Para experimentar, mude a base e o serviço web para `plan: free` e apague o bloco do
cron, que não tem plano gratuito. A base gratuita expira ao fim de 30 dias e o serviço web adormece após 15 minutos sem uso.

## Ver o ERD no pgAdmin
Em cada execução, a aplicação cria no PostgreSQL as chaves primárias e estrangeiras. O pgAdmin desenha o diagrama a partir delas:
1. No Render, copie os dados da **External Database URL** da base `datapulse-db`.
2. No pgAdmin: **Register → Server**. Preencha host, porta 5432, base, utilizador e senha; em *Parameters*, **SSL mode = require**.
3. Botão direito no esquema **warehouse** → opção de gerar o ERD. Pelo esquema, e não pela base inteira, o diagrama fica sem as outras camadas.

Use o pgAdmin para consultar. As tabelas são recriadas em cada execução: altere o modelo na aplicação, não no pgAdmin.
Em modo local (DuckDB) use a página **Diagrama ERD**, porque o pgAdmin só se liga a PostgreSQL.

## Utilizador só de leitura para o agente (recomendado em produção)
O SQL do agente já é validado e corre em transação só de leitura. Para uma segunda barreira, crie na base de dados:
```sql
CREATE ROLE datapulse_ro LOGIN PASSWORD 'escolha-uma-senha';
GRANT USAGE ON SCHEMA staging, warehouse, marts TO datapulse_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA staging, warehouse, marts TO datapulse_ro;
-- as tabelas são recriadas em cada execução: esta linha dá acesso às futuras (executar com o utilizador da aplicação)
ALTER DEFAULT PRIVILEGES IN SCHEMA staging, warehouse, marts GRANT SELECT ON TABLES TO datapulse_ro;
```
Defina `DATABASE_URL_RO` com esse utilizador. O Laboratório SQL usa a mesma ligação e deixa de poder ler raw e a quarentena.

## Estrutura
```
app.py · views/          interface (Streamlit)
core/ingest.py           ficheiros, bases de dados, APIs → raw
core/profile.py          deteção de tipos, formatos e dados pessoais
core/clean.py            receitas raw → staging e quarentena
core/modeling.py         análise dimensional, geração de esquemas e chaves PK/FK
core/history.py          histórico de dimensões (SCD tipo 2)
core/industries.py       modelos por setor, indicadores e exemplos
core/erd.py              diagrama ERD e exportação
core/quality.py          testes
core/pipeline.py         grafo, execução e publicação segura
core/sqlguard.py         validação do SQL
core/agent.py            agente Claude e ferramentas
core/db.py · meta.py     PostgreSQL/DuckDB e metadados
core/project_io.py       exportar/importar o projeto
jobs/run_pipeline.py     execução agendada
tests/                   testes automáticos (DuckDB e PostgreSQL)
```

## Limites
- Um só utilizador ou equipa, com palavra-passe única. Não há perfis de acesso.
- A limpeza corre em memória: 200 000 linhas por carga no plano starter (`MAX_ROWS`).
- O histórico (SCD tipo 2) usa a data da carga e fica no esquema `history`, que não se pode refazer: garanta cópias de segurança.
- Não há streaming nem BigQuery/Snowflake nesta versão.
