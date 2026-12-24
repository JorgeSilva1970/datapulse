"""Metadados do projeto: origens, receitas de limpeza, modelos, testes, execuções, gráficos e auditoria."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from . import db

DDL = [
    """CREATE TABLE IF NOT EXISTS meta.sources (name TEXT PRIMARY KEY, kind TEXT, config TEXT, secret TEXT, mode TEXT,
       keys TEXT, watermark_col TEXT, watermark_val TEXT, scheduled BOOLEAN, description TEXT, updated_at TIMESTAMP)""",
    "CREATE TABLE IF NOT EXISTS meta.recipes (table_name TEXT PRIMARY KEY, config TEXT, updated_at TIMESTAMP)",
    """CREATE TABLE IF NOT EXISTS meta.models (layer TEXT, name TEXT, sql TEXT, description TEXT, version INTEGER,
       active BOOLEAN, updated_at TIMESTAMP, PRIMARY KEY (layer, name))""",
    """CREATE TABLE IF NOT EXISTS meta.model_versions (layer TEXT, name TEXT, version INTEGER, sql TEXT, author TEXT,
       saved_at TIMESTAMP)""",
    """CREATE TABLE IF NOT EXISTS meta.tests (id TEXT PRIMARY KEY, target TEXT, kind TEXT, column_name TEXT, params TEXT,
       severity TEXT, active BOOLEAN)""",
    """CREATE TABLE IF NOT EXISTS meta.runs (id TEXT PRIMARY KEY, started_at TIMESTAMP, finished_at TIMESTAMP,
       trigger_kind TEXT, status TEXT, summary TEXT)""",
    """CREATE TABLE IF NOT EXISTS meta.run_steps (run_id TEXT, seq INTEGER, node TEXT, status TEXT, n_rows BIGINT,
       seconds DOUBLE PRECISION, message TEXT)""",
    """CREATE TABLE IF NOT EXISTS meta.test_results (run_id TEXT, ts TIMESTAMP, target TEXT, kind TEXT, column_name TEXT,
       status TEXT, failures BIGINT, severity TEXT, detail TEXT)""",
    """CREATE TABLE IF NOT EXISTS meta.batches (id TEXT PRIMARY KEY, source TEXT, file_hash TEXT, n_rows BIGINT,
       ts TIMESTAMP, note TEXT)""",
    "CREATE TABLE IF NOT EXISTS meta.charts (id TEXT PRIMARY KEY, title TEXT, config TEXT, created_at TIMESTAMP)",
    "CREATE TABLE IF NOT EXISTS meta.histories (table_name TEXT PRIMARY KEY, key_column TEXT, columns TEXT, updated_at TIMESTAMP)",
    "CREATE TABLE IF NOT EXISTS meta.settings (name TEXT PRIMARY KEY, val TEXT)",
    "CREATE TABLE IF NOT EXISTS meta.agent_log (ts TIMESTAMP, question TEXT, tool TEXT, detail TEXT, n_rows BIGINT)",
]


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _recs(sql: str, params=()) -> list[dict]:
    with db.tx() as c:
        df = c.df(sql, params)
    return [{k: (None if not isinstance(v, (list, dict)) and pd.isna(v) else v) for k, v in r.items()}
            for r in df.to_dict("records")]


def _replace(table: str, keys: dict, row: dict) -> None:
    allv = {**keys, **row}
    with db.tx() as c:
        c.exec(f"DELETE FROM meta.{table} WHERE " + " AND ".join(f"{k} = ?" for k in keys), tuple(keys.values()))
        c.exec(f"INSERT INTO meta.{table} ({', '.join(allv)}) VALUES ({', '.join('?' * len(allv))})", tuple(allv.values()))


# --- origens
def sources() -> list[dict]:
    out = _recs("SELECT * FROM meta.sources ORDER BY name")
    for s in out:
        s["config"], s["keys"] = json.loads(s["config"] or "{}"), json.loads(s["keys"] or "[]")
    return out


def source(name: str) -> dict | None:
    return next((s for s in sources() if s["name"] == name), None)


def save_source(name: str, kind: str, config: dict, *, secret: str | None = None, mode: str = "replace",
                keys: list[str] | None = None, watermark_col: str = "", watermark_val: str | None = None,
                scheduled: bool = False, description: str = "") -> None:
    db.ident(name)
    _replace("sources", {"name": name}, dict(
        kind=kind, config=json.dumps(config, ensure_ascii=False), secret=secret, mode=mode, keys=json.dumps(keys or []),
        watermark_col=watermark_col or "", watermark_val=watermark_val, scheduled=scheduled, description=description,
        updated_at=now()))


def delete_source(name: str) -> None:
    with db.tx() as c:
        c.exec("DELETE FROM meta.sources WHERE name = ?", (name,))


# --- receitas de limpeza
def recipes() -> dict[str, dict]:
    return {r["table_name"]: json.loads(r["config"]) for r in _recs("SELECT * FROM meta.recipes ORDER BY table_name")}


def save_recipe(table: str, cfg: dict) -> None:
    _replace("recipes", {"table_name": db.ident(table)}, dict(config=json.dumps(cfg, ensure_ascii=False), updated_at=now()))


# --- histórico (SCD tipo 2) e definições
def histories() -> dict[str, dict]:
    return {r["table_name"]: {"chave": r["key_column"], "colunas": json.loads(r["columns"] or "[]")} for r in _recs("SELECT * FROM meta.histories ORDER BY table_name")}


def save_history(table: str, key: str, columns: list[str] | None = None) -> None:
    """columns vazio = todas as colunas criam versões; as não indicadas são corrigidas em todas as versões."""
    _replace("histories", {"table_name": db.ident(table)}, dict(key_column=key, columns=json.dumps(columns or []), updated_at=now()))


def delete_history(table: str) -> None:
    """Deixa de atualizar o histórico; as versões já guardadas mantêm-se em history."""
    with db.tx() as c:
        c.exec("DELETE FROM meta.histories WHERE table_name = ?", (table,))


def setting(name: str) -> str:
    r = _recs("SELECT val FROM meta.settings WHERE name = ?", (name,))
    return (r[0]["val"] or "") if r else ""


def save_setting(name: str, val: str) -> None:
    _replace("settings", {"name": name}, {"val": val})


# --- modelos
def models(only_active: bool = False) -> list[dict]:
    return [m for m in _recs("SELECT * FROM meta.models ORDER BY layer DESC, name") if m["active"] or not only_active]


def save_model(layer: str, name: str, sql: str, description: str = "", active: bool = True, author: str = "utilizador") -> int:
    if layer not in ("warehouse", "marts"):
        raise ValueError("Os modelos pertencem a warehouse ou marts.")
    db.ident(name)
    v = (_recs("SELECT max(version) AS v FROM meta.model_versions WHERE layer = ? AND name = ?", (layer, name))[0]["v"] or 0)
    v = int(v) + 1
    _replace("models", {"layer": layer, "name": name}, dict(sql=sql.strip(), description=description, version=v,
                                                            active=active, updated_at=now()))
    with db.tx() as c:
        c.exec("INSERT INTO meta.model_versions VALUES (?, ?, ?, ?, ?, ?)", (layer, name, v, sql.strip(), author, now()))
    return v


def model_versions(layer: str, name: str) -> list[dict]:
    return _recs("SELECT * FROM meta.model_versions WHERE layer = ? AND name = ? ORDER BY version DESC", (layer, name))


def delete_model(layer: str, name: str) -> None:
    with db.tx() as c:
        c.exec("DELETE FROM meta.models WHERE layer = ? AND name = ?", (layer, name))


# --- testes
def tests(target: str | None = None) -> list[dict]:
    out = _recs("SELECT * FROM meta.tests" + (" WHERE target = ?" if target else "") + " ORDER BY target, kind, column_name",
                (target,) if target else ())
    for t in out:
        t["params"] = json.loads(t["params"] or "{}")
    return out


def save_test(target: str, kind: str, column: str = "", params: dict | None = None, severity: str = "erro",
              active: bool = True) -> str:
    from .quality import validate

    validate(target, kind, column, params or {}, severity)
    dup = [t for t in tests(target) if t["kind"] == kind and (t["column_name"] or "") == column and t["params"] == (params or {})]
    tid = dup[0]["id"] if dup else new_id()
    _replace("tests", {"id": tid}, dict(target=target, kind=kind, column_name=column,
                                        params=json.dumps(params or {}, ensure_ascii=False), severity=severity, active=active))
    return tid


def delete_test(tid: str) -> None:
    with db.tx() as c:
        c.exec("DELETE FROM meta.tests WHERE id = ?", (tid,))


# --- execuções
def runs(limit: int = 50) -> pd.DataFrame:
    with db.tx() as c:
        return c.df(f"SELECT * FROM meta.runs ORDER BY started_at DESC LIMIT {int(limit)}")


def run_steps(run_id: str) -> pd.DataFrame:
    with db.tx() as c:
        return c.df("SELECT seq, node, status, n_rows, seconds, message FROM meta.run_steps WHERE run_id = ? ORDER BY seq", (run_id,))


def test_results(run_id: str | None = None, limit: int = 1000) -> pd.DataFrame:
    with db.tx() as c:
        return c.df("SELECT * FROM meta.test_results" + (" WHERE run_id = ?" if run_id else "") +
                    f" ORDER BY ts DESC LIMIT {int(limit)}", (run_id,) if run_id else ())


def batches(source: str | None = None) -> pd.DataFrame:
    with db.tx() as c:
        return c.df("SELECT * FROM meta.batches" + (" WHERE source = ?" if source else "") + " ORDER BY ts DESC LIMIT 200",
                    (source,) if source else ())


# --- gráficos e auditoria do agente
def charts() -> list[dict]:
    return [{**r, "config": json.loads(r["config"])} for r in _recs("SELECT * FROM meta.charts ORDER BY created_at")]


def save_chart(title: str, cfg: dict[str, Any]) -> None:
    _replace("charts", {"id": new_id()}, dict(title=title, config=json.dumps(cfg, ensure_ascii=False), created_at=now()))


def delete_chart(cid: str) -> None:
    with db.tx() as c:
        c.exec("DELETE FROM meta.charts WHERE id = ?", (cid,))


def log_agent(question: str, tool: str, detail: str, n_rows: int = 0) -> None:
    with db.tx() as c:
        c.exec("INSERT INTO meta.agent_log VALUES (?, ?, ?, ?, ?)", (now(), question[:500], tool, detail[:4000], n_rows))


def agent_log(limit: int = 200) -> pd.DataFrame:
    with db.tx() as c:
        return c.df(f"SELECT * FROM meta.agent_log ORDER BY ts DESC LIMIT {int(limit)}")
