import random

import pandas as pd
import pytest

from core import clean, erd, ingest, meta, modeling, pipeline, project_io


def retalho():
    r = random.Random(1)
    lojas = [("L1", "Lisboa"), ("L2", "Porto"), ("L3", "Braga"), ("L4", "Faro")]
    cat = [("C1", "Bebidas"), ("C2", "Padaria"), ("C3", "Limpeza")]
    prod = [(f"P{i:02d}", f"Produto {i}", cat[i % 3][0], 1.5 + i) for i in range(1, 21)]
    canais = [("ON", "Online", "Digital"), ("AP", "App", "Digital"), ("LJ", "Balcão", "Físico"), ("TL", "Telefone", "Remoto")]
    vendas = []
    for i in range(1, 401):
        c = r.choice(canais)
        vendas.append((f"V{i:04d}", f"2025-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}", r.choice(prod)[0], r.choice(lojas)[0], c[0], c[1], c[2], r.randint(1, 9), round(r.uniform(1, 50), 2)))
    stock = [(f"2025-{m:02d}-01", p[0], lj[0], r.randint(0, 99)) for m in range(1, 4) for p in prod for lj in lojas]
    return {"lojas": pd.DataFrame(lojas, columns=["cod_loja", "cidade"]), "categorias": pd.DataFrame(cat, columns=["cod_categoria", "categoria"]),
            "produtos": pd.DataFrame(prod, columns=["cod_produto", "nome", "cod_categoria", "preco_base"]),
            "vendas": pd.DataFrame(vendas, columns=["n_venda", "data", "cod_produto", "cod_loja", "cod_canal", "canal", "tipo_canal", "quantidade", "valor"]),
            "stock": pd.DataFrame(stock, columns=["data", "cod_produto", "cod_loja", "existencias"])}


@pytest.fixture()
def loja(fresh):
    for n, df in retalho().items():
        ingest.load(n, df.astype(str))
        meta.save_recipe(n, clean.suggest(fresh.read("raw", n)))
    assert pipeline.run()["status"] == "sucesso"
    return fresh


T = ["lojas", "categorias", "produtos", "vendas", "stock"]


def test_analise(loja):
    a = modeling.analyse(T)
    i = a["tabelas"]
    assert {t: i[t]["papel"] for t in T} == {"lojas": "dimensão", "categorias": "dimensão", "produtos": "dimensão", "vendas": "facto", "stock": "facto"}
    got = {(r["filho"], r["coluna"], r["pai"]) for r in a["relacoes"] if r["usar"]}
    assert got == {("vendas", "cod_produto", "produtos"), ("vendas", "cod_loja", "lojas"), ("stock", "cod_produto", "produtos"),
                   ("stock", "cod_loja", "lojas"), ("produtos", "cod_categoria", "categorias")}
    assert i["vendas"]["hierarquias"] == [{"chave": "cod_canal", "atributos": ["canal", "tipo_canal"], "valores": 4}]
    r = modeling.recommend(a)
    assert r["topologia"] == "constelação" and r["estilo"] == "estrela" and set(r["partilhadas"]) == {"produtos", "lojas"}


@pytest.mark.parametrize("style", ["estrela", "floco"])
def test_gerar_executar_e_chaves(loja, style):
    db = loja
    assert ("dim_categorias" in [m["name"] for m in modeling.generate(modeling.analyse(T), style)["modelos"]]) == (style == "floco")
    plan = modeling.generate(modeling.analyse(T), style, wide=True)
    modeling.apply(plan, T)
    for _ in range(2):  # a segunda execução recria tabelas já ligadas por chaves estrangeiras
        r = pipeline.run()
        assert r["status"] == "sucesso", r["steps"]
    e = erd.current()
    assert erd.classify(e) == ("constelação em estrela" if style == "estrela" else "constelação em floco de neve")
    assert erd.classify(erd._roles(erd.proposed(plan))) == erd.classify(e)
    obt = db.read("marts", "obt_vendas")
    assert len(obt) == 400 and {"categoria", "cidade", "tipo_canal", "data_nome_mes"} <= set(obt.columns)
    assert abs(obt["valor"].sum() - db.read("staging", "vendas")["valor"].sum()) < .01
    assert ("categoria" in dict(db.columns("warehouse", "dim_produtos"))) == (style == "estrela")
    assert db.count("warehouse", "dim_data") == 365
    if db.is_pg():
        with db.tx() as c:
            fk = c.one("SELECT count(*) FROM information_schema.table_constraints WHERE constraint_type = 'FOREIGN KEY' AND table_schema = 'warehouse'")
            pk = c.one("SELECT count(*) FROM information_schema.table_constraints WHERE constraint_type = 'PRIMARY KEY' AND table_schema = 'warehouse'")
        assert fk == len(e["relacoes"]) and pk == len([m for m in plan["modelos"] if m["chave"]])
        db.drop("warehouse", "dim_lojas")  # com FK a apontar para ela


def test_mudar_de_estilo_limpa_o_anterior(loja):
    a = modeling.analyse(T)
    modeling.apply(modeling.generate(a, "floco"), T)
    pipeline.run()
    res = modeling.apply(modeling.generate(a, "estrela"), T)
    assert pipeline.run()["status"] == "sucesso"
    assert erd.classify(erd.current()) == "constelação em estrela", res
    meta.save_model("warehouse", "dim_lojas", "SELECT * FROM staging.lojas")
    assert modeling.conflicts(modeling.generate(a, "estrela")) == ["warehouse.dim_lojas"]


def test_dimensao_antes_do_facto(loja):
    meta.save_model("warehouse", "a_facto", "SELECT cod_loja, valor FROM staging.vendas")
    meta.save_model("warehouse", "z_dim", "SELECT * FROM staging.lojas")
    meta.save_test("warehouse.a_facto", "relacao", "cod_loja", {"tabela": "warehouse.z_dim", "coluna": "cod_loja"})
    assert pipeline.run()["status"] == "sucesso"


def test_orfas_dao_aviso_sem_bloquear(loja):
    v = retalho()["vendas"].astype(str)
    v.loc[0, "cod_loja"] = "L9"
    ingest.load("vendas", v)
    pipeline.run()
    a = modeling.analyse(T)
    r = next(r for r in a["relacoes"] if (r["filho"], r["coluna"]) == ("vendas", "cod_loja"))
    assert r["orfas"] == 1 and r["usar"]
    modeling.apply(modeling.generate(a), T)
    out = pipeline.run()
    assert out["status"] == "com avisos" and loja.count("warehouse", "fct_vendas") == 400


def test_inteiros_nao_criam_relacoes_falsas(fresh):
    for n, c in {"alunos": "id_aluno", "cursos": "id_curso"}.items():
        ingest.load(n, pd.DataFrame({c: [str(i) for i in range(1, 30)], "nota": [str(i % 7) for i in range(29)]}))
        meta.save_recipe(n, {**clean.suggest(fresh.read("raw", n))})
        cfg = meta.recipes()[n]
        for x in cfg["columns"]:
            x["tipo"] = "inteiro"
        meta.save_recipe(n, cfg)
    pipeline.run()
    assert modeling.analyse(["alunos", "cursos"])["relacoes"] == []


def test_exportacoes(loja):
    modeling.apply(modeling.generate(modeling.analyse(T), "floco"), T)
    pipeline.run()
    e = erd.current()
    assert erd.mermaid(e).startswith("erDiagram") and "dim_lojas ||--o{ fct_vendas" in erd.mermaid(e)
    ddl = erd.ddl(e)
    assert ddl.count("PRIMARY KEY") >= 6 and "FOREIGN KEY" in ddl
    assert erd.dot(e).count("->") == len(e["relacoes"])
    project_io.load(project_io.export())
    if loja.is_pg():  # o DDL exportado corre numa base vazia
        import psycopg

        with psycopg.connect(__import__("core.config", fromlist=["x"]).DATABASE_URL) as c:
            c.execute("DROP SCHEMA warehouse CASCADE")
            c.execute(ddl)
            c.rollback()
