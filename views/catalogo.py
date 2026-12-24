import pandas as pd
import streamlit as st

from core import config, db, meta, pipeline
from views.common import num, pick_table

st.title("🗂️ Catálogo & linhagem")
sel = pick_table("Tabela", ("marts", "warehouse", "history", "staging", "raw"))
if not sel:
    st.info("Ainda não há tabelas.")
    st.stop()
schema, table = sel.split(".")
m = next((x for x in meta.models() if x["layer"] == schema and x["name"] == table), None)
st.markdown(f"### {sel}")
st.caption(f"{config.LAYER_LABEL[schema]} · {num(db.count(schema, table))} linhas" + (f" · {m['description']}" if m and m["description"] else ""))
a, b = st.columns([2, 3])
with a:
    st.dataframe(pd.DataFrame(db.columns(schema, table), columns=["Coluna", "Tipo"]), hide_index=True, width="stretch")
with b:
    st.dataframe(db.read(schema, table, 50), hide_index=True, width="stretch", height=360)
st.subheader("Linhagem")
st.caption("De onde vêm os dados e o que é afetado se esta tabela mudar.")
try:
    st.graphviz_chart(pipeline.dot(pipeline.graph(), focus=sel), width="stretch")
except (ValueError, KeyError) as exc:
    st.error(str(exc))
if m:
    with st.expander("SQL do modelo"):
        st.code(m["sql"], language="sql")
ts = meta.tests(sel)
st.caption(f"Testes ativos: {len(ts)}" + ("" if ts else " — sem garantias de qualidade"))
