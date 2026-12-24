import pandas as pd
import streamlit as st

from core import agent, config, db, erd, industries, meta, modeling
from views.common import guide, run_pipeline

st.title("⭐ 3 · Esquema dimensional")
guide("esquema")
tabs = db.tables("staging")["tabela"].tolist()
if not tabs:
    st.info("A análise parte das tabelas limpas. Passe primeiro por **2 · Perfil & limpeza**.")
    st.stop()
sel = st.multiselect("Tabelas a analisar", tabs, tabs, help="Inclua as que pertencem ao mesmo tema.")
if st.button("🔎 Analisar", type="primary", disabled=not sel):
    with st.spinner("À procura de chaves, relações e hierarquias…"):
        st.session_state["dim"] = {"sel": sel, "a": modeling.analyse(sel), "n": st.session_state.get("dim", {}).get("n", 0) + 1}
state = st.session_state.get("dim")
if not state or state["sel"] != sel:
    st.stop()
a, n = state["a"], state["n"]

st.subheader("Papéis")
code, _ = industries.current()
ed = st.data_editor(pd.DataFrame([{"tabela": t, "papel": i["papel"], "histórico": i["papel"] == "dimensão" and bool(i["chave"]) and (i["historico"] or industries.suggests_history(code, t)), "linhas": i["linhas"], "chave": i["chave"] or "—", "medidas": ", ".join(i["medidas"]),
                                   "notas": "; ".join(i["notas"])} for t, i in a["tabelas"].items()]),
                    hide_index=True, width="stretch", disabled=["tabela", "linhas", "chave", "medidas", "notas"], key=f"p{n}",
                    column_config={"histórico": st.column_config.CheckboxColumn("histórico ✏️", help="Guarda uma versão por cada alteração (SCD tipo 2). Só para dimensões. Cada facto fica ligado à versão válida na sua data."),
                                   "papel": st.column_config.SelectboxColumn("papel ✏️", options=modeling.ROLES, required=True), "notas": st.column_config.TextColumn(width="large")})
for r in ed.itertuples():
    a["tabelas"][r.tabela]["papel"] = r.papel
    a["tabelas"][r.tabela]["historico"] = bool(r.histórico) and r.papel == "dimensão" and bool(a["tabelas"][r.tabela]["chave"])
if a["relacoes"]:
    st.subheader("Relações encontradas")
    er = st.data_editor(pd.DataFrame(a["relacoes"])[["usar", "filho", "coluna", "pai", "coluna_pai", "cobertura", "orfas", "confianca"]], hide_index=True, width="stretch", key=f"r{n}",
                        disabled=["filho", "coluna", "pai", "coluna_pai", "cobertura", "orfas", "confianca"],
                        column_config={"usar": st.column_config.CheckboxColumn("usar ✏️"), "filho": "de", "pai": "para", "coluna_pai": "chave",
                                       "cobertura": st.column_config.NumberColumn("cobertura %", help="Percentagem de valores distintos que existem na tabela de destino."),
                                       "orfas": st.column_config.NumberColumn("linhas sem par"), "confianca": "confiança"})
    for r, u in zip(a["relacoes"], er["usar"]):
        r["usar"] = bool(u)
else:
    st.warning("Não encontrei relações. Confirme se as colunas que ligam as tabelas têm o mesmo tipo e os mesmos valores.")
hs = [(t, h) for t, i in a["tabelas"].items() for h in i["hierarquias"]]
if hs:
    st.markdown("**Hierarquias dentro das tabelas:** " + " · ".join(f"{t}: {h['chave']} → {', '.join(h['atributos'])}" for t, h in hs))

rec = modeling.recommend(a)
st.subheader("Recomendação")
if not rec["factos"]:
    st.warning(rec["motivos"][0])
    st.stop()
st.success(f"**{modeling.label(rec['estilo'], rec['topologia']).capitalize()}** — " + " ".join(rec["motivos"]))
if config.ai_enabled() and st.button("🤖 Pedir parecer ao agente", help="Envia só nomes de tabelas e colunas, tipos e contagens. Não envia linhas de dados."):
    with st.spinner("A analisar o desenho…"):
        try:
            state["parecer"] = agent.review_schema(a, rec)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Erro na API: {str(exc)[:300]}")
if state.get("parecer"):
    with st.container(border=True):
        st.markdown(state["parecer"])
        st.caption("Gerado por IA. Confirme com quem conhece o negócio.")
c = st.columns([3, 2, 2])
style = c[0].radio("Estilo", list(modeling.STYLES), index=list(modeling.STYLES).index(rec["estilo"]), format_func=modeling.STYLES.get, key=f"s{n}")
cal = c[1].checkbox("Criar dimensão data (calendário)", True, help="Permite analisar por ano, trimestre, mês e dia da semana, e cruzar factos no tempo.")
wide = c[2].checkbox("Criar tabela larga em marts", True, help="Junta cada facto às suas dimensões, pronta para o dashboard e para o agente.")
try:
    plan = modeling.generate(a, style, cal, wide)
    with st.expander("Comparar estrela e floco de neve com estes dados"):
        st.dataframe(modeling.compare(a), hide_index=True, width="stretch")
        st.caption("Sem contar com o calendário. Mais junções = consultas mais longas; mais colunas em dimensões = mais repetição.")
    st.graphviz_chart(erd.dot(erd.proposed(plan, a)), width="stretch")
    with st.expander("Ver o SQL que vai ser gerado"):
        for m in plan["modelos"]:
            st.markdown(f"**{m['layer']}.{m['name']}** · {m['papel']}")
            st.code(m["sql"], language="sql")
    over = modeling.conflicts(plan)
    ok = True
    if over:
        st.warning("Já existem modelos escritos por si com estes nomes: " + ", ".join(over) + ". Serão substituídos; a versão atual fica no histórico.")
        ok = st.checkbox("Substituir")
    off = [t for t in db.tables("history")["tabela"] if t in sel and t in meta.histories() and t not in plan["historicos"]]
    if off:
        st.warning(f"Vai desligar o histórico de {', '.join(off)}. As versões guardadas mantêm-se, mas deixam de ser atualizadas.")
    if plan["historicos"]:
        st.info("Com histórico: " + ", ".join(plan["historicos"]) + ". Conta a partir de hoje: as alterações anteriores à primeira carga não são recuperáveis.")
    lost = [t for t, i in a["tabelas"].items() if i["historico"] and t not in plan["historicos"]]
    if lost:
        st.warning(f"Em estrela, {', '.join(lost)} fica dentro de outra dimensão e não guarda histórico próprio. Use floco de neve se precisar dele.")
    st.caption("Ao gerar, os modelos que este assistente criou antes para as mesmas tabelas e que já não façam parte do desenho são retirados.")
    if st.button("🏗️ Gerar modelos, testes e chaves", type="primary", disabled=not ok):
        r = modeling.apply(plan, sel)
        st.info(f"{r['gravados']} modelos gravados, {r['testes']} testes." + (f" Retirados: {', '.join(r['retirados'])}." if r["retirados"] else ""))
        run_pipeline(ingest_sources=False)
        st.markdown("Veja o resultado em **Diagrama ERD**.")
except ValueError as exc:
    st.error(str(exc))
