import streamlit as st

from core import config, db, meta, pipeline, sqlguard
from views.common import flash, guide, run_pipeline, show_flash

st.title("🧱 4 · Modelos SQL")
show_flash()
guide("modelos")
mods = meta.models()
NEW = "➕ Novo modelo"
names = [NEW] + [f"{m['layer']}.{m['name']}" for m in mods]
sel = st.selectbox("Modelo", names)
m = next((x for x in mods if f"{x['layer']}.{x['name']}" == sel), None)
left, right = st.columns([3, 1])
with right:
    st.markdown("**Tabelas disponíveis**")
    t = db.tables()
    for s in ("staging", "warehouse", "marts"):
        for n in t[t["esquema"] == s]["tabela"]:
            with st.expander(f"{s}.{n}"):
                st.caption("\n".join(f"- `{c}` {ty.lower()}" for c, ty in db.columns(s, n)))
with left:
    c = st.columns([1, 2])
    layer = c[0].selectbox("Camada", ["warehouse", "marts"], ["warehouse", "marts"].index(m["layer"]) if m else 0, disabled=bool(m), key=f"l_{sel}")
    name = c[1].text_input("Nome", m["name"] if m else "", disabled=bool(m), key=f"n_{sel}", placeholder="fct_vendas, dim_cliente, vendas_mensais…")
    desc = st.text_input("Descrição", (m["description"] or "") if m else "", key=f"d_{sel}", help="Aparece no catálogo e ajuda o agente a escolher a tabela certa.")
    sql = st.text_area("SELECT", m["sql"] if m else "", height=320, key=f"s_{sel}_{m['version'] if m else 0}", placeholder="SELECT …\nFROM staging.minha_tabela")
    act = st.checkbox("Ativo no pipeline", bool(m["active"]) if m else True, key=f"a_{sel}")
    b1, b2, b3 = st.columns(3)
    if b1.button("👁️ Pré-visualizar", disabled=not sql.strip()):
        try:
            st.dataframe(pipeline.preview_model(layer, sql), hide_index=True, width="stretch")
            st.caption("Dependências: " + (", ".join(sqlguard.dependencies(sql)) or "nenhuma"))
        except Exception as exc:  # noqa: BLE001 — erros de SQL do utilizador
            st.error(str(exc)[:600])
    if b2.button("💾 Guardar e executar", type="primary", disabled=not (sql.strip() and name)):
        try:
            sqlguard.check(sql, pipeline.model_schemas(layer))
            g = pipeline.graph()
            g[f"{layer}.{name}"] = set(sqlguard.dependencies(sql))
            for d in list(g[f"{layer}.{name}"]):
                g.setdefault(d, set())
            pipeline.order(g)  # recusa ciclos antes de gravar
            v = meta.save_model(layer, name, sql, desc, act)
            st.success(f"Versão {v} guardada.")
            if act:
                run_pipeline(f"{layer}.{name}", ingest_sources=False)
        except ValueError as exc:
            st.error(str(exc))
    if m:
        with b3.popover("🗑️ Apagar"):
            st.caption("Apaga o modelo e a tabela. As versões do SQL ficam no histórico.")
            if st.button("Confirmar"):
                meta.delete_model(m["layer"], m["name"])
                db.drop(m["layer"], m["name"])
                flash("Modelo apagado.")
                st.rerun()
        with st.expander(f"🕑 Histórico (versão atual: {m['version']})"):
            for v in meta.model_versions(m["layer"], m["name"]):
                st.markdown(f"**v{v['version']}** · {v['saved_at']:%d/%m/%Y %H:%M} · {v['author']}")
                st.code(v["sql"], language="sql")
                if v["version"] != m["version"] and st.button("Repor esta versão", key=f"v{v['version']}"):
                    meta.save_model(m["layer"], m["name"], v["sql"], m["description"] or "", bool(m["active"]), f"reposição da v{v['version']}")
                    flash("Versão reposta. Execute o pipeline para a aplicar.")
                    st.rerun()
