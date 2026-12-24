"""Exportar/importar o projeto como JSON (sem dados nem credenciais), para versionar no GitHub."""
from __future__ import annotations

import json

from . import clean, meta, sqlguard
from .config import APP_VERSION
from .pipeline import model_schemas


def export() -> str:
    return json.dumps({
        "formato": "datapulse/1", "versao_app": APP_VERSION,
        "origens": [{k: s[k] for k in ("name", "kind", "config", "mode", "keys", "watermark_col", "scheduled", "description")} |
                    ({"secret": s["secret"]} if (s["secret"] or "").startswith("env:") else {}) for s in meta.sources()],
        "receitas": meta.recipes(),
        "historicos": meta.histories(),
        "definicoes": {k: meta.setting(k) for k in ("setor", "negocio")},
        "modelos": [{k: m[k] for k in ("layer", "name", "sql", "description", "active")} for m in meta.models()],
        "testes": [{k: t[k] for k in ("target", "kind", "column_name", "params", "severity", "active")} for t in meta.tests()],
        "graficos": [{"title": c["title"], "config": c["config"]} for c in meta.charts()],
    }, ensure_ascii=False, indent=2)


def load(text: str) -> dict[str, int]:
    """Valida tudo antes de gravar. Substitui objetos com o mesmo nome; não apaga os restantes."""
    p = json.loads(text)
    if p.get("formato") != "datapulse/1":
        raise ValueError("Este ficheiro não é um projeto DataPulse.")
    for m in p.get("modelos", []):
        sqlguard.check(m["sql"], model_schemas(m["layer"]))
    for cfg in p.get("receitas", {}).values():
        clean.validate(cfg)
    have = {s["name"]: s for s in meta.sources()}
    for s in p.get("origens", []):
        old = have.get(s["name"], {})
        meta.save_source(s["name"], s["kind"], s["config"], secret=s.get("secret") or old.get("secret"), mode=s["mode"],
                         keys=s["keys"], watermark_col=s.get("watermark_col") or "", watermark_val=old.get("watermark_val"),
                         scheduled=bool(s.get("scheduled")), description=s.get("description") or "")
    for t, cfg in p.get("receitas", {}).items():
        meta.save_recipe(t, cfg)
    for t, h in p.get("historicos", {}).items():
        meta.save_history(t, h["chave"], h["colunas"])
    for k in ("setor", "negocio"):
        if p.get("definicoes", {}).get(k):
            meta.save_setting(k, p["definicoes"][k])
    cur = {(m["layer"], m["name"]): m for m in meta.models()}
    for m in p.get("modelos", []):
        old = cur.get((m["layer"], m["name"]))
        if not old or old["sql"] != m["sql"].strip() or bool(old["active"]) != bool(m["active"]):
            meta.save_model(m["layer"], m["name"], m["sql"], m.get("description") or "", bool(m["active"]), "importação")
    for t in p.get("testes", []):
        meta.save_test(t["target"], t["kind"], t["column_name"] or "", t["params"], t["severity"], bool(t["active"]))
    titles = {c["title"] for c in meta.charts()}
    for c in p.get("graficos", []):
        if c["title"] not in titles:
            meta.save_chart(c["title"], c["config"])
    return {k: len(p.get(k, [])) for k in ("origens", "receitas", "modelos", "testes", "graficos")}
