import streamlit as st

from core import config, db, industries, meta
from views.common import flash, guide, run_pipeline, show_flash

st.title("🏭 0 · Setor e indicadores")
show_flash()
guide("setor")
code, desc = industries.current()
opts = [*industries.SECTORS, industries.OTHER]
c = st.columns([1, 2])
sel = c[0].selectbox("Setor", opts, opts.index(code) if code in opts else len(opts) - 1, format_func=lambda k: industries.SECTORS[k]["nome"] if k in industries.SECTORS else "Outro")
txt = c[1].text_area("Descreva o negócio e as decisões que quer apoiar", desc, height=90, max_chars=1000, help="O agente usa este texto como contexto. Não inclua dados pessoais ou confidenciais.")
if st.button("💾 Guardar", type="primary"):
    meta.save_setting("setor", sel)
    meta.save_setting("negocio", txt.strip())
    flash("Setor guardado. O esquema dimensional e o agente passam a tê-lo em conta.")
    st.rerun()
if sel == industries.OTHER:
    st.info("Sem modelo de referência: a análise dos dados funciona da mesma forma. " + ("Peça ao **Agente IA** que proponha processos e indicadores a partir da sua descrição."
            if config.ai_enabled() else "Com ANTHROPIC_API_KEY definida, o agente pode propor processos e indicadores a partir da sua descrição."))
    st.stop()
s = industries.SECTORS[sel]
st.warning("**Cuidados:** " + s["cuidados"])
t1, t2, t3 = st.tabs(["Modelo de referência", "Os meus dados", "Exemplo fictício"])
with t1:
    st.markdown("**Processos e dimensões** (● = o processo usa a dimensão)")
    st.dataframe(industries.matrix(sel), hide_index=True, width="stretch")
    st.markdown("**Indicadores**")
    st.dataframe([{"Indicador": k[1], "Processo": k[2], "Fórmula": k[3]} for k in s["indicadores"]], hide_index=True, width="stretch")
    st.markdown("**Histórico recomendado:** " + ", ".join(s["historico"]))
    f = st.selectbox("Modelo de ficheiro", [*s["factos"], *s["dimensoes"]])
    st.download_button("⬇️ Descarregar CSV com as colunas", industries.template_csv(sel, f).encode("utf-8-sig"), f"{f}.csv")
with t2:
    st.dataframe(industries.match(sel, db.tables("staging")["tabela"].tolist()), hide_index=True, width="stretch")
    st.caption("Comparação pelos nomes das tabelas. O que falta não é obrigatório: depende das decisões que quer apoiar.")
    models, missing = industries.kpi_models(sel)
    if models:
        st.markdown("**Indicadores que já pode criar:** " + "; ".join(m["description"].removeprefix("Indicadores mensais: ") for m in models))
        over = [m["name"] for m in models if any(x["name"] == m["name"] and x["sql"] != m["sql"] for x in meta.models())]
        if over:
            st.warning("Substitui: " + ", ".join(over) + " (a versão atual fica no histórico).")
        if st.button("📈 Criar indicadores mensais em marts"):
            for m in models:
                meta.save_model(m["layer"], m["name"], m["sql"], m["description"], author="modelo de setor")
            run_pipeline(ingest_sources=False)
    if missing:
        with st.expander(f"Indicadores sem dados suficientes ({len(missing)})", expanded=not models):
            for x in missing:
                st.markdown(f"- {x}")
            st.caption("Se tiver estes dados com outro nome, mude o nome da coluna em «Perfil & limpeza» ou peça ao agente uma proposta. Os factos têm de estar no warehouse (página 3).")
with t3:
    st.markdown(f"Cria um projeto completo de **{s['nome']}** com dados **fictícios**: tabelas `ex_{sel}_…`, esquema com histórico, indicadores e gráficos. Não altera as suas tabelas.")
    if st.button("🎬 Carregar exemplo"):
        with st.spinner("A construir…"):
            r = industries.load_sample(sel)
        flash(f"Exemplo de {s['nome']}: {r['status']} — {r['summary']}. Veja o Dashboard e o Diagrama ERD.", "✅" if r["status"] != "falhou" else "🟠")
        st.rerun()
