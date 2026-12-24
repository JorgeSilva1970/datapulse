"""Limpeza raw → staging, guiada por uma receita declarativa (guardada em meta.recipes e exportável para o GitHub).

As linhas que não cumprem a receita não desaparecem: vão para quarantine.<tabela>, com o motivo.
"""
from __future__ import annotations

import pandas as pd

from . import crypto, profile
from .ingest import snake

TYPES = ["texto", "inteiro", "decimal", "data", "data_hora", "booleano"]
NULL_RULES = ["manter", "rejeitar", "preencher"]
CASES = ["—", "minúsculas", "MAIÚSCULAS", "Título"]


class CleanError(ValueError):
    pass


def suggest(df: pd.DataFrame, prof: pd.DataFrame | None = None) -> dict:
    prof = profile.profile(df) if prof is None else prof
    cols = []
    for r in prof.itertuples():
        cols.append({"origem": r.coluna, "destino": snake(r.coluna), "manter": r.tipo != "texto" or r.nulos_pct < 100,
                     "tipo": r.tipo, "decimal": r.decimal, "dia_primeiro": bool(r.dia_primeiro), "nulos": "manter", "valor": "",
                     "caixa": "Título" if "maiúsculas/minúsculas" in r.avisos else "—", "pseudonimizar": False})
    keys = [r.coluna for r in prof.itertuples() if r.nulos_pct == 0 and r.distintos == len(df) and profile.KEY_NAMES.search(r.coluna)]
    if not keys:  # identificador quase único → há linhas repetidas a eliminar
        keys = [r.coluna for r in prof.itertuples() if r.nulos_pct == 0 and r.distintos >= .9 * len(df)
                and profile.KEY_NAMES.search(r.coluna)]
    return {"columns": cols, "dedupe": [snake(k) for k in keys[:1]], "on_error": "quarentena", "max_reject_pct": 20}


def validate(cfg: dict) -> None:
    keep = [c for c in cfg["columns"] if c.get("manter", True)]
    if not keep:
        raise CleanError("A receita tem de manter pelo menos uma coluna.")
    names = [c["destino"] for c in keep]
    for n in names:
        if n != snake(n):
            raise CleanError(f"Nome de coluna inválido: {n!r}. Sugestão: {snake(n)!r}.")
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise CleanError(f"Nomes de coluna repetidos: {', '.join(sorted(dup))}.")
    for c in keep:
        if c["tipo"] not in TYPES or c.get("nulos", "manter") not in NULL_RULES:
            raise CleanError(f"Regra inválida na coluna {c['origem']}.")
        if c.get("nulos") == "preencher" and str(c.get("valor") or "") == "":
            raise CleanError(f"Indique o valor de preenchimento para {c['destino']}.")
    for k in cfg.get("dedupe") or []:
        if k not in names:
            raise CleanError(f"A chave {k!r} não existe nas colunas mantidas.")


def apply(df: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Devolve (limpo, rejeitado com _motivo, estatísticas)."""
    validate(cfg)
    df = df.reset_index(drop=True)
    out = pd.DataFrame(index=df.index)
    reason = pd.Series("", index=df.index, dtype=object)
    nulled = 0
    quarantine = cfg.get("on_error", "quarentena") == "quarentena"
    missing = [c["origem"] for c in cfg["columns"] if c.get("manter", True) and c["origem"] not in df.columns]
    if missing:
        raise CleanError(f"A origem deixou de ter as colunas: {', '.join(missing)}. Reveja a receita ou a origem.")
    for c in cfg["columns"]:
        if not c.get("manter", True):
            continue
        src = df[c["origem"]]
        val = profile.cast(src, c)
        bad = val.isna() & profile.blank(src).notna()
        if bad.any():
            if quarantine:
                reason[bad] += f"{c['destino']}: não é {c['tipo']}; "
            else:
                nulled += int(bad.sum())
        rule = c.get("nulos", "manter")
        if rule == "rejeitar":
            reason[val.isna() & ~bad] += f"{c['destino']}: vazio; "
            if not quarantine:
                reason[bad] += f"{c['destino']}: não é {c['tipo']}; "
        elif rule == "preencher":
            fill = profile.cast(pd.Series([str(c["valor"])]), c).iloc[0]
            if pd.isna(fill):
                raise CleanError(f"O valor de preenchimento de {c['destino']} não é {c['tipo']}.")
            val = val.where(val.notna() | bad if quarantine else val.notna(), fill)
        if c["tipo"] == "texto":
            fn = {"minúsculas": "lower", "MAIÚSCULAS": "upper", "Título": "title"}.get(c.get("caixa", "—"))
            if fn:
                val = getattr(val.str, fn)()
            if c.get("pseudonimizar"):
                val = val.map(lambda v: crypto.pseudonym(v) if pd.notna(v) else None).astype("string")
        elif c.get("pseudonimizar"):
            raise CleanError(f"Só é possível pseudonimizar colunas de texto ({c['destino']}).")
        out[c["destino"]] = val
    for tech in ("_loaded_at", "_batch_id"):
        if tech in df:
            out[tech] = pd.to_datetime(df[tech]) if tech == "_loaded_at" else df[tech]
    mask = reason != ""
    rejected = df[mask].copy()
    rejected["_motivo"] = reason[mask].str.rstrip("; ")
    good = out[~mask]
    before = len(good)
    if cfg.get("dedupe"):
        k = good[cfg["dedupe"]]
        full = k.notna().all(axis=1)  # linhas sem chave não se deduplicam entre si
        good = good[~(full & k.duplicated(keep="last"))]
    stats = {"entrada": len(df), "saida": len(good), "rejeitadas": int(mask.sum()), "duplicadas": before - len(good),
             "anuladas": nulled}
    limit = float(cfg.get("max_reject_pct", 20))
    if len(df) and 100 * stats["rejeitadas"] / len(df) > limit:
        top = rejected["_motivo"].value_counts().head(3)
        err = CleanError(f"{stats['rejeitadas']} de {len(df)} linhas rejeitadas (limite: {limit:g}%). Motivos principais: "
                         + "; ".join(f"{m} ({n})" for m, n in top.items()))
        err.rejected = rejected  # type: ignore[attr-defined]
        raise err
    return good.reset_index(drop=True), rejected.reset_index(drop=True), stats
