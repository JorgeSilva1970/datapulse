"""Componentes partilhados da interface."""
from __future__ import annotations

import hmac
import time

import pandas as pd
import streamlit as st

from core import config, db, pipeline
from core.help_texts import GUIDES

CSS = """<style>.block-container{padding-top:2.2rem}
.dp-kpi{background:linear-gradient(135deg,#0f2a44,#1d6fa5);color:#fff;border-radius:14px;padding:14px 18px}
.dp-kpi h3{margin:0;padding:0;font-size:.82rem;font-weight:500;color:#fff}.dp-kpi p{margin:2px 0 0;font-size:1.6rem;font-weight:700}</style>"""
ICON = {"ok": "✅", "sucesso": "✅", "aviso": "🟠", "com avisos": "🟠", "falhou": "🔴", "ignorado": "⚪",
        "interrompida": "⚫", "a correr": "🔵"}
COLORS = ["#1d6fa5", "#e4572e", "#2a9d8f", "#e9a13b", "#7b5ea7", "#5c6b7a", "#c1558b", "#8a9a2b"]


def setup():
    st.markdown(CSS, unsafe_allow_html=True)


def check_password() -> bool:
    if not config.APP_PASSWORD:
        if config.ON_RENDER:  # em produção a app nunca abre sem palavra-passe
            st.error("🔒 Defina APP_PASSWORD no Render (Environment) para abrir a aplicação.")
            return False
        return True
    if st.session_state.get("auth_ok"):
        return True
    st.title(f"🔒 {config.APP_NAME}")
    with st.form("login"):
        pwd = st.text_input("Palavra-passe", type="password")
        go = st.form_submit_button("Entrar", type="primary")
    if go:
        if hmac.compare_digest(pwd.encode(), config.APP_PASSWORD.encode()):
            st.session_state["auth_ok"] = True
            st.rerun()
        time.sleep(1.5)  # trava tentativas em série
        st.error("Palavra-passe incorreta.")
    return False


def kpi(col, label: str, value):
    col.markdown(f"<div class='dp-kpi'><h3>{label}</h3><p>{value}</p></div>", unsafe_allow_html=True)


def num(n) -> str:
    return f"{int(n):,}".replace(",", " ")


def guide(page: str):
    with st.expander("ℹ️ Como usar esta página"):
        st.markdown(GUIDES[page])


def flash(msg: str, icon: str = "✅"):
    """Mensagem que sobrevive ao st.rerun()."""
    st.session_state.setdefault("_flash", []).append((msg, icon))


def show_flash():
    for msg, icon in st.session_state.pop("_flash", []):
        (st.success if icon == "✅" else st.warning)(msg, icon=icon)


def run_pipeline(start: str | None = None, ingest_sources: bool = True):
    bar = st.progress(0.0, "A iniciar…")
    try:
        r = pipeline.run("manual", ingest_sources, start, lambda p, m: bar.progress(min(p, 1.0), m))
    except pipeline.Busy as exc:
        bar.empty()
        st.warning(str(exc))
        return None
    bar.empty()
    show_result(r)
    return r


def show_result(r: dict):
    txt = f"Pipeline: {r['status']} — {r['summary']}"
    {"sucesso": st.success, "com avisos": st.warning}.get(r["status"], st.error)(txt)
    if r["steps"]:
        steps_table(pd.DataFrame(r["steps"]).rename(columns={"rows": "n_rows"}))


def steps_table(df: pd.DataFrame):
    st.dataframe(pd.DataFrame({"": df["status"].map(ICON), "Passo": df["node"], "Linhas": df["n_rows"], "Segundos": df["seconds"],
                               "Detalhe": df["message"]}), hide_index=True, width="stretch",
                 column_config={"": st.column_config.TextColumn(width=40), "Detalhe": st.column_config.TextColumn(width="large")})


def pick_table(label: str, schemas=config.LAYERS, key: str | None = None, help: str | None = None) -> str | None:
    t = db.tables()
    opts = [f"{r.esquema}.{r.tabela}" for s in schemas for r in t[t["esquema"] == s].itertuples()]
    if not opts:
        return None
    return st.selectbox(label, opts, key=key, help=help)
