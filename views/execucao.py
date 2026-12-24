import pandas as pd
import plotly.express as px
import streamlit as st

from core import meta, pipeline
from views.common import ICON, guide, run_pipeline, steps_table

st.title("⚙️ 6 · Execução")
guide("execucao")
try:
    nodes = pipeline.order()
except ValueError as exc:
    st.error(str(exc))
    nodes = []
c = st.columns([3, 2])
start = c[0].selectbox("O que executar", ["Tudo"] + [n for n in nodes if not n.startswith("raw.")], help="Ao escolher um passo, executa também tudo o que depende dele.")
ing = c[1].checkbox("Atualizar as origens agendadas", True)
if st.button("▶️ Executar", type="primary"):
    run_pipeline(None if start == "Tudo" else start, ing)
runs = meta.runs(100)
if runs.empty:
    st.stop()
st.subheader("Histórico")
r = runs.copy()
r["segundos"] = (pd.to_datetime(r["finished_at"]) - pd.to_datetime(r["started_at"])).dt.total_seconds()
lab = {x.id: f"{ICON.get(x.status, '')} {x.started_at:%d/%m/%Y %H:%M} · {x.trigger_kind} · {x.summary}" for x in r.itertuples()}
rid = st.selectbox("Execução (hora UTC)", list(lab), format_func=lab.get)
steps_table(meta.run_steps(rid))
if len(r) > 2:
    st.plotly_chart(px.bar(r, x="started_at", y="segundos", color="status", title="Duração das execuções",
                           color_discrete_map={"sucesso": "#2a9d8f", "com avisos": "#e9a13b", "falhou": "#c1121f"}), width="stretch")
