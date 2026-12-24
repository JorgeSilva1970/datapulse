"""Validação de SQL por análise sintática (não por palavras-chave).

Só passa uma única instrução SELECT, sobre esquemas autorizados e com funções de uma lista permitida.
Usado no agente IA, no laboratório SQL e nos modelos.
"""
from __future__ import annotations

import sqlglot
from sqlglot import exp

from . import db


class UnsafeSQL(ValueError):
    pass


# funções que o sqlglot não conhece como nativas, mas que são inofensivas
_ALLOWED_ANON = {"age", "to_char", "to_date", "to_number", "initcap", "btrim", "ltrim", "rtrim", "make_date", "isfinite",
                 "cume_dist", "regexp_count", "width_bucket", "cbrt", "degrees", "radians", "justify_days", "log10", "percent_rank",
                 "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "sind", "cosd", "mod", "div", "trunc", "ntile"}
_FORBIDDEN = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter, exp.Command, exp.Copy,
              exp.Into, exp.Lock, exp.Set, exp.Pragma, exp.Attach, exp.Detach, exp.Use, exp.Transaction, exp.TruncateTable)


def parse(sql: str) -> exp.Expression:
    try:
        stmts = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.SqlglotError as exc:
        raise UnsafeSQL(f"SQL inválido: {str(exc).splitlines()[0][:300]}") from exc
    if len(stmts) != 1:
        raise UnsafeSQL("Escreva exatamente uma instrução SELECT.")
    return stmts[0]


def check(sql: str, schemas: tuple[str, ...] = ("marts",)) -> exp.Expression:
    tree = parse(sql)
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise UnsafeSQL("Só são permitidas consultas SELECT.")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN):
            raise UnsafeSQL(f"Operação não permitida: {type(node).__name__}.")
        if isinstance(node, exp.Anonymous) and str(node.name).lower() not in _ALLOWED_ANON:
            raise UnsafeSQL(f"Função não permitida: {node.name}.")
        if type(node).__name__ in ("ReadCSV", "ReadParquet", "CurrentUser", "SessionUser"):
            raise UnsafeSQL("Função não permitida.")
        if isinstance(node, exp.Dot) and isinstance(node.expression, (exp.Func, exp.Anonymous)):
            raise UnsafeSQL("Não use funções com esquema.")
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):
            if isinstance(t.this, (exp.GenerateSeries, exp.ExplodingGenerateSeries, exp.GenerateDateArray)):
                continue
            raise UnsafeSQL("Funções de tabela não são permitidas.")
        if t.catalog:
            raise UnsafeSQL("Não indique a base de dados no nome da tabela.")
        if not t.db:
            if _cte_visible(t):
                continue
            raise UnsafeSQL(f"Indique o esquema da tabela {t.name!r} (ex.: {schemas[-1]}.{t.name}).")
        if t.db.lower() not in schemas:
            raise UnsafeSQL(f"Sem acesso ao esquema {t.db!r}. Permitidos: {', '.join(schemas)}.")
    return tree


def _cte_visible(t: exp.Table) -> bool:
    """A tabela sem esquema refere uma CTE definida numa cláusula WITH que a envolve?"""
    node = t.parent
    while node is not None:
        w = node.args.get("with_") or node.args.get("with")
        if w is not None and any(c.alias.lower() == t.name.lower() for c in w.expressions):
            return True
        node = node.parent
    return False


def dependencies(sql: str) -> list[str]:
    """Tabelas `esquema.tabela` usadas pela consulta (constrói o grafo do pipeline)."""
    return sorted({f"{t.db.lower()}.{t.name.lower()}" for t in parse(sql).find_all(exp.Table) if t.db})


def render(tree: exp.Expression) -> str:
    return tree.sql(dialect="postgres" if db.is_pg() else "duckdb")


def run(sql: str, schemas: tuple[str, ...] = ("marts",), limit: int = 1000):
    """Valida e executa em modo só de leitura."""
    return db.query_readonly(render(check(sql, schemas)), limit=limit)
