import pandas as pd
import plotly.express as px
import streamlit as st

from core import config, db, meta, quality
from views.common import guide, pick_table

st.title("✅ 5 · Qualidade")
guide("qualidade")
t1, t2, t3 = st.tabs(["Testes", "Resultados", "Quarentena"])
with t1:
    target = pick_table("Tabela", ("staging", "warehouse", "marts"))
    if not target:
        st.info("Ainda não há tabelas para testar.")
    else:
        schema, table = target.split(".")
        cols = [c for c, _ in db.columns(schema, table)]
        c = st.columns([2, 2, 1])
        kind = c[0].selectbox("Regra", list(quality.KINDS), format_func=quality.KINDS.get)
        col = ""
        if kind in ("nao_nulo", "unico"):
            col = ", ".join(c[1].multiselect("Coluna(s)", cols, help="Várias colunas em «únicos» = combinação única."))
        elif kind in quality.NEEDS_COL:
            col = c[1].selectbox("Coluna", cols)
        sev = c[2].selectbox("Severidade", ["erro", "aviso"], help="erro bloqueia a publicação; aviso só assinala.")
        p = {}
        if kind == "valores_aceites":
            p["valores"] = [x.strip() for x in st.text_input("Valores aceites, separados por ;").split(";") if x.strip()]
        elif kind == "intervalo":
            a, b = st.columns(2)
            mn, mx = a.number_input("Mínimo", value=None), b.number_input("Máximo", value=None)
            p = {k: v for k, v in (("min", mn), ("max", mx)) if v is not None}
        elif kind == "min_linhas":
            p["min"] = int(st.number_input("Mínimo de linhas", 1, value=1))
        elif kind == "atualidade":
            p["horas"] = int(st.number_input("Idade máxima (horas)", 1, value=48))
        elif kind == "relacao":
            a, b = st.columns(2)
            with a:
                p["tabela"] = pick_table("Tabela de referência", ("staging", "warehouse", "marts"), key="rel")
            p["coluna"] = b.selectbox("Coluna de referência", [x for x, _ in db.columns(*p["tabela"].split("."))])
        elif kind == "sql":
            p["sql"] = st.text_area("SELECT que devolve as linhas erradas", "SELECT * FROM {{tabela}} WHERE ")
        b1, b2 = st.columns(2)
        try:
            if b1.button("▶️ Experimentar"):
                quality.validate(target, kind, col, p, sev)
                with db.tx() as con:
                    n, d = quality.run_test(con, {"target": target, "kind": kind, "column_name": col, "params": p})
                (st.success if n == 0 else st.warning)(f"{n} falhas nos dados atuais. {d}")
            if b2.button("➕ Guardar teste", type="primary"):
                meta.save_test(target, kind, col, p, sev)
                st.success("Teste guardado. Corre em todas as execuções.")
        except Exception as exc:  # noqa: BLE001
            st.error(str(exc)[:400])
    st.subheader("Testes guardados")
    tests = meta.tests()
    if not tests:
        st.caption("Nenhum.")
    for x in tests:
        a, b = st.columns([9, 1])
        extra = "" if not x["params"] else f" · `{x['params']}`"
        a.markdown(f"{'🔴' if x['severity'] == 'erro' else '🟠'} **{x['target']}** · {quality.KINDS[x['kind']]}" + (f" [{x['column_name']}]" if x["column_name"] else "") + extra)
        if b.button("🗑️", key=x["id"], help="Apagar teste"):
            meta.delete_test(x["id"])
            st.rerun()
with t2:
    r = meta.test_results()
    if r.empty:
        st.info("Os resultados aparecem depois da primeira execução com testes.")
    else:
        d = r.assign(dia=pd.to_datetime(r["ts"]).dt.date).groupby(["dia", "status"]).size().reset_index(name="testes")
        st.plotly_chart(px.bar(d, x="dia", y="testes", color="status", color_discrete_map={"ok": "#2a9d8f", "falhou": "#c1121f"}, title="Testes por dia"), width="stretch")
        st.dataframe(r.drop(columns=["run_id"]), hide_index=True, width="stretch")
with t3:
    qs = db.tables("quarantine")["tabela"].tolist()
    if not qs:
        st.success("A quarentena está vazia.")
    else:
        q = st.selectbox("Tabela", qs)
        d = db.read("quarantine", q)
        st.dataframe(d["_motivo"].value_counts().rename_axis("Motivo").reset_index(name="Linhas"), hide_index=True, width="stretch")
        st.dataframe(d[["_motivo"] + [c for c in d.columns if not c.startswith("_")]], hide_index=True, width="stretch")
        st.download_button("⬇️ Descarregar para corrigir na origem", d.to_csv(index=False, sep=";").encode("utf-8-sig"), f"quarentena_{q}.csv")
        st.caption("Corrija na origem e volte a carregar, ou ajuste a receita em «Perfil & limpeza».")
