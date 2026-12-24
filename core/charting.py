"""Gráficos guardados: consulta agregada na base de dados + figura Plotly."""
from __future__ import annotations

import pandas as pd
import plotly.express as px

from . import db

AGG = {"Soma": "sum", "Média": "avg", "Mínimo": "min", "Máximo": "max", "Contagem": "count"}
TYPES = ["Barras", "Linha", "Dispersão", "Mapa", "Indicador", "Tabela"]
PALETTE = ["#1d6fa5", "#e4572e", "#2a9d8f", "#e9a13b", "#7b5ea7", "#5c6b7a", "#c1558b", "#8a9a2b"]


def data(cfg: dict) -> pd.DataFrame:
    t, tipo = db.fq("marts", cfg["tabela"]), cfg["tipo"]
    cols = {c for c, _ in db.columns("marts", cfg["tabela"])}
    for k in ("x", "y", "cor"):
        if cfg.get(k) and cfg[k] not in cols:
            raise ValueError(f"A coluna {cfg[k]} já não existe em marts.{cfg['tabela']}.")
    y, agg = db.q(cfg["y"]), AGG[cfg.get("agregacao", "Soma")]
    if tipo == "Tabela":
        sql = f"SELECT * FROM {t} LIMIT 1000"
    elif tipo == "Indicador":
        sql = f"SELECT {agg}({y}) AS valor FROM {t}"
    elif tipo == "Mapa":
        if not {"latitude", "longitude"} <= cols:
            raise ValueError("O mapa precisa das colunas latitude e longitude.")
        sql = f"SELECT {db.q(cfg['x'])}, latitude, longitude, {agg}({y}) AS {y} FROM {t} WHERE latitude IS NOT NULL GROUP BY 1, 2, 3 LIMIT 5000"
    elif tipo == "Dispersão":
        sql = f"SELECT {db.q(cfg['x'])}, {y}" + (f", {db.q(cfg['cor'])}" if cfg.get("cor") else "") + f" FROM {t} LIMIT 5000"
    else:
        g = [db.q(cfg["x"])] + ([db.q(cfg["cor"])] if cfg.get("cor") else [])
        order = "1" if tipo == "Linha" else f"{agg}({y}) DESC"
        sql = f"SELECT {', '.join(g)}, {agg}({y}) AS {y} FROM {t} GROUP BY {', '.join(g)} ORDER BY {order} LIMIT 5000"
    with db.tx() as c:
        return c.df(sql)


def figure(cfg: dict, d: pd.DataFrame, title: str = ""):
    x, y, cor = cfg["x"], cfg["y"], cfg.get("cor") or None
    kw = dict(color=cor, title=title, color_discrete_sequence=PALETTE)
    if cfg["tipo"] == "Linha":
        f = px.line(d, x=x, y=y, **kw)
    elif cfg["tipo"] == "Dispersão":
        f = px.scatter(d, x=x, y=y, **kw)
    elif cfg["tipo"] == "Mapa":
        d = d.assign(_t=d[y].astype(float).clip(lower=0))
        f = px.scatter_geo(d, lat="latitude", lon="longitude", size="_t", hover_name=x, hover_data={y: True, "_t": False, "latitude": False, "longitude": False},
                           title=title, size_max=38, color_discrete_sequence=PALETTE)
        f.update_geos(fitbounds="locations", showcountries=True, showland=True, landcolor="#f1f3f5", resolution=50)
    else:
        f = px.bar(d, x=x, y=y, **kw)
    f.update_layout(margin=dict(l=10, r=10, t=50, b=10), separators=", ")
    return f
