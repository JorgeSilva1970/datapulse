"""Abre todas as páginas, vazias e com a demonstração, e verifica que nenhuma dá erro."""
import pathlib

import pytest
from streamlit.testing.v1 import AppTest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = sorted(p for p in (ROOT / "views").glob("*.py") if p.name not in ("__init__.py", "common.py"))


@pytest.mark.parametrize("data", [False, True], ids=["vazio", "demo"])
def test_paginas(fresh, data):
    from core import demo

    if data:
        demo.load()
    for p in PAGES:
        at = AppTest.from_file(str(p), default_timeout=60).run()
        assert not at.exception, f"{p.name}: {at.exception[0].message}"
        assert not at.error, f"{p.name}: {at.error[0].value}"


def _click(at, label):
    next(b for b in at.button if label in b.label).click().run()
    assert not at.exception, at.exception[0].message
    return at


def test_interacoes(fresh):
    from core import demo, meta

    demo.load()
    at = _click(AppTest.from_file(str(ROOT / "views/limpeza.py"), default_timeout=60).run(), "Simular")
    assert at.success and not at.error
    at = _click(at, "Guardar e executar")
    assert not at.error
    at = _click(AppTest.from_file(str(ROOT / "views/execucao.py"), default_timeout=60).run(), "Executar")
    assert not at.error
    at = AppTest.from_file(str(ROOT / "views/modelos.py"), default_timeout=60).run()
    at.selectbox[0].set_value("marts.demo_vendas_regiao").run()
    _click(at, "Pré-visualizar")
    assert not at.error
    _click(at, "Guardar e executar")
    assert not at.error and len(meta.model_versions("marts", "demo_vendas_regiao")) == 2
    at = AppTest.from_file(str(ROOT / "views/laboratorio.py"), default_timeout=60).run()
    at.text_area[0].set_value("SELECT count(*) AS n FROM raw.demo_vendas").run()
    _click(at, "Executar")
    assert not at.error


def test_render_sem_palavra_passe_nao_abre(monkeypatch, fresh):
    from core import config

    monkeypatch.setattr(config, "ON_RENDER", True)
    monkeypatch.setattr(config, "APP_PASSWORD", "")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    assert "APP_PASSWORD" in at.error[0].value and not at.title


def test_assistente_dimensional(fresh):
    from core import demo, erd

    demo.load()
    at = _click(AppTest.from_file(str(ROOT / "views/esquema.py"), default_timeout=60).run(), "Analisar")
    assert not at.error and "strela" in at.success[0].value
    _click(at, "Gerar")
    assert not at.error, at.error[0].value
    assert any(r["filho"] == "warehouse.fct_demo_vendas" for r in erd.current()["relacoes"])
