"""Orquestração: grafo de dependências, execução por ordem e publicação segura (Write–Audit–Publish).

Cada tabela é escrita numa versão temporária, testada, e só depois substitui a versão em produção.
Se um teste de severidade «erro» falhar, a versão anterior mantém-se e os passos dependentes são ignorados.
"""
from __future__ import annotations

import json
import os
import time
from graphlib import CycleError, TopologicalSorter
from typing import Callable

import pandas as pd

from . import clean, db, history, ingest, meta, modeling, quality, sqlguard

Progress = Callable[[float, str], None]


class QualityError(RuntimeError):
    pass


class Busy(RuntimeError):
    pass


# ----------------------------------------------------------------------------- grafo
def graph() -> dict[str, set[str]]:
    """nó → dependências. Nós: origem:x, raw.x, staging.x, warehouse.x, marts.x"""
    g: dict[str, set[str]] = {}
    for t in db.tables("raw")["tabela"]:
        g.setdefault(f"raw.{t}", set())
    for s in meta.sources():
        g.setdefault(f"origem:{s['name']}", set())
        g.setdefault(f"raw.{s['name']}", set()).add(f"origem:{s['name']}")
    for t in meta.recipes():
        g.setdefault(f"staging.{t}", set()).add(f"raw.{t}")
    for t in meta.histories():
        g.setdefault(f"history.{t}", set()).add(f"staging.{t}")
    for m in meta.models(only_active=True):
        g[f"{m['layer']}.{m['name']}"] = set(sqlguard.dependencies(m["sql"]))
    for deps in list(g.values()):
        for d in deps:
            g.setdefault(d, set())
    return g


def execution_graph() -> dict[str, set[str]]:
    """Grafo mais a ordem exigida pelos testes de relação: a dimensão é publicada antes do facto que a refere."""
    g = graph()
    for t in meta.tests():
        if not t["active"] or t["kind"] != "relacao":
            continue
        child, parent = t["target"], t["params"]["tabela"]
        if child in g and parent in g and child not in reach(g, parent, down=False):
            g[child].add(parent)
    return g


def order(g: dict[str, set[str]] | None = None) -> list[str]:
    try:
        return list(TopologicalSorter(g if g is not None else graph()).static_order())
    except CycleError as exc:
        raise ValueError("Dependência circular entre modelos: " + " → ".join(exc.args[1])) from exc


def reach(g: dict[str, set[str]], start: str, down: bool = True) -> set[str]:
    """Nós a jusante (ou a montante) de `start`, incluindo-o."""
    out, todo = {start}, [start]
    while todo:
        n = todo.pop()
        nxt = [k for k, d in g.items() if n in d] if down else list(g.get(n, ()))
        for x in nxt:
            if x not in out:
                out.add(x)
                todo.append(x)
    return out


def dot(g: dict[str, set[str]], status: dict[str, str] | None = None, focus: str | None = None) -> str:
    colors = {"origem": "#dbe4ee", "raw": "#ead7c3", "staging": "#f1f3f5", "history": "#e3d7f1", "warehouse": "#cfe2ff", "marts": "#cdebd8"}
    edge = {"ok": "#2a9d8f", "aviso": "#e9a13b", "falhou": "#c1121f", "ignorado": "#8d99ae"}
    nodes = reach(g, focus) | reach(g, focus, down=False) if focus else set(g)
    out = ['digraph { rankdir=LR; bgcolor="transparent"; node [shape=box style="rounded,filled" fontname="Helvetica" fontsize=11]; edge [color="#8d99ae"];']
    for n in sorted(nodes):
        layer = n.split(":")[0] if ":" in n else n.split(".")[0]
        st = (status or {}).get(n)
        out.append(f'"{n}" [fillcolor="{colors.get(layer, "#ffffff")}" color="{edge.get(st, "#8d99ae")}" penwidth={3 if st else 1}];')
    out += [f'"{d}" -> "{n}";' for n in sorted(nodes) for d in sorted(g.get(n, ())) if d in nodes]
    return "\n".join(out) + "}"


# ----------------------------------------------------------------------------- WAP
def publish(schema: str, name: str, build: Callable[[db.Conn, str], None], run_id: str = "") -> tuple[int, list[str]]:
    """Escreve, audita e publica. Devolve (linhas, avisos)."""
    tmp = f"wap__{db.ident(name)}"
    target = f"{schema}.{name}"
    with db.tx() as c:
        c.exec(f"DROP TABLE IF EXISTS {db.fq(schema, tmp)}")
        build(c, tmp)
    errors, warns, results = [], [], []
    try:
        for t in [t for t in meta.tests(target) if t["active"]]:
            try:
                with db.tx() as c:
                    n, detail = quality.run_test(c, t, tmp)
                status = "ok" if n == 0 else "falhou"
            except Exception as exc:  # noqa: BLE001 — um teste que não corre conta como falha
                n, status, detail = 1, "falhou", f"o teste não correu: {str(exc)[:200]}"
            results.append((run_id, meta.now(), target, t["kind"], t["column_name"], status, n, t["severity"], detail))
            if status != "ok":
                msg = f"{quality.KINDS[t['kind']]}" + (f" [{t['column_name']}]" if t["column_name"] else "") + f": {n} falhas" + (f" ({detail})" if detail else "")
                (errors if t["severity"] == "erro" else warns).append(msg)
        with db.tx() as c:
            for r in results:
                c.exec("INSERT INTO meta.test_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", r)
        if errors:
            raise QualityError("Publicação bloqueada; mantém-se a versão anterior. " + " | ".join(errors))
        with db.tx() as c:  # troca atómica
            modeling.drop_foreign_keys(c, schema, name)  # repostas no fim da execução
            c.exec(f"DROP TABLE IF EXISTS {db.fq(schema, name)}")
            c.exec(f"ALTER TABLE {db.fq(schema, tmp)} RENAME TO {db.q(name)}")
            rows = int(c.one(f"SELECT count(*) FROM {db.fq(schema, name)}"))
    except Exception:
        with db.tx() as c:
            c.exec(f"DROP TABLE IF EXISTS {db.fq(schema, tmp)}")
        raise
    return rows, warns


def build_staging(table: str, run_id: str = "") -> tuple[int, str, bool]:
    cfg = meta.recipes()[table]
    raw = db.read("raw", table)
    try:
        good, bad, st = clean.apply(raw, cfg)
    except clean.CleanError as exc:
        if hasattr(exc, "rejected"):  # guarda as linhas para diagnóstico, mesmo que a tabela não seja publicada
            _save_quarantine(table, exc.rejected)
        raise
    _save_quarantine(table, bad)
    rows, warns = publish("staging", table, lambda c, tmp: db.create_from_df(c, "staging", tmp, good), run_id)
    parts = [f"{st['entrada']} lidas"] + [f"{st[k]} {k}" for k in ("rejeitadas", "duplicadas", "anuladas") if st[k]]
    return rows, " · ".join(parts + warns), bool(warns or st["rejeitadas"] or st["anuladas"])


def _save_quarantine(table: str, bad: pd.DataFrame) -> None:
    with db.tx() as c:
        c.exec(f"DROP TABLE IF EXISTS {db.fq('quarantine', table)}")
        if len(bad):
            db.create_from_df(c, "quarantine", table, bad)


def model_schemas(layer: str) -> tuple[str, ...]:
    return ("staging", "history", "warehouse") if layer == "warehouse" else ("staging", "history", "warehouse", "marts")


def build_model(layer: str, name: str, sql: str, run_id: str = "") -> tuple[int, str, bool]:
    rendered = sqlguard.render(sqlguard.check(sql, model_schemas(layer)))
    rows, warns = publish(layer, name, lambda c, tmp: c.exec(f"CREATE TABLE {db.fq(layer, tmp)} AS {rendered}"), run_id)
    return rows, " · ".join(warns), bool(warns)


def preview_model(layer: str, sql: str, limit: int = 100) -> pd.DataFrame:
    return sqlguard.run(sql, model_schemas(layer), limit)


# ----------------------------------------------------------------------------- execução
def run(trigger: str = "manual", ingest_sources: bool = True, start: str | None = None, progress: Progress | None = None) -> dict:
    """Executa o pipeline completo, ou só `start` e o que dele depende."""
    say = progress or (lambda p, m: None)
    with db.pipeline_lock() as ok:
        if not ok:
            raise Busy("Já há uma execução em curso. Tente de novo dentro de momentos.")
        with db.tx() as c:  # execuções que ficaram a meio (ex.: o serviço reiniciou)
            c.exec("UPDATE meta.runs SET status = 'interrompida', finished_at = ? WHERE status = 'a correr'", (meta.now(),))
        rid = meta.new_id()
        with db.tx() as c:
            c.exec("INSERT INTO meta.runs VALUES (?, ?, NULL, ?, 'a correr', '')", (rid, meta.now(), trigger))
        steps: list[dict] = []
        try:
            _execute(rid, steps, ingest_sources, start, say)
            t0 = time.perf_counter()
            n_keys, bad = modeling.apply_constraints()
            if n_keys or bad:
                msg = f"{n_keys} chaves na base de dados" + ("; não aplicadas: " + " | ".join(bad) if bad else "")
                _step(rid, steps, "chaves PK/FK", "aviso" if bad else "ok", 0, time.perf_counter() - t0, msg)
        except Exception as exc:  # noqa: BLE001 — ex.: ciclo entre modelos
            _step(rid, steps, "pipeline", "falhou", 0, 0.0, str(exc))
        n = {s: sum(x["status"] == s for x in steps) for s in ("ok", "aviso", "falhou", "ignorado")}
        status = "falhou" if n["falhou"] else "com avisos" if n["aviso"] else "sucesso"
        summary = " · ".join(f"{v} {k}" for k, v in n.items() if v) or "nada para executar"
        with db.tx() as c:
            c.exec("UPDATE meta.runs SET status = ?, finished_at = ?, summary = ? WHERE id = ?", (status, meta.now(), summary, rid))
    say(1.0, "Concluído")
    return {"id": rid, "status": status, "summary": summary, "steps": steps}


def _step(rid, steps, node, status, rows, secs, msg):
    steps.append({"node": node, "status": status, "rows": rows, "seconds": round(secs, 2), "message": msg})
    with db.tx() as c:
        c.exec("INSERT INTO meta.run_steps VALUES (?, ?, ?, ?, ?, ?, ?)",
               (rid, len(steps), node, status, int(rows or 0), round(secs, 2), (msg or "")[:2000]))


def _execute(rid, steps, ingest_sources, start, say) -> None:
    g = execution_graph()
    todo = order(g)
    if start:
        if start not in g:
            raise ValueError(f"{start} não existe no pipeline.")
        keep = reach(g, start)
        todo = [n for n in todo if n in keep]
    srcs = {f"origem:{s['name']}": s for s in meta.sources()}
    recs, hist = meta.recipes(), meta.histories()
    mods = {f"{m['layer']}.{m['name']}": m for m in meta.models(only_active=True)}
    failed: set[str] = set()
    for i, node in enumerate(todo):
        say(i / max(len(todo), 1), node)
        t0 = time.perf_counter()
        bad = sorted(g[node] & failed)
        if bad:
            failed.add(node)
            if not node.startswith("raw."):
                _step(rid, steps, node, "ignorado", 0, 0, f"depende de {', '.join(bad)}")
            continue
        try:
            if node in srcs:
                s = srcs[node]
                if s["kind"] == "file" or not ingest_sources or not (s["scheduled"] or start == node):
                    continue
                r = ingest.refresh(s)
                rows, msg, warn = r["rows"], r["note"], "colunas" in r["note"]
            elif node.startswith("raw."):
                if not db.table_exists("raw", node[4:]):
                    raise ValueError("Ainda sem dados: carregue o ficheiro ou atualize a origem.")
                continue
            elif node.startswith("staging.") and node[8:] in recs:
                rows, msg, warn = build_staging(node[8:], rid)
            elif node.startswith("history.") and node[8:] in hist:
                rows, msg = history.snapshot(node[8:])
                warn = "ausentes" in msg
            elif node in mods:
                rows, msg, warn = build_model(mods[node]["layer"], mods[node]["name"], mods[node]["sql"], rid)
            else:
                schema, table = node.split(".", 1)
                if db.table_exists(schema, table):
                    continue
                raise ValueError(f"A tabela {node} é usada num modelo, mas não existe.")
            _step(rid, steps, node, "aviso" if warn else "ok", rows, time.perf_counter() - t0, msg)
        except Exception as exc:  # noqa: BLE001 — regista e continua com os ramos independentes
            failed.add(node)
            _step(rid, steps, node, "falhou", 0, time.perf_counter() - t0, str(exc)[:1500])


def notify(result: dict) -> bool:
    """Webhook (Slack, Teams ou genérico) quando uma execução agendada falha ou traz avisos."""
    url = os.getenv("ALERT_WEBHOOK_URL", "")
    if not url or result["status"] == "sucesso":
        return False
    import requests

    bad = [f"• {s['node']}: {s['message'][:200]}" for s in result["steps"] if s["status"] in ("falhou", "aviso")]
    text = f"DataPulse — pipeline: {result['status']} ({result['summary']})\n" + "\n".join(bad[:10])
    r = requests.post(url, data=json.dumps({"text": text}), headers={"Content-Type": "application/json"}, timeout=15)
    r.raise_for_status()
    return True
