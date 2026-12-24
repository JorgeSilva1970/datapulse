import streamlit as st

from core import agent, charting, config, db, meta
from views.common import guide

st.title("📊 Dashboard")
guide("dashboard")
marts = db.tables("marts")["tabela"].tolist()
if not marts:
    st.info("O dashboard lê a camada marts. Crie um modelo em **4 · Modelos SQL** ou carregue a demonstração no painel inicial.")
    st.stop()
with st.expander("➕ Novo gráfico", expanded=not meta.charts()):
    c = st.columns(3)
    tb = c[0].selectbox("Tabela", marts)
    tipo = c[1].selectbox("Tipo", charting.TYPES)
    title = c[2].text_input("Título", f"{tb}")
    cols = db.columns("marts", tb)
    nums = [n for n, t in cols if any(k in t.lower() for k in ("int", "double", "numeric", "decimal", "real", "float"))] or [n for n, _ in cols]
    alln = [n for n, _ in cols]
    c = st.columns(4)
    x = c[0].selectbox("Eixo X / etiqueta", alln)
    y = c[1].selectbox("Valor", nums, index=len(nums) - 1)
    ag = c[2].selectbox("Agregação", list(charting.AGG), help="Cuidado ao somar médias ou percentagens: use Média ou agregue no modelo SQL.")
    cor = c[3].selectbox("Cor (série)", [""] + alln)
    cfg = {"tabela": tb, "tipo": tipo, "x": x, "y": y, "agregacao": ag, "cor": "" if cor == x else cor}
    b1, b2 = st.columns(2)
    if b1.button("👁️ Pré-visualizar"):
        try:
            d = charting.data(cfg)
            if tipo in ("Tabela", "Indicador"):
                st.dataframe(d, hide_index=True)
            else:
                st.plotly_chart(charting.figure(cfg, d, title), width="stretch")
        except Exception as exc:  # noqa: BLE001
            st.error(str(exc)[:300])
    if b2.button("📌 Guardar no dashboard", type="primary"):
        meta.save_chart(title, cfg)
        st.rerun()
blocks = []
grid = st.columns(2)
for i, ch in enumerate(meta.charts()):
    with grid[i % 2].container(border=True):
        cfg = ch["config"]
        try:
            d = charting.data(cfg)
            blocks.append((ch["title"], d))
            if cfg["tipo"] == "Indicador":
                v = d.iloc[0, 0]
                st.metric(ch["title"], "—" if v is None else f"{float(v):,.2f}".replace(",", " ").replace(".", ","))
            elif cfg["tipo"] == "Tabela":
                st.markdown(f"**{ch['title']}**")
                st.dataframe(d, hide_index=True, width="stretch", height=360)
            else:
                st.plotly_chart(charting.figure(cfg, d, ch["title"]), width="stretch", key=ch["id"])
        except Exception as exc:  # noqa: BLE001 — um gráfico com erro não derruba a página
            st.markdown(f"**{ch['title']}**")
            st.error(str(exc)[:300])
        a, b = st.columns([5, 1])
        a.caption(f"marts.{cfg['tabela']} · {cfg.get('agregacao', '')}")
        if b.button("🗑️", key=f"x_{ch['id']}", help="Remover do dashboard"):
            meta.delete_chart(ch["id"])
            st.rerun()
if blocks:
    st.subheader("🤖 Leitura executiva")
    if not config.ai_enabled():
        st.caption("Defina ANTHROPIC_API_KEY para gerar a interpretação dos gráficos.")
    elif st.button("Interpretar o dashboard"):
        with st.spinner("A analisar…"):
            try:
                st.session_state["narr"] = agent.narrate(blocks)
            except Exception as exc:  # noqa: BLE001
                st.error(f"Erro na API: {str(exc)[:300]}")
    if st.session_state.get("narr"):
        st.markdown(st.session_state["narr"])
        st.caption("Gerado por IA a partir dos dados visíveis. Confirme antes de decidir.")
