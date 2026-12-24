import streamlit as st

from core import config, db, demo, meta, pipeline
from views.common import ICON, kpi, num, show_flash

st.title("🏠 Painel do pipeline")
show_flash()
t = db.tables()
runs = meta.runs(30)
last = runs.iloc[0] if not runs.empty else None

c = st.columns(4)
kpi(c[0], "Origens", len(meta.sources()))
kpi(c[1], "Tabelas publicadas", int(t["esquema"].isin(["staging", "warehouse", "marts"]).sum()))
q = t[t["esquema"] == "quarantine"]
kpi(c[2], "Linhas em quarentena", num(sum(db.count("quarantine", x) for x in q["tabela"])))
kpi(c[3], "Última execução", f"{ICON.get(last['status'], '')} {last['status']}" if last is not None else "—")
st.write("")

if t.empty:
    st.info("Ainda não há dados. Comece em **1 · Ingestão** ou carregue a demonstração para ver o processo completo a funcionar.")
    if st.button("🎬 Carregar projeto de demonstração", type="primary",
                 help="Dados fictícios com erros propositados: formatos de data misturados, duplicados e valores inválidos."):
        with st.spinner("A carregar, limpar, modelar e testar…"):
            r = demo.load()
        flash_txt = f"Demonstração pronta: {r['summary']}. Veja o Dashboard ou a página de Execução."
        st.session_state.setdefault("_flash", []).append((flash_txt, "✅"))
        st.rerun()
    st.stop()

st.subheader("Fluxo de dados")
status = {}
if last is not None:
    status = dict(zip(*[meta.run_steps(last["id"])[k] for k in ("node", "status")]))
try:
    st.graphviz_chart(pipeline.dot(pipeline.graph(), status), width="stretch")
    st.caption("Contorno: verde = ok · laranja = com avisos · vermelho = falhou · cinzento = ignorado ou não executado.")
except ValueError as exc:
    st.error(str(exc))

a, b = st.columns(2)
with a:
    st.subheader("Execuções recentes")
    if runs.empty:
        st.caption("Ainda não houve execuções.")
    for r in runs.head(6).itertuples():
        st.markdown(f"{ICON.get(r.status, '')} **{r.started_at:%d/%m %H:%M}** · {r.trigger_kind} · {r.summary}")
with b:
    st.subheader("Próximos passos")
    recs, mods, tests = meta.recipes(), meta.models(), meta.tests()
    todo = []
    miss = [x for x in t[t["esquema"] == "raw"]["tabela"] if x not in recs]
    if miss:
        todo.append(f"🧹 Sem receita de limpeza: {', '.join(miss)}")
    if not mods:
        todo.append("⭐ Gere o modelo do warehouse em «3 · Esquema dimensional»")
    cov = {x["target"] for x in tests}
    un = [f"{m['layer']}.{m['name']}" for m in mods if f"{m['layer']}.{m['name']}" not in cov]
    if un:
        todo.append(f"✅ Modelos sem testes: {', '.join(un)}")
    if len(q):
        todo.append(f"🔍 Rever a quarentena: {', '.join(q['tabela'])}")
    if not config.ai_enabled():
        todo.append("🤖 Defina ANTHROPIC_API_KEY para ativar o agente")
    for x in todo or ["Tudo em ordem."]:
        st.markdown(f"- {x}")
