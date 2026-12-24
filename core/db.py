"""Acesso à base de dados: PostgreSQL (Render) ou DuckDB (desenvolvimento local, sem instalar nada).

O resto da aplicação usa apenas esta interface. O SQL escrito pelo utilizador é sempre dialeto PostgreSQL;
em modo local é traduzido automaticamente para DuckDB.
Esquemas: raw → staging → warehouse → marts, mais `quarantine` (linhas rejeitadas) e `meta` (metadados).
"""
from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from typing import Any, Iterator

import pandas as pd

from . import config

SCHEMAS = (*config.LAYERS, "quarantine", "history", "meta")
IDENT = re.compile(r"^(wap__)?[a-z_][a-z0-9_]{0,49}$")

_lock = threading.RLock()
_pool = None
_duck = None
_ready = False


def is_pg() -> bool:
    return bool(config.DATABASE_URL)


def kind() -> str:
    return "PostgreSQL" if is_pg() else "DuckDB (local)"


def ident(name: str) -> str:
    """Valida um identificador antes de o usar em SQL (evita injeção)."""
    if not IDENT.match(name or ""):
        raise ValueError(f"Nome inválido: {name!r}. Use minúsculas, algarismos e _ (máx. 50 caracteres).")
    return name


def q(col: str) -> str:
    return '"' + str(col).replace('"', '""') + '"'


def fq(schema: str, table: str) -> str:
    if schema not in SCHEMAS:
        raise ValueError(f"Esquema inválido: {schema}")
    return f"{schema}.{q(ident(table))}"


class Conn:
    """Ligação dentro de uma transação. Parâmetros com `?` nos dois motores."""

    def __init__(self, raw: Any, pg: bool):
        self.raw, self.pg = raw, pg

    def _run(self, sql: str, params=()):
        if self.pg:
            if params:
                sql = sql.replace("%", "%%").replace("?", "%s")
                return self.raw.execute(sql, tuple(params))
            return self.raw.execute(sql)
        return self.raw.execute(sql, list(params)) if params else self.raw.execute(sql)

    def exec(self, sql: str, params=()) -> None:
        self._run(sql, params)

    def rows(self, sql: str, params=()) -> list[tuple]:
        return self._run(sql, params).fetchall()

    def one(self, sql: str, params=()):
        r = self._run(sql, params).fetchone()
        return r[0] if r else None

    def df(self, sql: str, params=(), limit: int | None = None) -> pd.DataFrame:
        cur = self._run(sql, params)
        rows = cur.fetchmany(limit) if limit else cur.fetchall()
        cols = [d[0] for d in (cur.description or [])]
        out = pd.DataFrame(rows, columns=cols)
        for c in out.columns:  # Decimal → float, para gráficos e cálculos
            s = out[c]
            if s.dtype == object:
                first = next((v for v in s if v is not None), None)
                if type(first).__name__ == "Decimal":
                    out[c] = pd.to_numeric(s)
        return out


def _get_pool():
    global _pool
    if _pool is None:
        with _lock:
            if _pool is None:
                import atexit

                from psycopg_pool import ConnectionPool

                _pool = ConnectionPool(config.DATABASE_URL, min_size=1, max_size=5, timeout=20, open=True,
                                       check=ConnectionPool.check_connection)
                atexit.register(_pool.close)
    return _pool


def _get_duck():
    global _duck
    if _duck is None:
        with _lock:
            if _duck is None:
                import duckdb

                # sem acesso a ficheiros/rede a partir do SQL
                _duck = duckdb.connect(config.DUCKDB_PATH, config={"enable_external_access": "false"})
    return _duck


@contextmanager
def tx() -> Iterator[Conn]:
    """Transação: confirma no fim, desfaz se houver erro."""
    init()
    with _raw_tx() as c:
        yield c


@contextmanager
def _raw_tx() -> Iterator[Conn]:
    if is_pg():
        with _get_pool().connection() as con:
            yield Conn(con, True)
    else:
        with _lock:  # DuckDB: um escritor de cada vez
            cur = _get_duck().cursor()
            try:
                cur.execute("BEGIN")
                yield Conn(cur, False)
                cur.execute("COMMIT")
            except BaseException:
                try:
                    cur.execute("ROLLBACK")
                except Exception:  # noqa: BLE001 — a transação pode já estar terminada
                    pass
                raise
            finally:
                cur.close()


def query_readonly(sql: str, limit: int = 1000) -> pd.DataFrame:
    """Executa SQL já validado por sqlguard, em transação só de leitura e com tempo máximo."""
    init()
    ms = config.SQL_TIMEOUT_S * 1000
    if is_pg():
        if config.DATABASE_URL_RO:
            import psycopg

            with psycopg.connect(config.DATABASE_URL_RO, connect_timeout=10) as con:
                con.execute("SET TRANSACTION READ ONLY")
                con.execute(f"SET LOCAL statement_timeout = {ms}")
                return Conn(con, True).df(sql, limit=limit)
        with _raw_tx() as c:
            c.exec("SET TRANSACTION READ ONLY")
            c.exec(f"SET LOCAL statement_timeout = {ms}")
            return c.df(sql, limit=limit)
    with _raw_tx() as c:
        timer = threading.Timer(config.SQL_TIMEOUT_S, c.raw.interrupt)
        timer.start()
        try:
            return c.df(sql, limit=limit)
        finally:
            timer.cancel()


# ----------------------------------------------------------------------------- estrutura
def tables(schema: str | None = None) -> pd.DataFrame:
    sql = ("SELECT table_schema AS esquema, table_name AS tabela FROM information_schema.tables "
           "WHERE table_schema IN ('raw','staging','warehouse','marts','quarantine','history') AND table_name NOT LIKE 'wap~_~_%' ESCAPE '~'")
    with tx() as c:
        df = c.df(sql + (" AND table_schema = ?" if schema else "") + " ORDER BY 1, 2", (schema,) if schema else ())
    return df


def table_exists(schema: str, table: str, c: Conn | None = None) -> bool:
    sql = "SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?"
    if c:
        return bool(c.one(sql, (schema, table)))
    with tx() as c2:
        return bool(c2.one(sql, (schema, table)))


def columns(schema: str, table: str, c: Conn | None = None) -> list[tuple[str, str]]:
    sql = ("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = ? AND table_name = ? "
           "ORDER BY ordinal_position")
    if c:
        return [(r[0], r[1]) for r in c.rows(sql, (schema, table))]
    with tx() as c2:
        return [(r[0], r[1]) for r in c2.rows(sql, (schema, table))]


def count(schema: str, table: str) -> int:
    with tx() as c:
        return int(c.one(f"SELECT count(*) FROM {fq(schema, table)}") or 0)


def read(schema: str, table: str, limit: int | None = None) -> pd.DataFrame:
    with tx() as c:
        return c.df(f"SELECT * FROM {fq(schema, table)}" + (f" LIMIT {int(limit)}" if limit else ""))


def drop(schema: str, table: str) -> None:
    from .modeling import drop_foreign_keys

    with tx() as c:
        drop_foreign_keys(c, schema, table)
        c.exec(f"DROP TABLE IF EXISTS {fq(schema, table)}")


# ----------------------------------------------------------------------------- escrita
def sql_type(s: pd.Series) -> str:
    t = s.dtype
    if pd.api.types.is_bool_dtype(t):
        return "BOOLEAN"
    if pd.api.types.is_integer_dtype(t):
        return "BIGINT"
    if pd.api.types.is_float_dtype(t):
        return "DOUBLE PRECISION"
    if pd.api.types.is_datetime64_any_dtype(t):
        d = s.dropna()
        return "DATE" if len(d) and (d == d.dt.normalize()).all() else "TIMESTAMP"
    return "TEXT"


def _pyval(v):
    if v is None or v is pd.NaT or (not isinstance(v, (list, dict, str)) and pd.isna(v)):
        return None
    if isinstance(v, pd.Timestamp):
        return v.to_pydatetime()
    if isinstance(v, str):
        return v.replace("\x00", "")  # o PostgreSQL não aceita NUL
    return v.item() if hasattr(v, "item") else v


def create_from_df(c: Conn, schema: str, table: str, df: pd.DataFrame) -> int:
    """Cria (substituindo) uma tabela com os tipos do DataFrame."""
    types = {col: sql_type(df[col]) for col in df.columns}
    c.exec(f"DROP TABLE IF EXISTS {fq(schema, table)}")
    c.exec(f"CREATE TABLE {fq(schema, table)} (" + ", ".join(f"{q(k)} {t}" for k, t in types.items()) + ")")
    return insert_df(c, schema, table, df)


def insert_df(c: Conn, schema: str, table: str, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    cols = ", ".join(q(x) for x in df.columns)
    if c.pg:  # COPY: ordens de grandeza mais rápido do que INSERT
        types = dict(columns(schema, table, c))
        with c.raw.cursor().copy(f"COPY {fq(schema, table)} ({cols}) FROM STDIN") as cp:
            dates = [types.get(x) == "date" for x in df.columns]
            for row in df.itertuples(index=False, name=None):
                vals = [_pyval(v) for v in row]
                cp.write_row([v.date() if d and v is not None else v for v, d in zip(vals, dates)])
    else:
        import pyarrow as pa

        types = dict(columns(schema, table, c))
        data = {}
        for i, col in enumerate(df.columns):
            vals = [_pyval(v) for v in df.iloc[:, i]]
            data[col] = pa.array(vals, type=pa.string()) if types.get(col) == "VARCHAR" else pa.array(vals)
        c.raw.register("_dp_in", pa.table(data))
        try:
            sel = ", ".join(f"CAST({q(x)} AS {types[x]})" for x in df.columns)
            c.exec(f"INSERT INTO {fq(schema, table)} ({cols}) SELECT {sel} FROM _dp_in")
        finally:
            c.raw.unregister("_dp_in")
    return len(df)


# ----------------------------------------------------------------------------- inicialização
def init() -> None:
    global _ready
    if _ready:
        return
    with _lock:
        if _ready:
            return
        from .meta import DDL

        with _raw_tx() as c:
            if c.pg:  # evita corrida entre a web e o cron no primeiro arranque
                c.exec("SELECT pg_advisory_xact_lock(727401)")
            for s in SCHEMAS:
                c.exec(f"CREATE SCHEMA IF NOT EXISTS {s}")
            for stmt in DDL:
                c.exec(stmt)
        _ready = True


_run_lock = threading.Lock()


@contextmanager
def pipeline_lock() -> Iterator[bool]:
    """Garante uma só execução do pipeline de cada vez (também entre a web e o cron)."""
    if not _run_lock.acquire(blocking=False):
        yield False
        return
    try:
        if not is_pg():
            yield True
            return
        import psycopg

        with psycopg.connect(config.DATABASE_URL, autocommit=True) as con:
            ok = con.execute("SELECT pg_try_advisory_lock(727402)").fetchone()[0]
            yield bool(ok)   # o lock liberta-se ao fechar a ligação
    finally:
        _run_lock.release()
