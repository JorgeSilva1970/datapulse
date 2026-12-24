from datetime import date

import pandas as pd
import pytest

from core import agent, clean, erd, history, industries, ingest, meta, modeling, pipeline, project_io


def put(db, name, rows):
    ingest.load(name, pd.DataFrame(rows).astype(str))
    if name not in meta.recipes():
        meta.save_recipe(name, clean.suggest(db.read("raw", name)))


C1 = [{"id_cliente": "C1", "nome": "Ana Lda", "regiao": "Norte"}, {"id_cliente": "C2", "nome": "Rui SA", "regiao": "Sul"}, {"id_cliente": "C3", "nome": "Eva SA", "regiao": "Sul"}]


@pytest.fixture()
def scd(fresh, monkeypatch):
    day = {"d": date(2025, 3, 1)}
    monkeypatch.setattr(history, "today", lambda: day["d"])
    put(fresh, "clientes", C1)
    put(fresh, "vendas", [{"n_venda": f"V{i}", "data": d, "id_cliente": c, "valor": v} for i, (d, c, v) in enumerate(
        [("2025-01-10", "C1", "100"), ("2025-06-01", "C1", "50"), ("2025-05-31", "C1", "7"), ("2025-02-01", "C2", "30"), ("2025-07-01", "C3", "9")])])
    pipeline.run()
    a = modeling.analyse(["clientes", "vendas"])
    a["tabelas"]["clientes"]["historico"] = True
    modeling.apply(modeling.generate(a, wide=True), ["clientes", "vendas"])
    assert pipeline.run()["status"] == "sucesso"
    return fresh, day


def test_factos_ligados_a_versao_da_epoca(scd):
    db, day = scd
    day["d"] = date(2025, 6, 1)
    put(db, "clientes", [{**C1[0], "regiao": "Centro"}, C1[1], C1[2], {"id_cliente": "C4", "nome": "Novo", "regiao": "Sul"}])
    for _ in range(2):  # repetir não cria versões
        r = pipeline.run()
        assert r["status"] == "sucesso", r["steps"]
    h = db.read("history", "clientes")
    assert len(h) == 5 and h["sk"].is_unique and h["atual"].sum() == 4
    o = db.read("marts", "obt_vendas").set_index("n_venda")
    assert len(o) == 5
    assert o.loc[["V0", "V1", "V2"], "regiao"].tolist() == ["Norte", "Centro", "Norte"]  # a data da mudança já pertence à versão nova
    e = erd.current()
    assert ("warehouse.fct_vendas", "sk_cliente", "warehouse.dim_clientes") in {(r["filho"], r["coluna"], r["pai"]) for r in e["relacoes"]}
    if db.is_pg():
        with db.tx() as c:
            assert c.one("SELECT count(*) FROM pg_constraint WHERE contype = 'f' AND conname = 'fk_fct_vendas_sk_cliente'") == 1


def test_mesmo_dia_ausencias_colunas_novas_e_erros(scd):
    db, day = scd
    day["d"] = date(2025, 6, 1)
    put(db, "clientes", [{**C1[0], "regiao": "Centro"}, *C1[1:]])
    pipeline.run()
    put(db, "clientes", [{**C1[0], "regiao": "Lisboa"}, C1[1]])  # corrigido no mesmo dia; C3 desaparece
    r = pipeline.run()
    h = db.read("history", "clientes")
    assert len(h) == 4 and h[(h["id_cliente"] == "C1") & h["atual"]]["regiao"].tolist() == ["Lisboa"]
    assert h[~h["na_origem"].astype(bool) & h["atual"]]["id_cliente"].tolist() == ["C3"] and r["status"] == "com avisos"
    assert db.read("warehouse", "fct_vendas")["sk_cliente"].notna().all()  # vendas de C3 mantêm a ligação
    day["d"] = date(2025, 7, 1)
    put(db, "clientes", [{**x, "canal": "Web"} for x in C1[1:]] + [{**C1[0], "regiao": "Lisboa", "canal": "Loja"}])
    cfg = meta.recipes()["clientes"]
    cfg["columns"].append({**cfg["columns"][1], "origem": "canal", "destino": "canal"})
    meta.save_recipe("clientes", cfg)
    pipeline.run()
    h = db.read("history", "clientes")
    assert len(h) == 4 and h[h["atual"]]["canal"].notna().all()
    cfg["dedupe"] = []
    meta.save_recipe("clientes", cfg)
    put(db, "clientes", [{**C1[0], "canal": "x"}, {**C1[0], "canal": "y"}])
    r = pipeline.run()
    assert r["status"] == "falhou" and len(db.read("history", "clientes")) == 4


def test_colunas_tipo_1(scd):
    db, day = scd
    meta.save_history("clientes", "id_cliente", ["regiao"])
    day["d"] = date(2025, 6, 1)
    put(db, "clientes", [{**C1[0], "regiao": "Centro"}, *C1[1:]])
    pipeline.run()
    put(db, "clientes", [{**C1[0], "regiao": "Centro", "nome": "Ana, S.A."}, *C1[1:]])
    pipeline.run()
    h = db.read("history", "clientes")
    assert len(h) == 4 and set(h[h["id_cliente"] == "C1"]["nome"]) == {"Ana, S.A."}
    meta.save_setting("setor", "seguros")
    assert project_io.load(project_io.export()) and meta.histories()["clientes"]["colunas"] == ["regiao"]


def test_desligar_historico_conserva_versoes(scd):
    db, _ = scd
    a = modeling.analyse(["clientes", "vendas"])
    assert a["tabelas"]["clientes"]["historico"]  # não se desliga por engano ao gerar de novo
    a["tabelas"]["clientes"]["historico"] = False
    modeling.apply(modeling.generate(a), ["clientes", "vendas"])
    r = pipeline.run()
    assert r["status"] == "sucesso", r["steps"]
    assert meta.histories() == {} and db.count("history", "clientes") == 3 and "sk_cliente" not in dict(db.columns("warehouse", "fct_vendas"))


def test_ligar_historico_num_esquema_existente(scd):
    db, day = scd
    t = ["clientes", "vendas"]
    a = modeling.analyse(t)
    a["tabelas"]["clientes"]["historico"] = False
    modeling.apply(modeling.generate(a), t)
    pipeline.run()
    a = modeling.analyse(t)
    a["tabelas"]["clientes"]["historico"] = True
    modeling.apply(modeling.generate(a), t)
    day["d"] = date(2025, 8, 1)
    put(db, "clientes", [{**C1[0], "regiao": "Centro"}, *C1[1:]])
    r = pipeline.run()
    assert r["status"] == "sucesso", r["steps"]
    assert db.count("warehouse", "dim_clientes") == 4  # a chave natural já se pode repetir


@pytest.mark.parametrize("code", list(industries.SECTORS))
def test_setores_ponta_a_ponta(fresh, code):
    r = industries.load_sample(code)
    assert r["status"] == "sucesso", [s for s in r["steps"] if s["status"] != "ok"]
    s = industries.SECTORS[code]
    a = modeling.analyse([f"ex_{code}_{t}" for t in (*s["dimensoes"], *s["factos"])])
    assert {t.removeprefix(f"ex_{code}_") for t, i in a["tabelas"].items() if i["papel"] == "facto"} == set(s["factos"])
    links = {(r["filho"], r["pai"]) for r in a["relacoes"] if r["usar"]}
    assert links == {(f"ex_{code}_{f}", f"ex_{code}_{d}") for f, v in s["factos"].items() for d in v[1]}
    models, missing = industries.kpi_models(code)
    assert not missing and len(models) == 2
    for m in models:
        d = fresh.read("marts", m["name"])
        assert len(d) > 12 and d.notna().all(axis=None)


def test_agente_propoe_esquema(scd):
    db, _ = scd
    ses = agent.Session("q")
    n = len(meta.models())
    assert "aprovação" in ses.call("propor_esquema", {"tabelas": ["clientes", "vendas"], "estilo": "floco", "historico": ["clientes"], "motivo": "x"})
    assert len(meta.models()) == n
    with pytest.raises(ValueError):
        ses.call("propor_esquema", {"tabelas": ["clientes", "vendas"], "estilo": "floco", "historico": ["vendas"], "motivo": "x"})
    agent.apply_proposal(ses.proposals[0])
    assert pipeline.run()["status"] == "sucesso"
    assert "Setores com modelo" in ses.call("modelo_do_setor", {}) and "sinistros" in ses.call("modelo_do_setor", {"setor": "seguros"})
    assert "Seguros" not in industries.context()
    meta.save_setting("setor", "seguros")
    assert "Seguros" in industries.context()


def test_historico_sugerido_pelo_setor():
    assert industries.suggests_history("seguros", "ex_seguros_tomadores") and industries.suggests_history("seguros", "clientes")
    assert not industries.suggests_history("seguros", "ex_seguros_sinistros") and not industries.suggests_history("outro", "clientes")
