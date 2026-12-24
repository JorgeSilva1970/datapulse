import io

import streamlit as st

from core import config, sqlguard
from views.common import num

st.title("🧪 Laboratório SQL")
st.caption(f"Consultas só de leitura em qualquer camada, em dialeto PostgreSQL. Máximo: 10 000 linhas e {config.SQL_TIMEOUT_S} s.")
sql = st.text_area("SELECT", height=200, placeholder="SELECT *\nFROM marts.demo_vendas_regiao")
if st.button("▶️ Executar", type="primary", disabled=not sql.strip()):
    try:
        st.session_state["lab"] = sqlguard.run(sql, (*config.LAYERS, "quarantine", "history"), 10000)
    except Exception as exc:  # noqa: BLE001 — erros de SQL do utilizador
        st.session_state.pop("lab", None)
        st.error(str(exc)[:800])
df = st.session_state.get("lab")
if df is not None:
    st.caption(f"{num(len(df))} linhas")
    st.dataframe(df, hide_index=True, width="stretch")
    a, b = st.columns(2)
    a.download_button("⬇️ CSV", df.to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig"), "consulta.csv")
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    b.download_button("⬇️ Excel", buf.getvalue(), "consulta.xlsx")
