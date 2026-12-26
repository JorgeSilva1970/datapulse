import streamlit as st

from core import config, crypto, db, ingest, meta
from views.common import flash, guide, num, show_flash

st.title("📥 1 · Ingestão")
show_flash()
guide("ingestao")
SECRET_HELP = "Fica cifrada na base de dados. Em alternativa, escreva env:SRC_NOME para ler uma variável de ambiente do servidor."


def options(prefix: str, cols: list[str], default_name: str, incremental: bool = False):
    """Nome, modo e chaves comuns às três origens."""
    c = st.columns([2, 2, 3])
    name = c[0].text_input("Nome da tabela", ingest.snake(default_name), key=f"{prefix}_n_{default_name}", help="Minúsculas, algarismos e _. Fica em raw.<nome>.")
    mode = c[1].selectbox("Modo de carga", list(ingest.MODES), format_func=ingest.MODES.get, key=f"{prefix}_m",
                          help="Substituir tudo: lista completa. Acrescentar: só registos novos. Upsert: novos e alterados, pela chave.")
    keys = c[2].multiselect("Colunas-chave", ingest.unique_names(cols), key=f"{prefix}_k", disabled=mode != "upsert",
                            help="Identificam cada registo de forma única.")
    wm = ""
    if incremental:
        wm = st.selectbox("Carga incremental: coluna que marca o progresso (opcional)", [""] + list(cols), key=f"{prefix}_w",
                          help="Ex.: data de alteração ou id crescente. Use :watermark na consulta, p. ex. WHERE alterado_em > :watermark.")
    return name, mode, keys, wm


def commit(name, kind, cfg, df, mode, keys, secret=None, wm="", scheduled=False, h=""):
    db.ident(name)
    r = ingest.load(name, df, mode, keys, h)
    top = None
    if wm and len(df):
        top = ingest._to_text(df[wm].dropna().max())
    meta.save_source(name, kind, cfg, secret=secret, mode=mode, keys=keys, watermark_col=wm, watermark_val=top, scheduled=scheduled)
    flash(f"raw.{name}: {num(r['rows'])} linhas carregadas." + (f" Atenção: {r['note']}." if r["note"] else "") + " Siga para **2 · Perfil & limpeza**.")


tf, tb, ta, ts = st.tabs(["📄 Ficheiro", "🗄️ Base de dados", "🌐 API", "📋 Origens guardadas"])

with tf:
    up = st.file_uploader(f"Ficheiro (até {config.MAX_UPLOAD_MB} MB)", type=ingest.FILE_TYPES)
    if up is not None:
        data = up.getvalue()
        ext = up.name.rsplit(".", 1)[-1].lower()
        o = {}
        with st.expander("Opções de leitura"):
            if ext in ("csv", "txt"):
                s = st.selectbox("Separador", ["automático", ";", ",", "tab", "|"])
                o["sep"] = None if s == "automático" else "\t" if s == "tab" else s
            names = ingest.sheets(data) if ext in ("xlsx", "xlsm") else []
            if names:
                o["sheet"] = st.selectbox("Folha", names)
            if ext == "json":
                o["json_path"] = st.text_input("Caminho até à lista de registos", help="Ex.: data.items. Vazio = automático.")
            if ext in ("csv", "tsv", "txt", "xlsx", "xlsm"):
                o["skip_rows"] = int(st.number_input("Linhas a ignorar no início", 0, 100, 0, help="Útil quando há títulos acima do cabeçalho."))
        if len(names) > 1:
            with st.container(border=True):
                st.markdown(f"**Este ficheiro tem {len(names)} folhas.** Pode carregá-las todas: cada folha fica numa tabela com o nome da folha.")
                targets = ingest.unique_names(names)
                st.caption(" · ".join(f"raw.{t}" for t in targets))
                old = [t for t in targets if db.table_exists("raw", t)]
                if old:
                    st.warning("Já existem e serão substituídas: " + ", ".join(old))
                if st.button(f"📚 Carregar as {len(names)} folhas", type="primary"):
                    bad = []
                    bar = st.progress(0.0)
                    for i, (sh, t) in enumerate(zip(names, targets)):
                        bar.progress(i / len(names), sh)
                        try:
                            one = {**o, "sheet": sh}
                            commit(t, "file", {"ficheiro": up.name, **one}, ingest.parse_file(data, up.name, **one), "replace", [], h=ingest.file_hash(data))
                        except ValueError as exc:
                            bad.append(f"{sh}: {exc}")
                    if bad:
                        flash("Folhas não carregadas — " + " | ".join(bad), "🟠")
                    st.rerun()
            st.caption("Ou carregue só a folha escolhida nas opções de leitura:")
        try:
            df = ingest.parse_file(data, up.name, **o)
            st.caption(f"{num(len(df))} linhas · {df.shape[1]} colunas")
            st.dataframe(ingest.to_raw(df.head(50)), hide_index=True, width="stretch", height=260)
            name, mode, keys, _ = options("f", list(df.columns), up.name.rsplit(".", 1)[0])
            h = ingest.file_hash(data)
            dup = mode == "append" and ingest.already_loaded(name, h)
            go = True
            if dup:
                st.warning("Este ficheiro já foi carregado nesta tabela. Acrescentá-lo outra vez duplica os registos.")
                go = st.checkbox("Carregar mesmo assim")
            if st.button("Carregar para raw", type="primary", disabled=not go):
                with st.spinner("A carregar…"):
                    commit(name, "file", {"ficheiro": up.name, **o}, df, mode, keys, h=h)
                st.rerun()
        except ValueError as exc:
            st.error(str(exc))

with tb:
    dsn = st.text_input("Connection string", type="password", key="db_dsn", help=SECRET_HELP,
                        placeholder="postgresql://utilizador:senha@servidor:5432/base")
    st.caption("PostgreSQL, MySQL/MariaDB (`mysql://…`) ou SQL Server (`mssql://…`). Use um utilizador **só de leitura**. "
               "Dica: para analisar os dados do GeoPulse, use a ligação da base `geopulse-db`.")
    if dsn:
        real = ""
        try:
            real = crypto.reveal(dsn) if dsn.startswith("env:") else dsn
            if st.button("Testar ligação e listar tabelas"):
                st.session_state["ext_tables"] = ingest.list_external_tables(real)
        except ValueError as exc:
            st.error(str(exc))
        ext_tables = st.session_state.get("ext_tables", [])
        pick = st.selectbox("Tabela", [""] + ext_tables) if ext_tables else ""
        sql = st.text_area("Consulta (SELECT)", f"SELECT * FROM {pick}" if pick else "", key=f"db_sql_{pick}", height=110,
                           help="Para cargas incrementais: … WHERE alterado_em > :watermark")
        start = st.text_input("Valor inicial de :watermark", "1900-01-01") if ":watermark" in sql else ""
        cfg = {"query": sql, "watermark_start": start}
        if st.button("Extrair amostra", disabled=not (sql.strip() and real)):
            try:
                with st.spinner("A consultar a origem…"):
                    st.session_state["db_df"] = (sql, ingest.fetch_db(cfg, real))
            except ValueError as exc:
                st.error(str(exc))
        got = st.session_state.get("db_df")
        if got and got[0] == sql:
            df = got[1]
            st.caption(f"{num(len(df))} linhas")
            st.dataframe(ingest.to_raw(df.head(50)), hide_index=True, width="stretch", height=240)
            name, mode, keys, wm = options("d", list(df.columns), pick.split(".")[-1] or "origem_bd", True)
            sch = st.checkbox("Atualizar automaticamente em cada execução", True, key="d_s")
            if st.button("Carregar e guardar origem", type="primary"):
                try:
                    commit(name, "db", cfg, df, mode, keys, crypto.store(dsn), wm, sch)
                    st.session_state.pop("db_df")
                    st.rerun()
                except (ValueError, crypto.NoSecretKey) as exc:
                    st.error(str(exc))

with ta:
    url = st.text_input("Endereço", placeholder="https://api.worldbank.org/v2/country/PRT/indicator/NY.GDP.MKTP.CD?format=json&per_page=100")
    c = st.columns(3)
    fmt = c[0].selectbox("Formato", ["auto", "json", "csv", "xlsx", "geojson"])
    jp = c[1].text_input("Caminho JSON", help="Ex.: data.items. Vazio = automático.")
    pp = c[2].text_input("Parâmetro de página", help="Ex.: page. Vazio = sem paginação.")
    c = st.columns(3)
    mp = c[0].number_input("Máximo de páginas", 1, 500, 10, disabled=not pp)
    hd = c[1].text_input("Cabeçalho de autenticação", "Authorization")
    sec = c[2].text_input("Valor do cabeçalho", type="password", help=SECRET_HELP + " Ex.: Bearer abc123")
    cfg = {"url": url, "format": fmt, "json_path": jp, "page_param": pp, "max_pages": int(mp), "auth_header": hd}
    st.caption("Não coloque chaves no endereço: ficaria visível no projeto exportado. Use o campo de autenticação.")
    if st.button("Obter amostra", disabled=not url):
        try:
            with st.spinner("A contactar a API…"):
                st.session_state["api_df"] = (cfg, ingest.fetch_api(cfg, crypto.reveal(sec) if sec.startswith("env:") else sec))
        except (ValueError, OSError) as exc:
            st.error(f"Falhou: {str(exc)[:300]}")
    got = st.session_state.get("api_df")
    if got and got[0] == cfg:
        df = got[1]
        st.caption(f"{num(len(df))} linhas")
        st.dataframe(ingest.to_raw(df.head(50)), hide_index=True, width="stretch", height=240)
        name, mode, keys, _ = options("a", list(df.columns), "origem_api")
        sch = st.checkbox("Atualizar automaticamente em cada execução", True, key="a_s")
        if st.button("Carregar e guardar origem", type="primary", key="a_go"):
            try:
                commit(name, "api", cfg, df, mode, keys, crypto.store(sec), "", sch)
                st.session_state.pop("api_df")
                st.rerun()
            except (ValueError, crypto.NoSecretKey) as exc:
                st.error(str(exc))

with ts:
    srcs = meta.sources()
    if not srcs:
        st.info("Ainda não há origens.")
    for s in srcs:
        kind = {"file": "📄 ficheiro", "db": "🗄️ base de dados", "api": "🌐 API"}[s["kind"]]
        with st.expander(f"**{s['name']}** · {kind} · {ingest.MODES[s['mode']]}" + (" · 🕑 agendada" if s["scheduled"] else "")):
            st.json(s["config"], expanded=False)
            if s["watermark_col"]:
                st.caption(f"Marca incremental: {s['watermark_col']} = {s['watermark_val']}")
            b = meta.batches(s["name"])
            if not b.empty:
                st.dataframe(b[["ts", "n_rows", "note"]].rename(columns={"ts": "Quando (UTC)", "n_rows": "Linhas", "note": "Notas"}), hide_index=True, width="stretch")
            c1, c2, c3 = st.columns(3)
            if s["kind"] != "file":
                if c1.button("🔄 Atualizar agora", key=f"r_{s['name']}"):
                    try:
                        with st.spinner("A extrair…"):
                            r = ingest.refresh(s)
                        flash(f"{s['name']}: {num(r['rows'])} linhas. {r['note']}")
                        st.rerun()
                    except (ValueError, OSError) as exc:
                        st.error(str(exc)[:400])
                on = c2.toggle("Agendada", bool(s["scheduled"]), key=f"s_{s['name']}")
                if on != bool(s["scheduled"]):
                    meta.save_source(s["name"], s["kind"], s["config"], secret=s["secret"], mode=s["mode"], keys=s["keys"], watermark_col=s["watermark_col"],
                                     watermark_val=s["watermark_val"], scheduled=on, description=s["description"] or "")
                    st.rerun()
            with c3.popover("🗑️ Remover"):
                st.caption("Remove a origem. Os dados em raw só são apagados se assinalar a opção.")
                also = st.checkbox("Apagar também raw." + s["name"], key=f"dx_{s['name']}")
                if st.button("Confirmar", key=f"d_{s['name']}"):
                    meta.delete_source(s["name"])
                    if also:
                        db.drop("raw", s["name"])
                    st.rerun()
