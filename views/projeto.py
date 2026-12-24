import streamlit as st

from core import config, db, meta, project_io
from views.common import flash, show_flash

st.title("🔐 Projeto & auditoria")
show_flash()
t1, t2, t3 = st.tabs(["Exportar / importar", "Auditoria do agente", "Configuração"])
with t1:
    st.markdown("O projeto (origens, receitas, modelos, testes e gráficos) exporta-se para um ficheiro JSON, **sem dados nem credenciais**. "
                "Guarde-o no GitHub para ter histórico e para passar de desenvolvimento para produção.")
    st.download_button("⬇️ Exportar projeto", project_io.export(), "datapulse_projeto.json", "application/json", type="primary")
    up = st.file_uploader("Importar projeto", type=["json"])
    if up is not None:
        st.warning("Objetos com o mesmo nome são substituídos. Reveja o SQL e os endereços das origens se o ficheiro não for seu.")
        if st.button("Importar"):
            try:
                n = project_io.load(up.getvalue().decode("utf-8"))
                flash("Importado: " + ", ".join(f"{v} {k}" for k, v in n.items()) + ". As credenciais têm de ser introduzidas de novo.")
                st.rerun()
            except (ValueError, KeyError, UnicodeDecodeError) as exc:
                st.error(f"Ficheiro inválido: {exc}")
with t2:
    log = meta.agent_log()
    if log.empty:
        st.info("Aqui ficam registadas as ferramentas e consultas usadas pelo agente.")
    else:
        st.dataframe(log.rename(columns={"ts": "Quando (UTC)", "question": "Pergunta", "tool": "Ferramenta", "detail": "Detalhe", "n_rows": "Linhas"}), hide_index=True, width="stretch")
with t3:
    ok = lambda b: "✅" if b else "⚠️ em falta"
    st.markdown(f"""
| Item | Estado |
|---|---|
| Base de dados | {db.kind()} |
| Palavra-passe (`APP_PASSWORD`) | {ok(config.APP_PASSWORD)} |
| Chave de cifra (`APP_SECRET_KEY`) | {ok(config.APP_SECRET_KEY)} |
| Agente IA (`ANTHROPIC_API_KEY`) | {ok(config.ai_enabled())} · {config.ANTHROPIC_MODEL} |
| Utilizador só de leitura (`DATABASE_URL_RO`) | {'✅' if config.DATABASE_URL_RO else 'opcional — não definido'} |
| Limites | {config.MAX_UPLOAD_MB} MB por ficheiro · {config.MAX_ROWS:,} linhas por carga · {config.SQL_TIMEOUT_S} s por consulta |
""")
    st.caption("Não mude APP_SECRET_KEY depois de guardar credenciais ou pseudonimizar dados: deixam de ser legíveis ou de coincidir.")
