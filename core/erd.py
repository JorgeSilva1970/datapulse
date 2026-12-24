"""Diagrama entidade-relação (ERD) do warehouse: desenho, classificação do esquema e exportação."""
from __future__ import annotations

from html import escape

from . import db, modeling

COLORS = {"facto": "#e4572e", "dimensão": "#1d6fa5", "subdimensão": "#2a9d8f", "tabela larga": "#7b5ea7", "isolada": "#5c6b7a"}


def current(schemas: tuple[str, ...] = ("warehouse",)) -> dict:
    """ERD das tabelas publicadas."""
    pk, fks = modeling.keys()
    t = db.tables()
    names = [f"{r.esquema}.{r.tabela}" for r in t.itertuples() if r.esquema in schemas]
    rels = [f for f in fks if f["filho"] in names and f["pai"] in names]
    tabs = {n: {"colunas": [(c, ty) for c, ty in db.columns(*n.split(".")) if not c.startswith("_")], "pk": pk.get(n, [])} for n in names}
    return _roles({"tabelas": tabs, "relacoes": rels})


def proposed(plan: dict, analysis: dict | None = None) -> dict:
    """ERD de uma proposta ainda não aplicada."""
    types = {"data": "date", "inicio_mes": "date", "nome_mes": "varchar", "fim_de_semana": "boolean", "sk": "bigint", "valido_de": "date", "valido_ate": "date", "atual": "boolean", "na_origem": "boolean", **dict.fromkeys(("ano", "trimestre", "mes", "dia_semana"), "integer")}
    for i in (analysis or {}).get("tabelas", {}).values():
        types.update(i["colunas"])
    tabs = {f"{m['layer']}.{m['name']}": {"colunas": [(c, types.get(c, "date" if c.endswith("_dia") else "bigint" if c.startswith("sk_") else "")) for c in m["colunas"]], "pk": [m["chave"]] if m["chave"] else [], "papel": m["papel"]}
            for m in plan["modelos"] if m["layer"] == "warehouse"}
    rels = [{"filho": t, "coluna": c, "pai": p["tabela"], "coluna_pai": p["coluna"], "severidade": s} for t, k, c, p, s in plan["testes"] if k == "relacao"]
    return {"tabelas": tabs, "relacoes": rels}


def _roles(e: dict) -> dict:
    child, parent = {r["filho"] for r in e["relacoes"]}, {r["pai"] for r in e["relacoes"]}
    facts = child - parent
    direct = {r["pai"] for r in e["relacoes"] if r["filho"] in facts}
    for n, t in e["tabelas"].items():
        t["papel"] = "facto" if n in facts else "dimensão" if n in direct else "subdimensão" if n in parent else "isolada"
    return e


def classify(e: dict) -> str:
    """Nome do padrão que as relações formam."""
    t, rel = e["tabelas"], e["relacoes"]
    facts = [n for n in t if t[n]["papel"] == "facto"]
    if not facts or not rel:
        return "sem relações definidas"
    snow = any(t[r["filho"]]["papel"] != "facto" for r in rel)
    uses: dict[str, set] = {}
    for r in rel:
        if r["filho"] in facts:
            uses.setdefault(r["pai"], set()).add(r["filho"])
    shared = any(len(v) > 1 for v in uses.values())
    base = "floco de neve" if snow else "estrela"
    return f"constelação em {base}" if shared else base if len(facts) == 1 else f"{len(facts)} esquemas em {base}, separados"


def dot(e: dict, max_cols: int = 14) -> str:
    """Graphviz com cardinalidade em pé de galinha."""
    fk = {(r["filho"], r["coluna"]) for r in e["relacoes"]}
    out = ['digraph { rankdir=LR; bgcolor="transparent"; nodesep=0.45; ranksep=1.1; node [shape=plain fontname="Helvetica" fontsize=11]; edge [color="#5c6b7a" dir=both arrowtail=crow arrowhead=teetee];']
    for n, t in e["tabelas"].items():
        cols = sorted(t["colunas"], key=lambda c: (c[0] not in t["pk"], (n, c[0]) not in fk))
        shown = cols[:max(max_cols, sum(c[0] in t["pk"] or (n, c[0]) in fk for c in cols))]
        rows = "".join(f'<TR><TD PORT="{escape(c)}" ALIGN="LEFT" BGCOLOR="white">{"PK " if c in t["pk"] else ""}{"FK " if (n, c) in fk else ""}{escape(c)}</TD>'
                       f'<TD PORT="{escape(c)}__r" ALIGN="LEFT" BGCOLOR="white"><FONT COLOR="#5c6b7a">{escape(_short(ty))} </FONT></TD></TR>' for c, ty in shown)
        if len(cols) > len(shown):
            rows += f'<TR><TD COLSPAN="2" ALIGN="LEFT" BGCOLOR="white"><FONT COLOR="#5c6b7a">+ {len(cols) - len(shown)} colunas</FONT></TD></TR>'
        out.append(f'"{n}" [label=<<TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="4" COLOR="#b8c4d0"><TR><TD COLSPAN="2" BGCOLOR="{COLORS[t["papel"]]}">'
                   f'<FONT COLOR="white"><B>{escape(n.split(".")[1])}</B> · {t["papel"]}</FONT></TD></TR>{rows}</TABLE>>];')
    for r in e["relacoes"]:
        style = " style=dashed" if r.get("severidade") == "aviso" else ""
        out.append(f'"{r["filho"]}":"{r["coluna"]}__r":e -> "{r["pai"]}":"{r["coluna_pai"]}":w [{style}];')
    return "\n".join(out) + "}"


def _short(ty: str) -> str:
    return {"character varying": "varchar", "double precision": "double", "timestamp without time zone": "timestamp"}.get(ty.lower(), ty.lower())


def _pg(ty: str) -> str:
    return {"varchar": "text", "double": "double precision"}.get(_short(ty), _short(ty) or "text")


def ddl(e: dict) -> str:
    """CREATE TABLE + chaves, em PostgreSQL: documenta o modelo ou recria-o vazio noutra base."""
    sch = sorted({n.split(".")[0] for n in e["tabelas"]})
    out = [f"CREATE SCHEMA IF NOT EXISTS {s};" for s in sch]
    for n, t in e["tabelas"].items():
        lines = [f"  {db.q(c)} {_pg(ty)}" for c, ty in t["colunas"]]
        if t["pk"]:
            lines.append(f"  PRIMARY KEY ({', '.join(map(db.q, t['pk']))})")
        out.append(f"CREATE TABLE {n} (\n" + ",\n".join(lines) + "\n);")
    for r in e["relacoes"]:
        s, t = r["filho"].split(".")
        warn = "-- atenção: nos dados atuais podem existir valores sem par\n" if r.get("severidade") == "aviso" else ""
        out.append(f"{warn}ALTER TABLE {r['filho']} ADD CONSTRAINT {modeling._cname('fk', t, r['coluna'])}\n  FOREIGN KEY ({db.q(r['coluna'])}) REFERENCES {r['pai']} ({db.q(r['coluna_pai'])});")
    return "\n\n".join(out) + "\n"


def mermaid(e: dict) -> str:
    """Mermaid erDiagram: o GitHub desenha-o diretamente num ficheiro .md."""
    fk = {(r["filho"], r["coluna"]) for r in e["relacoes"]}
    out = ["erDiagram"]
    for n, t in e["tabelas"].items():
        out.append(f"  {n.split('.')[1]} {{")
        for c, ty in t["colunas"]:
            tag = ", ".join(x for x, ok in (("PK", c in t["pk"]), ("FK", (n, c) in fk)) if ok)
            out.append(f"    {_short(ty).split('(')[0].replace(' ', '_') or 'text'} {c} {tag}".rstrip())
        out.append("  }")
    out += [f"  {r['pai'].split('.')[1]} ||--o{{ {r['filho'].split('.')[1]} : \"{r['coluna']}\"" for r in e["relacoes"]]
    return "\n".join(out) + "\n"
