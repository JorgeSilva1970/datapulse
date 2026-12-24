import streamlit as st

from core import db, erd
from views.common import guide

st.title("🕸️ Diagrama ERD")
guide("diagrama")
layers = st.multiselect("Camadas", ["warehouse", "staging", "marts"], ["warehouse"])
e = erd.current(tuple(layers))
if not e["tabelas"]:
    st.info("Ainda não há tabelas nesta camada. Gere o modelo em **3 · Esquema dimensional**.")
    st.stop()
names = list(e["tabelas"])
if len(names) > 12:
    pick = st.multiselect("Tabelas", names, names[:12], help="Escolha as que quer ver, para o diagrama ficar legível.")
    e = {"tabelas": {k: v for k, v in e["tabelas"].items() if k in pick}, "relacoes": [r for r in e["relacoes"] if r["filho"] in pick and r["pai"] in pick]}
st.markdown(f"Esquema atual: **{erd.classify(e)}** · {len(e['tabelas'])} tabelas · {len(e['relacoes'])} relações")
if not e["relacoes"]:
    st.warning("Não há relações definidas. Crie testes «Existe noutra tabela» em **5 · Qualidade** ou use o assistente em **3 · Esquema dimensional**.")
full = st.toggle("Mostrar todas as colunas")
st.graphviz_chart(erd.dot(e, 500 if full else 10), width="stretch")
st.subheader("Exportar")
a, b = st.columns(2)
a.download_button("⬇️ SQL (PostgreSQL)", erd.ddl(e), "erd.sql", help="Estrutura e chaves, sem dados. Pode executá-lo numa base vazia.")
b.download_button("⬇️ Mermaid para o GitHub", "```mermaid\n" + erd.mermaid(e) + "```\n", "erd.md", help="O GitHub desenha o diagrama ao abrir o ficheiro.")
with st.expander("Ver no pgAdmin"):
    if db.is_pg():
        st.markdown("As chaves já estão na base de dados. No pgAdmin, ligue-se com a **External Database URL** do Render (SSL mode = require) e gere o ERD "
                    "com o botão direito no esquema **warehouse**. Os passos completos estão no README.")
    else:
        st.markdown("Está em modo local (DuckDB). O pgAdmin só se liga a PostgreSQL: funciona com a versão publicada no Render, ou em local se definir `DATABASE_URL`.")
