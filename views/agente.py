import plotly.express as px
import streamlit as st

from core import agent, config, erd
from core.charting import PALETTE
from views.common import guide

st.title("🤖 Agente IA")
guide("agente")
if not config.ai_enabled():
    st.warning("Defina a variável ANTHROPIC_API_KEY para ativar o agente. O resto da aplicação, incluindo as sugestões de limpeza, funciona sem IA.")
    st.stop()
c = st.columns([3, 1])
extra = c[0].multiselect("Camadas que o agente pode consultar", ["marts", "warehouse", "staging"], ["marts"],
                         help="Os resultados das consultas são enviados à API da Anthropic. Emails, telefones, NIF e IBAN reconhecidos são ocultados.")
if c[1].button("🧽 Limpar conversa"):
    st.session_state.pop("chat", None)
    st.rerun()
chat = st.session_state.setdefault("chat", [])


def show(m: dict, i: int):
    st.markdown(m["content"])
    for j, g in enumerate(m.get("charts", [])):
        fn = {"linha": px.line, "barras": px.bar, "dispersao": px.scatter}[g["tipo"]]
        st.plotly_chart(fn(g["data"], x=g["x"], y=g["y"], color=g.get("cor") or None, title=g["titulo"], color_discrete_sequence=PALETTE), width="stretch", key=f"g{i}_{j}")
    if m.get("queries"):
        with st.expander(f"🔍 Consultas executadas ({len(m['queries'])})"):
            for q in m["queries"]:
                st.code(q, language="sql")
    for j, p in enumerate(m.get("proposals", [])):
        with st.container(border=True):
            st.markdown({"modelo": f"**Proposta de modelo:** {p.get('camada')}.{p.get('nome')} — {p.get('descricao', '')}",
                         "teste": f"**Proposta de teste ({p.get('severidade')}):** {p.get('tabela')} · {p.get('tipo')} [{p.get('coluna')}] — {p.get('motivo', '')} Falhas atuais: {p.get('falhas')}.",
                         "esquema": f"**Proposta de esquema ({p.get('estilo')}):** {p.get('motivo', '')}",
                         "limpeza": f"**Proposta de limpeza:** {p.get('tabela')} — {p.get('motivo', '')}"}[p["kind"]])
            if p["kind"] == "modelo":
                st.code(p["sql"], language="sql")
                st.dataframe(p["amostra"], hide_index=True)
            elif p["kind"] == "limpeza":
                st.json({"alterações": p["alteracoes"], "chave única": p["receita"]["dedupe"], "efeito simulado": p["efeito"]})
            elif p["kind"] == "esquema":
                st.graphviz_chart(erd.dot(erd.proposed(p["plano"], p["analise"])), width="stretch")
                st.caption("Histórico: " + (", ".join(p["plano"]["historicos"]) or "nenhum"))
                if p["substitui"]:
                    st.warning("Substitui modelos existentes: " + ", ".join(p["substitui"]))
            elif p["parametros"]:
                st.json(p["parametros"])
            if p.get("state"):
                st.caption(p["state"])
            else:
                a, b = st.columns(2)
                if a.button("✅ Aprovar", key=f"ok{i}_{j}", type="primary"):
                    try:
                        p["state"] = "✅ " + agent.apply_proposal(p)
                    except Exception as exc:  # noqa: BLE001
                        p["state"] = f"🔴 {str(exc)[:300]}"
                    st.rerun()
                if b.button("❌ Rejeitar", key=f"no{i}_{j}"):
                    p["state"] = "❌ Rejeitada"
                    st.rerun()


for i, m in enumerate(chat):
    with st.chat_message(m["role"]):
        show(m, i)
q = None
if not chat:
    st.caption("Exemplos:")
    ex = ["Que dados tenho e o que se pode concluir deles?", "Propõe o esquema do data warehouse para o meu setor, com histórico onde fizer sentido.", "Porque houve avisos na última execução?"]
    for col, e in zip(st.columns(3), ex):
        if col.button(e, width="stretch"):
            q = e
q = st.chat_input("Pergunte algo sobre os seus dados…") or q
if q:
    if not extra:
        st.error("Escolha pelo menos uma camada.")
        st.stop()
    with st.chat_message("user"):
        st.markdown(q)
    with st.chat_message("assistant"), st.status("A trabalhar…") as stt:
        try:
            out, ses = agent.ask([{"role": m["role"], "content": m["content"]} for m in chat], q, tuple(extra), lambda s: stt.write(s))
            chat += [{"role": "user", "content": q}, {"role": "assistant", "content": out, "charts": ses.charts, "queries": ses.queries, "proposals": ses.proposals}]
        except Exception as exc:  # noqa: BLE001
            stt.update(label="Falhou", state="error")
            st.error(f"Erro na API: {str(exc)[:400]}")
            st.stop()
    st.rerun()
