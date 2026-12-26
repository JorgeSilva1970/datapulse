import pandas as pd
import streamlit as st

from core import clean, crypto, db, meta, profile
from views.common import guide, kpi, num, run_pipeline

st.title("🧹 2 · Perfil & limpeza")
guide("limpeza")
raws = db.tables("raw")["tabela"].tolist()
if not raws:
    st.info("Ainda não há dados em raw. Comece pela **Ingestão**.")
    st.stop()
pending = [t for t in raws if t not in meta.recipes()]
if len(pending) > 1:
    with st.container(border=True):
        st.markdown(f"**{len(pending)} tabelas ainda sem receita:** {', '.join(pending)}")
        st.caption("Pode aceitar a sugestão automática em todas e afinar depois, tabela a tabela. Reveja sempre as colunas com dados pessoais.")
        if st.button("✨ Aceitar sugestões em todas e executar"):
            for t in pending:
                meta.save_recipe(t, clean.suggest(db.read("raw", t)))
            run_pipeline(ingest_sources=False)
table = st.selectbox("Tabela raw", raws)
b = meta.batches(table)
stamp = str(b.iloc[0]["id"]) if not b.empty else "0"


@st.cache_data(show_spinner="A analisar os dados…", max_entries=4)
def analyse(name: str, stamp: str):
    df = db.read("raw", name)
    p = profile.profile(df)
    return df, p, profile.score(p, df)


df, prof, sc = analyse(table, stamp)
c = st.columns(5)
kpi(c[0], "Linhas", num(len(df)))
kpi(c[1], "Pontuação", f"{sc['total']:.0f}/100")
kpi(c[2], "Completude", f"{sc['completude']:.0f}%")
kpi(c[3], "Validade", f"{sc['validade']:.0f}%")
kpi(c[4], "Linhas duplicadas", num(sc["duplicadas"]))
st.write("")
st.subheader("Perfil")
st.dataframe(prof[["coluna", "tipo", "nulos_pct", "distintos", "invalidos", "atipicos", "exemplos", "avisos"]], hide_index=True, width="stretch",
             column_config={"nulos_pct": st.column_config.ProgressColumn("vazios %", min_value=0, max_value=100, format="%.1f"),
                            "avisos": st.column_config.TextColumn(width="large")})
if (prof["pessoal"] != "").any():
    st.warning("Possíveis dados pessoais: " + ", ".join(prof[prof["pessoal"] != ""]["coluna"]) +
               ". Se não precisar deles para a análise, desmarque «Manter» ou use «Pseudonimizar» (RGPD, minimização de dados).")

st.subheader("Receita")
saved = meta.recipes().get(table)
cfg = saved or clean.suggest(df, prof)
known = {x["origem"] for x in cfg["columns"]}
extra = [x for x in clean.suggest(df, prof)["columns"] if x["origem"] not in known]
if extra:
    st.info("Colunas novas na origem, acrescentadas à receita: " + ", ".join(x["origem"] for x in extra))
    cfg["columns"] += extra
st.caption("Receita guardada" if saved else "Sugestão automática — ainda não guardada")
ed = st.data_editor(
    pd.DataFrame(cfg["columns"]).reindex(columns=["origem", "manter", "destino", "tipo", "nulos", "valor", "caixa", "pseudonimizar", "decimal", "dia_primeiro"]),
    hide_index=True, width="stretch", disabled=["origem"], key=f"ed_{table}_{stamp}",
    column_config={
        "origem": "Coluna original", "manter": st.column_config.CheckboxColumn("Manter"), "destino": "Nome final",
        "tipo": st.column_config.SelectboxColumn("Tipo", options=clean.TYPES, required=True),
        "nulos": st.column_config.SelectboxColumn("Se vazio", options=clean.NULL_RULES, required=True, help="rejeitar = a linha vai para a quarentena"),
        "valor": st.column_config.TextColumn("Preencher com"), "caixa": st.column_config.SelectboxColumn("Caixa", options=clean.CASES, required=True),
        "pseudonimizar": st.column_config.CheckboxColumn("Pseudonimizar", help="Substitui por um código estável: permite cruzar tabelas sem mostrar o valor."),
        "decimal": st.column_config.SelectboxColumn("Decimal", options=["", ",", "."], help="Vazio = automático"),
        "dia_primeiro": st.column_config.CheckboxColumn("Dia primeiro", help="01/02 = 1 de fevereiro")})
finals = [str(x) for x, k in zip(ed["destino"], ed["manter"]) if k]
c = st.columns([3, 2, 2])
ded = c[0].multiselect("Chave única (elimina repetidos, fica o último)", finals, [k for k in cfg.get("dedupe") or [] if k in finals])
onerr = c[1].selectbox("Valores inválidos", ["quarentena", "nulo"], 0 if cfg.get("on_error", "quarentena") == "quarentena" else 1,
                       help="quarentena: a linha é retirada e guardada à parte. nulo: a linha fica, sem esse valor.")
lim = c[2].slider("Limite de rejeição (%)", 0, 100, int(cfg.get("max_reject_pct", 20)), help="Acima disto, a tabela não é publicada.")
cols = [{k: ("" if v is None or (not isinstance(v, bool) and pd.isna(v)) else bool(v) if k in ("manter", "pseudonimizar", "dia_primeiro") else str(v))
         for k, v in r.items()} for r in ed.to_dict("records")]
new = {"columns": cols, "dedupe": ded, "on_error": onerr, "max_reject_pct": lim}

b1, b2 = st.columns(2)
if b1.button("👁️ Simular"):
    try:
        good, bad, stt = clean.apply(df, new)
        st.success(f"{num(stt['saida'])} linhas limpas · {stt['rejeitadas']} rejeitadas · {stt['duplicadas']} duplicadas · {stt['anuladas']} valores anulados")
        st.dataframe(good.head(100), hide_index=True, width="stretch", height=260)
        if len(bad):
            st.markdown("**Rejeitadas**")
            st.dataframe(bad[["_motivo"] + [x for x in bad.columns if x != "_motivo"]].head(100), hide_index=True, width="stretch", height=200)
    except (clean.CleanError, crypto.NoSecretKey) as exc:
        st.error(str(exc))
if b2.button("💾 Guardar e executar", type="primary"):
    try:
        clean.validate(new)
        meta.save_recipe(table, new)
        run_pipeline(f"staging.{table}", ingest_sources=False)
    except clean.CleanError as exc:
        st.error(str(exc))
