"""Testes de qualidade (contratos de dados), executados antes de publicar cada tabela."""
from __future__ import annotations

from . import db, sqlguard
from .config import LAYERS

KINDS = {
    "nao_nulo": "Sem valores vazios", "unico": "Valores únicos", "valores_aceites": "Só valores de uma lista",
    "intervalo": "Entre mínimo e máximo", "min_linhas": "Número mínimo de linhas", "relacao": "Existe noutra tabela",
    "atualidade": "Dados recentes", "sql": "SQL personalizado (cada linha devolvida é uma falha)",
}
NEEDS_COL = {"nao_nulo", "unico", "valores_aceites", "intervalo", "relacao", "atualidade"}


def _split(target: str) -> tuple[str, str]:
    schema, _, table = target.partition(".")
    if schema not in LAYERS:
        raise ValueError(f"Tabela inválida: {target}")
    return schema, db.ident(table)


def validate(target: str, kind: str, column: str, params: dict, severity: str) -> None:
    _split(target)
    if kind not in KINDS:
        raise ValueError(f"Tipo de teste desconhecido: {kind}")
    if severity not in ("erro", "aviso"):
        raise ValueError("A severidade é «erro» (bloqueia a publicação) ou «aviso».")
    if kind in NEEDS_COL and not column:
        raise ValueError("Indique a coluna a testar.")
    if kind == "valores_aceites" and not params.get("valores"):
        raise ValueError("Indique os valores aceites.")
    if kind == "intervalo" and params.get("min") is None and params.get("max") is None:
        raise ValueError("Indique o mínimo ou o máximo.")
    if kind == "relacao":
        _split(params.get("tabela", ""))
        if not params.get("coluna"):
            raise ValueError("Indique a coluna da tabela relacionada.")
    if kind == "sql":
        if "{{tabela}}" not in params.get("sql", ""):
            raise ValueError("Use {{tabela}} no SQL para referir a tabela testada.")
        sqlguard.check(params["sql"].replace("{{tabela}}", target), LAYERS)


def run_test(c: db.Conn, t: dict, table: str | None = None) -> tuple[int, str]:
    """Devolve (nº de falhas, detalhe). `table` permite testar a versão temporária antes de a publicar."""
    schema, name = _split(t["target"])
    fq = db.fq(schema, table or name)
    p, k = t["params"], t["kind"]
    cols = [x.strip() for x in (t["column_name"] or "").split(",") if x.strip()]
    col = db.q(cols[0]) if cols else ""
    if k == "nao_nulo":
        return int(c.one(f"SELECT count(*) FROM {fq} WHERE " + " OR ".join(f"{db.q(x)} IS NULL" for x in cols))), ""
    if k == "unico":
        cs = ", ".join(db.q(x) for x in cols)
        return int(c.one(f"SELECT coalesce(sum(n - 1), 0) FROM (SELECT count(*) AS n FROM {fq} WHERE {col} IS NOT NULL "
                         f"GROUP BY {cs} HAVING count(*) > 1) d")), "linhas repetidas"
    if k == "valores_aceites":
        vals = [str(v) for v in p["valores"]]
        cond = f"{col} IS NOT NULL AND CAST({col} AS VARCHAR) NOT IN ({', '.join('?' * len(vals))})"
        n = int(c.one(f"SELECT count(*) FROM {fq} WHERE {cond}", vals))
        ex = c.rows(f"SELECT DISTINCT CAST({col} AS VARCHAR) FROM {fq} WHERE {cond} LIMIT 3", vals) if n else []
        return n, ", ".join(r[0] for r in ex)
    if k == "intervalo":
        cond, args = [], []
        for key, op in (("min", "<"), ("max", ">")):
            if p.get(key) is not None:
                cond.append(f"{col} {op} ?")
                args.append(float(p[key]))
        return int(c.one(f"SELECT count(*) FROM {fq} WHERE {' OR '.join(cond)}", args)), f"{p.get('min', '−∞')} a {p.get('max', '∞')}"
    if k == "min_linhas":
        n = int(c.one(f"SELECT count(*) FROM {fq}"))
        need = int(p.get("min", 1))
        return max(0, need - n), f"{n} linhas (mínimo {need})"
    if k == "relacao":
        rs, rt = _split(p["tabela"])
        return int(c.one(f"SELECT count(*) FROM {fq} a WHERE a.{col} IS NOT NULL AND NOT EXISTS "
                         f"(SELECT 1 FROM {db.fq(rs, rt)} b WHERE b.{db.q(p['coluna'])} = a.{col})")), f"sem par em {p['tabela']}"
    if k == "atualidade":
        import pandas as pd

        from .meta import now

        last = c.one(f"SELECT max({col}) FROM {fq}")
        if last is None:
            return 1, "sem datas"
        age = (pd.Timestamp(now()) - pd.Timestamp(last)).total_seconds() / 3600
        return int(age > float(p.get("horas", 48))), f"último registo há {age:.0f} h"
    if k == "sql":
        sql = p["sql"].replace("{{tabela}}", f"{schema}.{table or name}")
        tree = sqlguard.check(sql, LAYERS)
        return int(c.one(f"SELECT count(*) FROM ({sqlguard.render(tree)}) x")), ""
    raise ValueError(k)
