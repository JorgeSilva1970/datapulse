import streamlit as st

st.title("📚 Metodologia")
st.markdown("""
### Ponto de partida
O vídeo *Data By Design: The Art of Building A Data Warehouse* (Kahan Data Solutions) organiza a arquitetura em três pilares —
origens, núcleo central e insights — antes da escolha de ferramentas. O DataPulse segue essa ordem e acrescenta controlo de
qualidade, governação e um agente.

| Pilar | No DataPulse |
|---|---|
| **Origens** | Ficheiros, bases de dados e APIs |
| **Núcleo central** | PostgreSQL com raw → staging → warehouse → marts, orquestração e testes |
| **Insights** | Dashboard, laboratório SQL e agente IA |

### Métodos aplicados
| Método | Para que serve | Onde está |
|---|---|---|
| **ELT em camadas** | Guardar o original e transformar depois; é possível refazer tudo | Ingestão e limpeza |
| **Modelação dimensional** (Kimball) | Factos (`fct_`) e dimensões (`dim_`) fáceis de consultar | Modelos SQL |
| **Estrela, floco de neve e constelação** | Escolher o desenho a partir dos dados, com justificação | Esquema dimensional |
| **Histórico (SCD tipo 2)** | Cada facto fica ligado à versão da dimensão válida na sua data | Esquema dimensional |
| **Matriz de processos** (*bus matrix*) | Ver que dimensões cada processo partilha, por setor | Setor e indicadores |
| **Chaves primárias e estrangeiras** | Relações visíveis no ERD, no pgAdmin e noutras ferramentas | Diagrama ERD |
| **Write–Audit–Publish** | Escrever à parte, testar e só depois publicar | Execução |
| **Contratos de dados** | Regras explícitas de chave, intervalo, relação e atualidade | Qualidade |
| **Quarentena** | Nenhuma linha desaparece sem motivo registado | Limpeza |
| **Carga incremental e idempotência** | Repetir uma carga não duplica dados | Ingestão (upsert e marca de progresso) |
| **Linhagem** | Saber de onde vem cada número e o que uma alteração afeta | Catálogo |
| **Pessoa no circuito** | A IA propõe, a pessoa aprova | Agente IA |

### Que desenho escolher
| Desenho | Quando convém | Suporte |
|---|---|---|
| **Estrela** | Ponto de partida habitual: consultas simples e poucas junções | ✅ gerado |
| **Floco de neve** | Hierarquias grandes ou usadas por várias tabelas | ✅ gerado |
| **Constelação** | Vários processos (vendas, stocks…) com dimensões comuns | ✅ gerado |
| **Tabela larga** | Alimentar dashboards; complementa a estrela, não a substitui | ✅ opcional |
| **Data Vault** | Muitas fontes, auditoria e histórico integral | — não incluído |

A análise procura chaves (valores únicos), relações (valores de uma coluna contidos na chave de outra) e hierarquias
(cada valor de uma coluna corresponde sempre ao mesmo valor de outra). São indícios medidos nos dados atuais: podem ser
coincidência em tabelas pequenas, por isso a confirmação é sua.

### Pontuação de qualidade
40% completude (células preenchidas) + 40% validade (valores compatíveis com o tipo detetado) + 20% unicidade (linhas não repetidas).
Os pesos são uma convenção desta aplicação: servem para comparar versões da mesma tabela, não para certificar dados.

### Limites a ter presentes
- A limpeza corre em memória: adequada até às centenas de milhares de linhas. Acima disso, convém filtrar na origem ou evoluir para dbt com um motor dedicado.
- A deteção de dados pessoais usa padrões e nomes de colunas; não substitui a avaliação do responsável pelos dados.
- Pseudonimizar não é anonimizar: perante o RGPD, os dados continuam a ser pessoais.
- O histórico começa na primeira execução e tem a data da carga, não a da alteração na origem. Em estrela, os atributos vindos de outra dimensão são sempre os atuais.
- Os modelos por setor são pontos de partida genéricos, não normas: valide-os com quem conhece o negócio.
- As respostas do agente podem estar erradas. Consulte o SQL executado antes de decidir.
""")
