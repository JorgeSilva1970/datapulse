import io
import json
from types import SimpleNamespace as NS

import pandas as pd
import pytest

from core import agent, clean, config, crypto, demo, ingest, meta, pipeline, profile, project_io, quality, sqlguard


def S(*v):
    return pd.Series(list(v), dtype=object)


# --- números e datas
def test_numeros_pt_en():
    assert profile.parse_number(S("1.234,56 €", "10,5", "(20)", "n/d")).tolist()[:3] == [1234.56, 10.5, -20]
    assert profile.parse_number(S("1,234.56", "10.5")).tolist() == [1234.56, 10.5]
    assert profile.detect_decimal(S("1.234", "2.500")) == (",", True)
    assert pd.isna(profile.parse_number(S("1.23"), ",").iloc[0])  # não transformar 1.23 em 123
    assert pd.isna(profile.parse_number(S("abc")).iloc[0])


def test_datas_mistas():
    d = profile.parse_date(S("31/12/2025", "2025-01-02", "01/02/2025", "32/01/2025", None))
    assert [str(x)[:10] for x in d[:3]] == ["2025-12-31", "2025-01-02", "2025-02-01"]
    assert d[3:].isna().all()
    assert str(profile.parse_date(S("12/31/2025", "01/02/2025"))[1])[:10] == "2025-01-02"  # formato americano


def test_identificadores_ficam_texto():
    assert profile.infer("codigo", S("00123", "00456"))["tipo"] == "texto"
    assert profile.infer("valor", S("00123", "00456"))["tipo"] == "texto"
    assert profile.infer("email", S("a@b.pt"))["pessoal"] == "email"


# --- ficheiros
def test_csv_cp1252_e_xlsx_json():
    df = ingest.parse_file("Região;Valor\nÉvora;1,5\n".encode("cp1252"), "a.csv")
    assert ingest.to_raw(df).to_dict("records") == [{"regiao": "Évora", "valor": "1,5"}]
    b = io.BytesIO()
    pd.DataFrame({"Código": ["007"], "Data": [pd.Timestamp("2025-03-01")], "N": [5]}).to_excel(b, index=False)
    assert ingest.to_raw(ingest.parse_file(b.getvalue(), "a.xlsx")).to_dict("records") == [{"codigo": "007", "data": "2025-03-01", "n": "5"}]
    gj = {"type": "FeatureCollection", "features": [{"properties": {"n": "x"}, "geometry": {"type": "Point", "coordinates": [-9, 38]}}]}
    assert ingest.parse_file(json.dumps(gj).encode(), "a.geojson").iloc[0]["latitude"] == 38
    wb = [{"page": 1}, [{"a": 1}, {"a": 2}]]
    assert len(ingest.parse_file(json.dumps(wb).encode(), "a.json")) == 2
    with pytest.raises(ingest.IngestError):
        ingest.parse_file(b"x", "a.exe")


def test_nomes_unicos():
    assert ingest.unique_names(["Preço (€)", "preco", "2024", ""]) == ["preco", "preco_2", "c_2024", "coluna"]


# --- carregamento
def test_modos_e_evolucao_do_esquema(fresh):
    db = fresh
    ingest.load("t", pd.DataFrame({"id": ["1", "2"], "v": ["a", "b"]}))
    r = ingest.load("t", pd.DataFrame({"id": ["2", "3"], "v": ["B", "c"], "novo": ["x", "y"]}), "upsert", ["id"])
    assert "novo" in r["note"]
    assert db.read("raw", "t").sort_values("id")["v"].tolist() == ["a", "B", "c"]
    ingest.load("t", pd.DataFrame({"id": ["9"]}), "append")
    assert db.count("raw", "t") == 4
    with pytest.raises(ingest.IngestError):  # origem vazia não apaga dados
        ingest.load("t", pd.DataFrame({"id": []}), "replace")
    assert db.count("raw", "t") == 4
    with pytest.raises(ValueError):
        ingest.load('t"; DROP', pd.DataFrame({"a": ["1"]}))


# --- limpeza
def test_quarentena_deduplicacao_e_limite():
    df = pd.DataFrame({"id": ["1", "1", "2", "3"], "q": ["5", "6", "xx", "7"]})
    cfg = clean.suggest(df)
    cfg["columns"][1]["tipo"], cfg["dedupe"], cfg["max_reject_pct"] = "inteiro", ["id"], 50
    good, bad, st = clean.apply(df, cfg)
    assert good["q"].tolist() == [6, 7] and len(bad) == 1 and "q: não é inteiro" in bad["_motivo"][0]
    assert st["duplicadas"] == 1
    cfg["max_reject_pct"] = 10
    with pytest.raises(clean.CleanError):
        clean.apply(df, cfg)


def test_pseudonimizacao_e_cifra(monkeypatch):
    monkeypatch.setattr(config, "APP_SECRET_KEY", "k")
    assert crypto.pseudonym("Ana ") == crypto.pseudonym("ana") != crypto.pseudonym("rui")
    assert crypto.reveal(crypto.store("postgresql://u:p@h/b")) == "postgresql://u:p@h/b"
    with pytest.raises(ValueError):
        crypto.reveal("env:ANTHROPIC_API_KEY")
    monkeypatch.setattr(config, "APP_SECRET_KEY", "")
    with pytest.raises(crypto.NoSecretKey):
        crypto.store("segredo")


# --- segurança SQL
@pytest.mark.parametrize("sql", [
    "DELETE FROM marts.x", "SELECT 1; DROP TABLE marts.x", "SELECT * FROM meta.sources", "SELECT * FROM x",
    "SELECT pg_read_file('/etc/passwd')", "SELECT * FROM read_csv('/etc/passwd')", "SELECT * FROM pg_sleep(10)",
    "WITH a AS (DELETE FROM marts.x RETURNING *) SELECT * FROM a", "SELECT * INTO marts.y FROM marts.x",
    "SELECT * FROM information_schema.tables", "SELECT * FROM '/etc/passwd'", "SELECT * FROM raw.t", "COPY marts.x TO '/tmp/a'",
    "SELECT * FROM (WITH pg_shadow AS (SELECT 1) SELECT * FROM pg_shadow) a, pg_shadow", "SELECT pg_catalog.pg_sleep(1)",
    "SELECT current_setting('x')", "SELECT getenv('ANTHROPIC_API_KEY')", "SELECT * FROM marts.x FOR UPDATE", "SELECT dblink('a','b')",
    "SELECT query_to_xml('select 1', true, true, '')"])
def test_sql_perigoso_bloqueado(sql):
    with pytest.raises(sqlguard.UnsafeSQL):
        sqlguard.check(sql)


@pytest.mark.parametrize("sql", [
    "SELECT a, sum(b) FROM marts.x GROUP BY 1", "WITH t AS (SELECT * FROM marts.x) SELECT * FROM t JOIN t AS u ON true",
    "SELECT date_trunc('month', d), row_number() OVER (ORDER BY d), to_char(d, 'YYYY') FROM marts.x",
    "SELECT a FROM marts.x UNION ALL SELECT a FROM marts.y", "SELECT count(*) FILTER (WHERE a > 1) FROM marts.x"])
def test_sql_valido(sql):
    sqlguard.check(sql)


def test_ssrf():
    for u in ("http://127.0.0.1/x", "http://169.254.169.254/latest", "file:///etc/passwd", "http://10.0.0.1"):
        with pytest.raises(ingest.IngestError):
            ingest._check_host(u)


# --- pipeline completo
def test_demo_ponta_a_ponta(fresh):
    db = fresh
    r = demo.load()
    assert r["status"] in ("sucesso", "com avisos"), r
    ids = set(db.read("staging", "demo_vendas")["n_venda"]) | set(db.read("quarantine", "demo_vendas")["n_o_venda"])
    assert len(ids) == 1500  # nenhuma venda desaparece: ou está limpa, ou em quarentena
    v = db.read("warehouse", "demo_fct_vendas")
    assert v["n_venda"].is_unique and v["valor_liquido"].notna().all()
    a, b = db.read("marts", "demo_vendas_mensais")["receita"].sum(), db.read("marts", "demo_vendas_regiao")["receita"].sum()
    assert abs(a - v["valor_liquido"].sum()) < .01 and abs(a - b) < .01
    assert db.read("marts", "demo_vendas_regiao")["latitude"].notna().all()
    assert "email" not in db.read("staging", "demo_clientes").columns


def test_falha_de_qualidade_mantem_versao_anterior(fresh):
    db = fresh
    ingest.load("t", pd.DataFrame({"id": ["1", "2"]}))
    meta.save_recipe("t", clean.suggest(db.read("raw", "t")))
    meta.save_model("warehouse", "m", "SELECT id FROM staging.t")
    meta.save_model("marts", "k", "SELECT count(*) AS n FROM warehouse.m")
    assert pipeline.run()["status"] == "sucesso"
    meta.save_test("warehouse.m", "min_linhas", "", {"min": 2})
    ingest.load("t", pd.DataFrame({"id": ["1"]}))
    r = pipeline.run()
    st = {s["node"]: s["status"] for s in r["steps"]}
    assert r["status"] == "falhou" and st["warehouse.m"] == "falhou" and st["marts.k"] == "ignorado"
    assert db.count("warehouse", "m") == 2  # produção intacta
    assert not any(t.startswith("wap__") for t in db.tables()["tabela"])


def test_ciclo_e_testes(fresh):
    ingest.load("t", pd.DataFrame({"id": ["1", "1", None], "x": ["5", "50", "7"]}))
    meta.save_recipe("t", {**clean.suggest(fresh.read("raw", "t")), "dedupe": []})
    pipeline.run()
    with fresh.tx() as c:
        def n(k, col="", **p):
            return quality.run_test(c, {"target": "staging.t", "kind": k, "column_name": col, "params": p})[0]
        assert (n("nao_nulo", "id"), n("unico", "id"), n("intervalo", "x", max=10), n("valores_aceites", "id", valores=["2"])) == (1, 1, 1, 2)
        assert n("sql", sql="SELECT * FROM {{tabela}} WHERE x > 6") == 2
        assert n("atualidade", "_loaded_at", horas=1) == 0
    meta.save_model("warehouse", "a", "SELECT * FROM warehouse.b")
    meta.save_model("warehouse", "b", "SELECT * FROM warehouse.a")
    r = pipeline.run()
    assert r["status"] == "falhou" and "circular" in r["steps"][0]["message"]


def test_exportar_importar_sem_segredos(fresh):
    meta.save_source("erp", "db", {"query": "SELECT 1"}, secret=crypto.store("postgresql://u:segredo@h/b"))
    demo.load()
    txt = project_io.export()
    assert "segredo" not in txt and "gAAAA" not in txt
    assert project_io.load(txt)["modelos"] == 5
    assert len(meta.tests()) == len(demo.TESTS)  # reimportar não duplica


def test_incremental(fresh, monkeypatch):
    seen = []

    def fake(cfg, dsn, wm=None):
        seen.append(wm)
        return pd.DataFrame({"id": [len(seen)], "alterado": [pd.Timestamp("2025-01-01") + pd.Timedelta(days=len(seen))]})
    monkeypatch.setattr(ingest, "fetch_db", fake)
    meta.save_source("erp", "db", {}, mode="upsert", keys=["id"], watermark_col="alterado", scheduled=True)
    pipeline.run()
    pipeline.run()
    assert seen == [None, "2025-01-02"] and fresh.count("raw", "erp") == 2


# --- agente (cliente simulado)
def test_agente_so_propoe(fresh, monkeypatch):
    demo.load()
    use = lambda i, n, a: NS(type="tool_use", id=str(i), name=n, input=a)
    turns = [
        NS(stop_reason="tool_use", content=[use(1, "listar_tabelas", {}), use(2, "consultar_sql", {"sql": "SELECT sum(receita) AS r FROM marts.demo_vendas_regiao"}),
                                            use(3, "consultar_sql", {"sql": "DROP TABLE marts.demo_vendas_regiao"}),
                                            use(4, "propor_modelo", {"camada": "marts", "nome": "novo", "sql": "SELECT count(*) AS n FROM warehouse.demo_fct_vendas", "descricao": "x"}),
                                            use(5, "propor_teste", {"tabela": "marts.demo_vendas_regiao", "tipo": "unico", "coluna": "regiao", "severidade": "erro", "motivo": "x"}),
                                            use(6, "propor_limpeza", {"tabela": "demo_clientes", "colunas": [{"origem": "nome", "pseudonimizar": True}], "motivo": "RGPD"}),
                                            use(7, "perfilar_tabela", {"tabela": "raw.demo_clientes"}), use(8, "ver_execucoes", {}), use(10, "analisar_esquema", {}),
                                            use(9, "criar_grafico", {"sql": "SELECT regiao, receita FROM marts.demo_vendas_regiao", "tipo": "barras", "x": "regiao", "y": "receita", "titulo": "R"})]),
        NS(stop_reason="end_turn", content=[NS(type="text", text="feito")])]
    calls = []

    def create(**k):
        calls.append(k)
        return turns[len(calls) - 1]
    monkeypatch.setattr(agent, "client", lambda: NS(messages=NS(create=create)))
    out, ses = agent.ask([], "pergunta")
    res = {r["tool_use_id"]: r for r in calls[1]["messages"][-1]["content"]}
    assert out == "feito" and [k for k, r in res.items() if r.get("is_error")] == ["3"], res
    assert "exemplo.pt" not in str(res)
    assert [p["kind"] for p in ses.proposals] == ["modelo", "teste", "limpeza"] and len(ses.charts) == 1
    assert "novo" not in [m["name"] for m in meta.models()]
    for p in ses.proposals:
        agent.apply_proposal(p)
    assert pipeline.run()["status"] != "falhou"
    assert fresh.read("staging", "demo_clientes")["nome"].str.startswith("p_").all()
    assert len(meta.agent_log()) == 9
