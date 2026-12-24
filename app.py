"""DataPulse — da origem ao insight.   Executar:  streamlit run app.py"""
import streamlit as st

from core import config, db

st.set_page_config(page_title=f"{config.APP_NAME} · Pipeline de dados", page_icon="🔄", layout="wide",
                   initial_sidebar_state="expanded")

from views.common import check_password, setup  # noqa: E402

setup()
if not check_password():
    st.stop()
db.init()

pages = {
    "Visão geral": [st.Page("views/inicio.py", title="Painel do pipeline", icon="🏠", default=True)],
    "Construir": [
        st.Page("views/setor.py", title="0 · Setor e indicadores", icon="🏭"),
        st.Page("views/ingestao.py", title="1 · Ingestão", icon="📥"),
        st.Page("views/limpeza.py", title="2 · Perfil & limpeza", icon="🧹"),
        st.Page("views/esquema.py", title="3 · Esquema dimensional", icon="⭐"),
        st.Page("views/modelos.py", title="4 · Modelos SQL", icon="🧱"),
        st.Page("views/qualidade.py", title="5 · Qualidade", icon="✅"),
        st.Page("views/execucao.py", title="6 · Execução", icon="⚙️"),
    ],
    "Analisar": [
        st.Page("views/dashboard.py", title="Dashboard", icon="📊"),
        st.Page("views/agente.py", title="Agente IA", icon="🤖"),
        st.Page("views/laboratorio.py", title="Laboratório SQL", icon="🧪"),
    ],
    "Governar": [
        st.Page("views/diagrama.py", title="Diagrama ERD", icon="🕸️"),
        st.Page("views/catalogo.py", title="Catálogo & linhagem", icon="🗂️"),
        st.Page("views/projeto.py", title="Projeto & auditoria", icon="🔐"),
        st.Page("views/metodologia.py", title="Metodologia", icon="📚"),
    ],
}
with st.sidebar:
    st.markdown(f"## 🔄 {config.APP_NAME}")
    st.caption(config.APP_TAGLINE)
    st.caption(f"BD: {db.kind()} · IA: {'✅ Claude' if config.ai_enabled() else '⚠️ sem chave'}")
st.navigation(pages, expanded=True).run()
