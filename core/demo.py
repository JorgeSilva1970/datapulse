"""Projeto de demonstração: dados FICTÍCIOS e deliberadamente sujos, com o pipeline completo já montado."""
from __future__ import annotations

import random
from datetime import date, timedelta

import pandas as pd

from . import clean, ingest, meta, pipeline, profile

REGIONS = [("Norte", 41.45, -8.30), ("Centro", 40.20, -8.10), ("Lisboa", 38.75, -9.15), ("Alentejo", 38.20, -7.90),
           ("Algarve", 37.10, -8.10), ("Madeira", 32.75, -17.00), ("Açores", 37.80, -25.50)]
PRODUCTS = [("Válvula", 42.5), ("Sensor", 118.0), ("Motor", 860.0), ("Cabo", 9.9), ("Painel", 315.0)]


def _pt(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def files() -> dict[str, bytes]:
    rnd = random.Random(42)
    cli = ["ID Cliente;Nome;Região;Segmento;Email"]
    for i in range(1, 121):
        reg = rnd.choices(REGIONS, [25, 18, 30, 8, 10, 4, 5])[0][0]
        reg = reg.upper() if rnd.random() < .08 else f" {reg} " if rnd.random() < .05 else reg
        cli.append(f"C{i:04d};Empresa Fictícia {i:03d};{reg};{rnd.choice(['PME', 'Grande', 'Micro'])};contacto{i}@exemplo.pt")
    ven = ["N.º Venda;Data;ID Cliente;Produto;Quantidade;Preço Unitário (€);Desconto"]
    d0 = date(2025, 1, 1)
    for i in range(1, 1501):
        d = d0 + timedelta(days=int(rnd.triangular(0, 700, 520)))
        ds = d.isoformat() if rnd.random() < .15 else d.strftime("%d/%m/%Y")
        prod, price = rnd.choice(PRODUCTS)
        price *= rnd.uniform(.9, 1.15)
        prod = prod.lower() if rnd.random() < .06 else prod
        qty = str(rnd.randint(1, 40)) if rnd.random() > .01 else "muitos"
        line = f"V{i:05d};{ds};C{rnd.randint(1, 120):04d};{prod};{qty};{_pt(price)};{rnd.choice(['', '0', '5%', '10%', 'n/d'])}"
        ven.append(line)
        if rnd.random() < .015:
            ven.append(line)
    reg = "regiao,latitude,longitude\n" + "\n".join(f"{a},{b},{c}" for a, b, c in REGIONS)
    return {"demo_clientes": "\n".join(cli).encode("cp1252"), "demo_vendas": "\n".join(ven).encode("cp1252"),
            "demo_regioes": reg.encode()}


MODELS = [
    ("warehouse", "demo_dim_cliente", "Dimensão de clientes, com coordenadas da região.",
     """SELECT c.id_cliente, c.nome, c.regiao, c.segmento, r.latitude, r.longitude
FROM staging.demo_clientes AS c
LEFT JOIN staging.demo_regioes AS r ON r.regiao = c.regiao"""),
    ("warehouse", "demo_fct_vendas", "Factos de vendas: uma linha por venda, com valor líquido calculado.",
     """SELECT
  v.n_venda,
  v.data,
  v.id_cliente,
  v.produto,
  v.quantidade,
  v.preco_unitario,
  coalesce(v.desconto, 0) / 100.0 AS taxa_desconto,
  round(CAST(v.quantidade * v.preco_unitario * (1 - coalesce(v.desconto, 0) / 100.0) AS DECIMAL(18, 2)), 2) AS valor_liquido
FROM staging.demo_vendas AS v"""),
    ("marts", "demo_vendas_mensais", "Vendas por mês e produto.",
     """SELECT CAST(date_trunc('month', data) AS DATE) AS mes, produto,
  count(*) AS n_vendas, sum(quantidade) AS unidades, sum(valor_liquido) AS receita
FROM warehouse.demo_fct_vendas
GROUP BY 1, 2
ORDER BY 1, 2"""),
    ("marts", "demo_vendas_regiao", "Vendas por região, com coordenadas para o mapa.",
     """SELECT c.regiao, c.latitude, c.longitude, count(DISTINCT f.id_cliente) AS clientes,
  count(*) AS n_vendas, sum(f.valor_liquido) AS receita
FROM warehouse.demo_fct_vendas AS f
JOIN warehouse.demo_dim_cliente AS c ON c.id_cliente = f.id_cliente
GROUP BY 1, 2, 3
ORDER BY receita DESC"""),
    ("marts", "demo_clientes_rfm", "Recência, frequência e valor por cliente.",
     """WITH ult AS (SELECT max(data) AS ref FROM warehouse.demo_fct_vendas)
SELECT f.id_cliente, c.segmento, c.regiao, max(f.data) AS ultima_compra,
  (SELECT ref FROM ult) - max(f.data) AS dias_sem_comprar,
  count(*) AS frequencia, sum(f.valor_liquido) AS valor
FROM warehouse.demo_fct_vendas AS f
JOIN warehouse.demo_dim_cliente AS c ON c.id_cliente = f.id_cliente
GROUP BY 1, 2, 3"""),
]
TESTS = [
    ("staging.demo_vendas", "unico", "n_venda", {}, "erro"), ("staging.demo_vendas", "nao_nulo", "n_venda, data, id_cliente", {}, "erro"),
    ("staging.demo_clientes", "unico", "id_cliente", {}, "erro"),
    ("warehouse.demo_dim_cliente", "valores_aceites", "segmento", {"valores": ["PME", "Grande", "Micro"]}, "erro"),
    ("warehouse.demo_dim_cliente", "nao_nulo", "latitude", {}, "aviso"),
    ("warehouse.demo_fct_vendas", "relacao", "id_cliente", {"tabela": "warehouse.demo_dim_cliente", "coluna": "id_cliente"}, "erro"),
    ("warehouse.demo_fct_vendas", "intervalo", "valor_liquido", {"min": 0}, "erro"),
    ("marts.demo_vendas_mensais", "min_linhas", "", {"min": 12}, "aviso"),
]
CHARTS = [("Receita mensal por produto", {"tabela": "demo_vendas_mensais", "tipo": "Linha", "x": "mes", "y": "receita", "agregacao": "Soma", "cor": "produto"}),
          ("Receita por região", {"tabela": "demo_vendas_regiao", "tipo": "Barras", "x": "regiao", "y": "receita", "agregacao": "Soma", "cor": ""}),
          ("Mapa da receita", {"tabela": "demo_vendas_regiao", "tipo": "Mapa", "x": "regiao", "y": "receita", "agregacao": "Soma", "cor": ""})]


def load() -> dict:
    for name, data in files().items():
        df = ingest.parse_file(data, f"{name}.csv")
        meta.save_source(name, "file", {"ficheiro": f"{name}.csv"}, description="Demonstração — dados fictícios")
        ingest.load(name, df, "replace", h=ingest.file_hash(data))
        raw = ingest.to_raw(df)
        cfg = clean.suggest(raw, profile.profile(raw))
        for c in cfg["columns"]:
            c["destino"] = {"n_o_venda": "n_venda"}.get(c["destino"], c["destino"])
            if c["origem"] == "email":      # minimização de dados: não é preciso para a análise
                c["manter"] = False
            if c["origem"] in ("regiao", "produto"):
                c["caixa"] = "Título"
        cfg["dedupe"] = [{"n_o_venda": "n_venda"}.get(k, k) for k in cfg["dedupe"]]
        meta.save_recipe(name, cfg)
    for layer, name, desc, sql in MODELS:
        meta.save_model(layer, name, sql, desc, author="demonstração")
    for t in TESTS:
        meta.save_test(t[0], t[1], t[2], t[3], t[4])
    have = {c["title"] for c in meta.charts()}
    for title, cfg in CHARTS:
        if title not in have:
            meta.save_chart(title, cfg)
    return pipeline.run("demonstração", ingest_sources=False)
