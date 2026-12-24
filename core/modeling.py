"""Assistente de modelação dimensional: analisa as tabelas limpas e propõe estrela, floco de neve ou constelação.

Passos: chaves → relações (inclusão de valores) → papel (facto/dimensão) → hierarquias (dependências funcionais)
→ recomendação justificada → modelos SQL e testes. Tudo é uma sugestão medida nos dados: a pessoa confirma antes de gerar.
"""
from __future__ import annotations

import re

import pandas as pd

from . import db, meta, profile, sqlguard

AUTHOR = "assistente dimensional"
STYLES = {"estrela": "Estrela — dimensões completas numa só tabela", "floco": "Floco de neve — hierarquias em tabelas próprias"}
ROLES = ["facto", "dimensão", "ignorar"]
NUMERIC = ("int", "double", "numeric", "decimal", "real", "float")
_DATE_SRC = re.compile(r'SELECT "([a-z0-9_]+)" AS d FROM staging\."?([a-z0-9_]+)"?', re.I)


# ----------------------------------------------------------------------------- utilitários
def _is_num(t: str) -> bool:
    return any(k in t.lower() for k in NUMERIC)


def _is_date(t: str) -> bool:
    return "date" in t.lower() or "timestamp" in t.lower()


def _family(t: str) -> str:
    return "num" if _is_num(t) else "date" if _is_date(t) else "bool" if "bool" in t.lower() else "text"


def _tokens(s: str) -> set[str]:
    """Palavras significativas, no singular aproximado: «id_clientes» → {client}."""
    out = set()
    for w in s.split("_"):
        if w in ("id", "cod", "codigo", "n", "no", "num", "numero", "nr", "o", "de", "da", "do", "dim", "fct", "stg", "demo", "key", "fk", "pk", "ref"):
            continue
        out.add(re.sub(r"(oes|aes|ais|eis|es|s|e|a|o)$", "", w) or w)
    return out


def _name_match(child_col: str, parent_table: str, parent_col: str) -> bool:
    generic = child_col in ("id", "codigo", "cod")
    return (child_col == parent_col and not generic) or bool(_tokens(child_col) & (_tokens(parent_table) | _tokens(parent_col)))


def _base(table: str) -> str:
    return re.sub(r"^(stg|dim|fct)_", "", table)


def _name(prefix: str, base: str) -> str:
    return db.ident(f"{prefix}_{base}"[:50].rstrip("_"))


# ----------------------------------------------------------------------------- análise
def _key(df: pd.DataFrame, cols: dict[str, str]) -> str:
    """Chave de uma coluna: única, sem vazios e, de preferência, com nome de identificador."""
    cand = [c for c, t in cols.items() if _family(t) in ("text", "num") and "double" not in t.lower()
            and df[c].notna().all() and df[c].is_unique]
    if not cand:
        return ""
    named = [c for c in cand if profile.KEY_NAMES.search(c)]
    pool = named or [c for c in cand if _family(cols[c]) == "text"] or []
    return pool[0] if pool else ""


def _fds(df: pd.DataFrame, cols: dict[str, str], exclude: set[str]) -> list[dict]:
    """Dependências funcionais X → {Y…} entre textos repetidos (ex.: concelho → distrito)."""
    n = len(df)
    text = [c for c, t in cols.items() if c not in exclude and _family(t) == "text"]
    dist = {c: df[c].nunique() for c in text}
    out = []
    for x in text:
        if not 2 <= dist[x] <= n / 3:   # precisa de repetição suficiente para a regra ter significado
            continue
        d = df[df[x].notna()]
        g = d.groupby(x)
        ys = [y for y in text if y != x and 1 < dist[y] <= dist[x] and (g[y].nunique(dropna=False) == 1).all()]
        if ys:
            out.append({"chave": x, "atributos": ys, "valores": int(dist[x])})
    # prefere o determinante que explica mais colunas; em empate 1-para-1, o que tem nome de código
    out.sort(key=lambda r: (-len(r["atributos"]), not profile.KEY_NAMES.search(r["chave"]), -r["valores"]))
    used: set[str] = set()
    keep = []
    for r in out:
        if r["chave"] in used:
            continue
        ys = [y for y in r["atributos"] if y not in used]
        if ys:
            keep.append({**r, "atributos": ys})
            used |= {r["chave"], *ys}
    return keep


def analyse(tables: list[str]) -> dict:
    """Lê staging.<tabela> e devolve chaves, relações, papéis e hierarquias."""
    data, info = {}, {}
    for t in tables:
        cols = {c: ty for c, ty in db.columns("staging", t) if not c.startswith("_")}
        df = db.read("staging", t)[list(cols)]
        data[t] = df
        info[t] = {"colunas": cols, "linhas": len(df), "chave": _key(df, cols) if len(df) else "", "notas": []}

    rels = []
    uniq = {(t, c): set(data[t][c].dropna().unique()) for t in tables for c, ty in info[t]["colunas"].items() if _family(ty) in ("text", "num")}
    for p in tables:
        k = info[p]["chave"]
        if not k:
            continue
        pv, pf = uniq[(p, k)], _family(info[p]["colunas"][k])
        for c in tables:
            if c == p:
                continue
            for col, ty in info[c]["colunas"].items():
                if _family(ty) != pf or (c, col) not in uniq:
                    continue
                vals = uniq[(c, col)]
                if not vals:
                    continue
                cover = len(vals & pv) / len(vals)
                named = _name_match(col, p, k)
                # números coincidem por acaso (1, 2, 3…): só contam se o nome também apontar para a tabela
                if cover < .8 or (pf == "num" and not named) or (not named and len(vals) < 3):
                    continue
                if col == info[c]["chave"] and not (named and info[c]["linhas"] <= info[p]["linhas"]):
                    continue
                orphans = int((data[c][col].notna() & ~data[c][col].isin(pv)).sum())
                rels.append({"usar": bool(named), "filho": c, "coluna": col, "pai": p, "coluna_pai": k, "cobertura": round(100 * cover, 1),
                             "orfas": orphans, "confianca": "alta" if named and cover == 1 else "média" if named else "baixa"})
    best: dict[tuple, dict] = {}   # uma coluna só aponta para uma tabela: fica a mais provável
    for r in rels:
        k = (r["filho"], r["coluna"])
        s = (r["usar"], r["cobertura"], r["coluna"] == r["coluna_pai"])
        if k not in best or s > (best[k]["usar"], best[k]["cobertura"], best[k]["coluna"] == best[k]["coluna_pai"]):
            best[k] = r
    rels = _acyclic(sorted(best.values(), key=lambda r: (r["filho"], r["coluna"])))

    kept = meta.histories()
    for t in tables:
        i = info[t]
        out = [r for r in rels if r["usar"] and r["filho"] == t]
        inc = [r for r in rels if r["usar"] and r["pai"] == t]
        fks = {r["coluna"] for r in out}
        i["medidas"] = [c for c, ty in i["colunas"].items() if _is_num(ty) and c not in fks and c != i["chave"]
                        and not profile.KEY_NAMES.search(c) and c not in ("latitude", "longitude", "ano", "mes", "dia")]
        dates = [c for c, ty in i["colunas"].items() if _is_date(ty)]
        if inc:
            i["papel"] = "dimensão"
            if out and dates and i["medidas"]:
                i["notas"].append("tem data, medidas e é referida por outra tabela: pode ser um cabeçalho de documento (facto)")
        elif (out and (i["medidas"] or dates or len(out) >= 2)) or (i["medidas"] and dates):
            i["papel"] = "facto"
            if not i["medidas"]:
                i["notas"].append("sem medidas: facto de contagem (regista ocorrências)")
        else:
            i["papel"] = "dimensão"
            i["notas"].append("não se liga a nenhuma outra tabela: confirme o papel")
        if not i["chave"]:
            i["notas"].append("sem chave única numa só coluna")
        i["datas"] = dates
        i["historico"] = t in kept  # um histórico já ativo mantém-se até alguém o desligar
    for t in tables:
        fks = [r for r in rels if r["usar"] and r["filho"] == t]
        excl = {info[t]["chave"]} | {r["coluna"] for r in fks} | {c for c in info[t]["colunas"] if profile.PII_NAMES.search(c)}
        info[t]["hierarquias"] = _fds(data[t], info[t]["colunas"], excl) if info[t]["linhas"] >= 12 else []
    return {"tabelas": info, "relacoes": rels}


def _acyclic(rels: list[dict]) -> list[dict]:
    """Desativa relações que fechariam um ciclo (A→B→A), começando pelas menos seguras."""
    edges: dict[str, set[str]] = {}

    def reaches(a, b):
        todo, seen = [a], set()
        while todo:
            x = todo.pop()
            if x == b:
                return True
            if x not in seen:
                seen.add(x)
                todo += edges.get(x, ())
        return False
    for r in sorted(rels, key=lambda r: (-r["cobertura"], r["coluna"] != r["coluna_pai"])):
        if not r["usar"]:
            continue
        if reaches(r["pai"], r["filho"]):
            r["usar"] = False
        else:
            edges.setdefault(r["filho"], set()).add(r["pai"])
    return rels


# ----------------------------------------------------------------------------- recomendação
def _active(a: dict) -> tuple[dict, list[dict]]:
    tabs = {t: i for t, i in a["tabelas"].items() if i["papel"] != "ignorar"}
    return tabs, [r for r in a["relacoes"] if r["usar"] and r["filho"] in tabs and r["pai"] in tabs]


def recommend(a: dict) -> dict:
    tabs, rels = _active(a)
    facts = [t for t, i in tabs.items() if i["papel"] == "facto"]
    dims = [t for t, i in tabs.items() if i["papel"] == "dimensão"]
    used = {d: {r["filho"] for r in rels if r["pai"] == d and r["filho"] in facts} for d in dims}
    shared = [d for d in dims if len(used[d]) > 1]
    why = []
    if not facts:
        return {"estilo": "estrela", "topologia": "sem factos", "motivos": ["Nenhuma tabela foi reconhecida como facto. Defina o papel manualmente."],
                "factos": [], "partilhadas": []}
    # sub-dimensão usada por uma dimensão e também diretamente por um facto → normalizar evita versões divergentes
    multi = [d for d in dims if any(r["pai"] == d and r["filho"] in dims for r in rels) and
             len({r["filho"] for r in rels if r["pai"] == d}) > 1]
    big = [d for d in dims if tabs[d]["linhas"] >= 100_000 and (tabs[d]["hierarquias"] or any(r["filho"] == d and r["pai"] in dims for r in rels))]
    style = "floco" if multi or big else "estrela"
    if multi:
        why.append(f"{', '.join(multi)} serve várias tabelas: em floco de neve fica definida num só sítio.")
    if big:
        why.append(f"{', '.join(big)} é grande e tem atributos repetidos: separar a hierarquia poupa espaço.")
    if style == "estrela":
        why.append("As dimensões são pequenas ou não partilham hierarquias: a estrela dá consultas mais simples e com menos junções.")
    topo = "constelação" if len(facts) > 1 and shared else "estrelas separadas" if len(facts) > 1 else "um só facto"
    if topo == "constelação":
        why.insert(0, f"Há {len(facts)} factos que partilham dimensões ({', '.join(shared)}): é uma constelação, com dimensões conformadas.")
    elif topo == "estrelas separadas":
        why.insert(0, f"Há {len(facts)} factos sem dimensões de negócio em comum: só se cruzam pelo calendário.")
    return {"estilo": style, "topologia": topo, "motivos": why, "factos": facts, "partilhadas": shared}


def label(style: str, topo: str) -> str:
    base = {"estrela": "estrela", "floco": "floco de neve"}[style]
    return f"constelação em {base}" if topo == "constelação" else base


# ----------------------------------------------------------------------------- geração
def generate(a: dict, style: str = "estrela", calendar: bool = True, wide: bool = False) -> dict:
    """Devolve {'modelos': [...], 'testes': [...]} sem gravar nada."""
    if style not in STYLES:
        raise ValueError(f"Estilo desconhecido: {style}")
    tabs, rels = _active(a)
    if style == "estrela":  # dimensões já incluídas noutras e que nenhum facto usa diretamente não precisam de tabela própria
        folded = {t for t, i in tabs.items() if i["papel"] == "dimensão" and any(r["pai"] == t for r in rels)
                  and all(tabs[r["filho"]]["papel"] == "dimensão" for r in rels if r["pai"] == t)}
    else:
        folded = set()
    models: list[dict] = []
    tests: list[tuple] = []
    q = db.q
    hist = {t for t, i in tabs.items() if i.get("historico") and i["papel"] == "dimensão" and t not in folded}
    for t in hist:
        if not tabs[t]["chave"]:
            raise ValueError(f"{t} não tem chave única: não é possível guardar histórico.")
    names = {t: _name("fct" if i["papel"] == "facto" else "dim", _base(t)) for t, i in tabs.items() if t not in folded}
    taken = set(names.values())
    if len(taken) < len(names):
        raise ValueError("Há tabelas que dariam o mesmo nome no warehouse. Mude o nome de uma delas.")
    out_cols: dict[str, list[str]] = {}
    dates: list[tuple[str, str]] = []

    def sub_dim(table: str, h: dict) -> str:
        """Tabela própria para uma hierarquia que hoje está repetida dentro de outra tabela."""
        short = re.sub(r"^(id|cod|codigo)_|_(id|cod|codigo)$", "", h["chave"])
        n = _name("dim", short if _name("dim", short) not in taken else f"{_base(table)}_{short}")
        taken.add(n)
        cols = [h["chave"], *h["atributos"]]
        models.append({"layer": "warehouse", "name": n, "sql": f"SELECT DISTINCT {', '.join(map(q, cols))}\nFROM staging.{q(table)}\nWHERE {q(h['chave'])} IS NOT NULL",
                       "description": f"Hierarquia {' → '.join(cols)}, separada de {table}.", "papel": "subdimensão", "colunas": cols, "chave": h["chave"]})
        tests.extend([(f"warehouse.{n}", "unico", h["chave"], {}, "erro"), (f"warehouse.{n}", "nao_nulo", h["chave"], {}, "erro")])
        return n

    def fk(child: str, col: str, parent: str, pcol: str, sev: str = "erro"):
        tests.append((f"warehouse.{child}", "relacao", col, {"tabela": f"warehouse.{parent}", "coluna": pcol}, sev))

    for t in sorted(names, key=lambda x: tabs[x]["papel"] == "facto"):  # dimensões primeiro
        i, name = tabs[t], names[t]
        fact = i["papel"] == "facto"
        cols = list(i["colunas"])
        drop: set[str] = set()
        mine = [r for r in rels if r["filho"] == t]
        if (fact or style == "floco") and t not in hist:  # com histórico, os atributos ficam na versão a que pertencem
            for h in i["hierarquias"]:
                n = sub_dim(t, h)
                drop |= set(h["atributos"])
                fk(name, h["chave"], n, h["chave"])
        select = [f"s.{q(c)}" for c in cols if c not in drop]
        final = [c for c in cols if c not in drop]
        joins: list[str] = []
        if not fact and style == "estrela":  # traz para a dimensão os atributos das dimensões-mãe
            def pull(child: str, alias: str, via: str, seen: frozenset):
                for r in rels:
                    if r["filho"] != child or r["pai"] in seen or tabs[r["pai"]]["papel"] != "dimensão":
                        continue
                    al = f"p{len(joins) + 1}"
                    joins.append(f"LEFT JOIN staging.{q(r['pai'])} AS {al} ON {al}.{q(r['coluna_pai'])} = {alias}.{q(r['coluna'])}")
                    for c in tabs[r["pai"]]["colunas"]:
                        if c == r["coluna_pai"]:
                            continue
                        new = c if c not in final else f"{r['coluna']}_{c}"[:50]
                        if new not in final:
                            final.append(new)
                            select.append(f"{al}.{q(c)}" + (f" AS {q(new)}" if new != c else ""))
                    pull(r["pai"], al, r["coluna"], seen | {r["pai"]})
            pull(t, "s", "", frozenset({t}))
        n_join = 0
        for r in mine:
            if r["pai"] in hist and (fact or style == "floco"):  # liga à versão válida na data do facto
                n_join += 1
                al, sk = f"h{n_join}", f"sk_{r['coluna'].removeprefix('id_').removeprefix('cod_')}"[:50]
                when = (f"coalesce(CAST(s.{q(i['datas'][0])} AS DATE), DATE '9998-12-31')" if fact and i["datas"] else "DATE '9998-12-31'")
                joins.append(f"LEFT JOIN history.{q(r['pai'])} AS {al} ON {al}.{q(r['coluna_pai'])} = s.{q(r['coluna'])} "
                             f"AND {when} >= {al}.valido_de AND {when} < {al}.valido_ate")
                select.append(f"{al}.sk AS {q(sk)}")
                final.append(sk)
                fk(name, sk, names[r["pai"]], "sk")
                tests.append((f"warehouse.{name}", "nao_nulo", sk, {}, "aviso"))
            elif fact or style == "floco" or tabs[r["pai"]]["papel"] == "facto":
                fk(name, r["coluna"], names[r["pai"]], r["coluna_pai"], "erro" if not r["orfas"] else "aviso")
        if fact and calendar:
            for c in i["datas"]:
                col = c
                if "timestamp" in i["colunas"][c].lower():
                    col = f"{c}_dia"[:50]
                    if col not in final:
                        select.append(f"CAST(s.{q(c)} AS DATE) AS {q(col)}")
                        final.append(col)
                dates.append((t, c))
                fk(name, col, "dim_data", "data", "aviso")
        pk, origin = i["chave"], "staging"
        if t in hist:
            pk, origin = "sk", "history"
            select = ["s.sk", *select, "s.valido_de", "s.valido_ate", "s.atual", "s.na_origem"]
            final = ["sk", *final, "valido_de", "valido_ate", "atual", "na_origem"]
            tests.append((f"warehouse.{name}", "sql", "", {"sql": f"SELECT {q(i['chave'])} FROM {{{{tabela}}}} WHERE atual GROUP BY 1 HAVING count(*) > 1"}, "erro"))
        sql = "SELECT\n  " + ",\n  ".join(select) + f"\nFROM {origin}.{q(t)} AS s" + "".join("\n" + j for j in joins)
        models.append({"layer": "warehouse", "name": name, "sql": sql, "papel": i["papel"], "colunas": final, "chave": pk, "natural": i["chave"],
                       "description": (f"Factos de {_base(t)}: uma linha por " + (i["chave"] or "registo de origem") +
                                       (f". Medidas: {', '.join(i['medidas'])}" if i["medidas"] else "") if fact else f"Dimensão {_base(t)}" + (", com histórico: uma linha por versão" if t in hist else "")) + "."})
        out_cols[name] = final
        if pk:
            tests += [(f"warehouse.{name}", "unico", pk, {}, "erro"), (f"warehouse.{name}", "nao_nulo", pk, {}, "erro")]
    if dates:
        models.insert(0, _calendar(dates))
        tests += [("warehouse.dim_data", "unico", "data", {}, "erro"), ("warehouse.dim_data", "nao_nulo", "data", {}, "erro")]
    if wide:
        models += [_wide(names[t], models, tests) for t, i in tabs.items() if i["papel"] == "facto"]
    for m in models:
        sqlguard.check(m["sql"], ("staging", "history", "warehouse"))
    return {"modelos": models, "testes": tests, "historicos": {t: tabs[t]["chave"] for t in sorted(hist)}}


def _calendar(dates: list[tuple[str, str]]) -> dict:
    """Dimensão data, do primeiro ao último ano com dados. Mantém as datas de outras áreas já modeladas."""
    old = next((m for m in meta.models() if m["layer"] == "warehouse" and m["name"] == "dim_data"), None)
    pairs = list(dict.fromkeys(dates))
    for col, tab in _DATE_SRC.findall(old["sql"]) if old else []:
        if (tab, col) not in pairs and col in dict(db.columns("staging", tab)):
            pairs.append((tab, col))
    src = "\n    UNION ALL ".join(f"SELECT {db.q(c)} AS d FROM staging.{db.q(t)}" for t, c in pairs)
    sql = f"""WITH RECURSIVE origem AS (
    {src}
), limites AS (
  SELECT CAST(date_trunc('year', min(d)) AS DATE) AS inicio, CAST(date_trunc('year', max(d)) + INTERVAL '1 year' AS DATE) AS fim
  FROM origem
  WHERE d >= DATE '1950-01-01' AND d < DATE '2100-01-01'
), dias AS (
  SELECT inicio AS data FROM limites WHERE inicio IS NOT NULL
  UNION ALL
  SELECT CAST(data + INTERVAL '1 day' AS DATE) FROM dias WHERE data < (SELECT fim FROM limites) - INTERVAL '1 day'
)
SELECT data,
  CAST(extract(year FROM data) AS INTEGER) AS ano,
  CAST(extract(quarter FROM data) AS INTEGER) AS trimestre,
  CAST(extract(month FROM data) AS INTEGER) AS mes,
  CASE CAST(extract(month FROM data) AS INTEGER) WHEN 1 THEN 'Janeiro' WHEN 2 THEN 'Fevereiro' WHEN 3 THEN 'Março' WHEN 4 THEN 'Abril'
    WHEN 5 THEN 'Maio' WHEN 6 THEN 'Junho' WHEN 7 THEN 'Julho' WHEN 8 THEN 'Agosto' WHEN 9 THEN 'Setembro' WHEN 10 THEN 'Outubro'
    WHEN 11 THEN 'Novembro' ELSE 'Dezembro' END AS nome_mes,
  CAST(date_trunc('month', data) AS DATE) AS inicio_mes,
  CAST(extract(isodow FROM data) AS INTEGER) AS dia_semana,
  extract(isodow FROM data) >= 6 AS fim_de_semana
FROM dias"""
    return {"layer": "warehouse", "name": "dim_data", "sql": sql, "papel": "dimensão", "chave": "data", "description": "Calendário: um dia por linha.",
            "colunas": ["data", "ano", "trimestre", "mes", "nome_mes", "inicio_mes", "dia_semana", "fim_de_semana"]}


def _wide(fact: str, models: list[dict], tests: list[tuple]) -> dict:
    """Tabela larga (one big table) em marts: o facto com os atributos de todas as dimensões ligadas."""
    by = {m["name"]: m for m in models}
    final, select, joins = list(by[fact]["colunas"]), [f"f.{db.q(c)}" for c in by[fact]["colunas"]], []

    def walk(child: str, alias: str, prefix: str, seen: frozenset):
        for tgt, kind, col, p, _ in tests:
            if kind != "relacao" or tgt != f"warehouse.{child}":
                continue
            parent = p["tabela"].split(".")[1]
            if parent in seen or parent not in by or by[parent]["papel"] == "facto":
                continue
            al = f"d{len(joins) + 1}"
            joins.append(f"LEFT JOIN warehouse.{db.q(parent)} AS {al} ON {al}.{db.q(p['coluna'])} = {alias}.{db.q(col)}")
            for c in by[parent]["colunas"]:
                if c == p["coluna"] or c in ("sk", "valido_de", "valido_ate", "atual", "na_origem") or c.startswith("sk_"):
                    continue
                new = c if c not in final else f"{prefix or parent.removeprefix('dim_')}_{c}"[:50]
                if parent == "dim_data":
                    new = f"{col}_{c}"[:50]
                if new not in final:
                    final.append(new)
                    select.append(f"{al}.{db.q(c)} AS {db.q(new)}")
            walk(parent, al, parent.removeprefix("dim_"), seen | {parent})
    walk(fact, "f", "", frozenset({fact}))
    return {"layer": "marts", "name": _name("obt", fact.removeprefix("fct_")), "papel": "tabela larga", "chave": "", "colunas": final,
            "description": f"Tabela larga de {fact}, com os atributos das dimensões, pronta para dashboards.",
            "sql": "SELECT\n  " + ",\n  ".join(select) + f"\nFROM warehouse.{db.q(fact)} AS f\n" + "\n".join(joins)}


def compare(a: dict) -> pd.DataFrame:
    """Compara os dois estilos com medidas calculadas sobre esta proposta."""
    rows = []
    for s in STYLES:
        g = generate(a, s, calendar=False)
        rel: dict[str, list[str]] = {}
        for tgt, kind, _, p, _ in g["testes"]:
            if kind == "relacao":
                rel.setdefault(tgt.split(".")[1], []).append(p["tabela"].split(".")[1])

        def joins(n, seen=()):
            return sum(1 + joins(x, (*seen, n)) for x in rel.get(n, []) if x not in seen)
        facts = [m["name"] for m in g["modelos"] if m["papel"] == "facto"]
        rows.append({"Estilo": STYLES[s], "Tabelas": len(g["modelos"]), "Junções para ver tudo (máx.)": max([joins(f) for f in facts] or [0]),
                     "Colunas em dimensões": sum(len(m["colunas"]) for m in g["modelos"] if m["papel"] != "facto")})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- aplicação
def conflicts(plan: dict) -> list[str]:
    """Modelos existentes, escritos por outra via, que seriam substituídos (o histórico permite repor)."""
    cur = {(m["layer"], m["name"]): m for m in meta.models()}
    out = []
    for m in plan["modelos"]:
        k = (m["layer"], m["name"])
        if k in cur and cur[k]["sql"] != m["sql"].strip() and meta.model_versions(*k)[0]["author"] != AUTHOR:
            out.append(".".join(k))
    return out


def apply(plan: dict, tables: list[str]) -> dict:
    """Grava modelos e testes. Retira os que este assistente criou antes para as mesmas tabelas e já não fazem parte."""
    cur = {(m["layer"], m["name"]): m for m in meta.models()}
    new = {(m["layer"], m["name"]) for m in plan["modelos"]}
    made = {k for k in cur if (meta.model_versions(*k) or [{"author": ""}])[0]["author"] == AUTHOR}
    deps = {k: {d.replace("history.", "staging.") for d in sqlguard.dependencies(m["sql"])} for k, m in cur.items()}
    scope = {f"staging.{t}" for t in tables}
    stale = {k for k in made - new if k[1] != "dim_data" and any(d.startswith("staging.") for d in deps[k])
             and {d for d in deps[k] if d.startswith("staging.")} <= scope}
    stale |= {k for k in made - new if k[0] == "marts" and k[1].startswith("obt_") and f"warehouse.fct_{k[1][4:]}" in deps[k]
              and (("warehouse", f"fct_{k[1][4:]}") in new | stale)}
    changed = True
    while changed:  # não retirar o que outro modelo ativo ainda usa
        blocked = {k for k in stale if any(".".join(k) in d for m, d in deps.items() if m not in stale and m not in new)}
        changed = bool(blocked)
        stale -= blocked
    targets = {".".join(k) for k in new}
    wanted = {(t, k, c, str(p)) for t, k, c, p, _ in plan["testes"]}
    naturals = {f"{m['layer']}.{m['name']}": m.get("natural") for m in plan["modelos"]}
    for t in meta.tests():
        gone = t["target"] in {".".join(k) for k in stale}
        # testes de chave criados por um desenho anterior (ex.: a chave natural deixa de ser única quando há histórico)
        col = t["column_name"] or ""
        is_key = (t["kind"] in ("unico", "nao_nulo") and (col == naturals.get(t["target"]) or col == "sk" or col.startswith("sk_"))) or \
            (t["kind"] == "sql" and "WHERE atual GROUP BY 1" in t["params"].get("sql", ""))
        old_rel = (t["kind"] == "relacao" or is_key) and t["target"] in targets and tuple(t["target"].split(".")) in made and \
            (t["target"], t["kind"], t["column_name"], str(t["params"])) not in wanted
        if gone or old_rel:
            meta.delete_test(t["id"])
    for k in stale:
        meta.delete_model(*k)
        with db.tx() as c:
            drop_foreign_keys(c, *k)
            c.exec(f"DROP TABLE IF EXISTS {db.fq(*k)}")
    cfg = meta.histories()
    for t in tables:
        if t in plan.get("historicos", {}):
            if cfg.get(t, {}).get("chave") != plan["historicos"][t]:
                meta.save_history(t, plan["historicos"][t])
        elif t in cfg:
            meta.delete_history(t)
    n = 0
    for m in plan["modelos"]:
        old = cur.get((m["layer"], m["name"]))
        if not old or old["sql"] != m["sql"].strip() or not old["active"]:
            meta.save_model(m["layer"], m["name"], m["sql"], m["description"], author=AUTHOR)
            n += 1
    for t in plan["testes"]:
        meta.save_test(t[0], t[1], t[2], t[3], t[4])
    return {"gravados": n, "retirados": [".".join(k) for k in sorted(stale)], "testes": len(plan["testes"])}


# ----------------------------------------------------------------------------- chaves físicas (PostgreSQL)
def drop_foreign_keys(c: db.Conn, schema: str, table: str) -> None:
    """Remove as chaves estrangeiras que apontam para a tabela, para a poder substituir."""
    if not c.pg:
        return
    for s, t, n in c.rows("SELECT ns.nspname, r.relname, x.conname FROM pg_constraint x JOIN pg_class r ON r.oid = x.conrelid "
                          "JOIN pg_namespace ns ON ns.oid = r.relnamespace JOIN pg_class p ON p.oid = x.confrelid "
                          "JOIN pg_namespace pn ON pn.oid = p.relnamespace WHERE x.contype = 'f' AND pn.nspname = ? AND p.relname = ?", (schema, table)):
        c.exec(f"ALTER TABLE {db.q(s)}.{db.q(t)} DROP CONSTRAINT {db.q(n)}")


def keys() -> tuple[dict[str, list[str]], list[dict]]:
    """Chaves primárias e estrangeiras lógicas, deduzidas dos testes ativos de severidade «erro» (PK) e «relação» (FK)."""
    tests = [t for t in meta.tests() if t["active"] and not t["target"].startswith("raw.")]
    fks = [{"filho": t["target"], "coluna": t["column_name"], "pai": t["params"]["tabela"], "coluna_pai": t["params"]["coluna"], "severidade": t["severity"]}
           for t in tests if t["kind"] == "relacao" and not t["params"]["tabela"].startswith("raw.")]
    refd = {(f["pai"], f["coluna_pai"]) for f in fks}
    pk: dict[str, list[str]] = {}
    for t in tests:
        if t["kind"] == "unico" and t["severity"] == "erro":
            cols = [x.strip() for x in t["column_name"].split(",")]
            if t["target"] not in pk or (len(cols) == 1 and (t["target"], cols[0]) in refd):
                pk[t["target"]] = cols
    for f in fks:  # uma tabela referida tem de ter chave: na falta de teste, assume-se a coluna usada na relação
        pk.setdefault(f["pai"], [f["coluna_pai"]])
    return pk, fks


def _cname(kind: str, *parts: str) -> str:
    import hashlib

    s = "_".join((kind, *parts))
    return s if len(s) <= 60 else s[:50] + "_" + hashlib.sha1(s.encode()).hexdigest()[:8]


def apply_constraints() -> tuple[int, list[str]]:
    """Cria PK e FK reais, para o pgAdmin e outras ferramentas verem o modelo. Devolve (nº de chaves, problemas)."""
    if not db.is_pg():
        return 0, []
    pk, fks = keys()
    jobs = []
    for target, cols in pk.items():
        s, t = target.split(".")
        jobs.append((s, t, _cname("pk", t), f"PRIMARY KEY ({', '.join(map(db.q, cols))})", f"{target} ({', '.join(cols)})"))
    for f in fks:
        s, t = f["filho"].split(".")
        ps, pt = f["pai"].split(".")
        jobs.append((s, t, _cname("fk", t, f["coluna"]), f"FOREIGN KEY ({db.q(f['coluna'])}) REFERENCES {db.fq(ps, pt)} ({db.q(f['coluna_pai'])})",
                     f"{f['filho']}.{f['coluna']} → {f['pai']}"))
    n, bad = 0, []
    for s, t, name, body, desc in jobs:
        try:
            with db.tx() as c:
                if not db.table_exists(s, t, c):
                    continue
                kind = "p" if body.startswith("PRIMARY") else "f"
                old = c.rows("SELECT x.conname FROM pg_constraint x JOIN pg_class r ON r.oid = x.conrelid JOIN pg_namespace ns ON ns.oid = r.relnamespace "
                             "WHERE ns.nspname = ? AND r.relname = ? AND x.contype = ? AND (x.contype = 'p' OR x.conname = ?)", (s, t, kind, name))
                if not old:
                    c.exec(f"ALTER TABLE {db.fq(s, t)} ADD CONSTRAINT {db.q(name)} {body}")
            n += 1
        except Exception as exc:  # noqa: BLE001 — ex.: valores sem par; a tabela continua publicada
            bad.append(f"{desc}: {str(exc).splitlines()[0][:160]}")
    return n, bad
