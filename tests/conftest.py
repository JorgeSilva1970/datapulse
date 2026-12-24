import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
PG = os.getenv("TEST_DATABASE_URL", "")  # vazio = DuckDB


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    from core import config, db

    monkeypatch.setattr(config, "APP_SECRET_KEY", "chave-de-teste")
    monkeypatch.setattr(config, "DATABASE_URL", PG)
    monkeypatch.setattr(config, "DUCKDB_PATH", str(tmp_path / "t.duckdb"))
    db._ready, db._duck = False, None
    if PG:
        import psycopg

        with psycopg.connect(PG, autocommit=True) as c:
            for s in db.SCHEMAS:
                c.execute(f"DROP SCHEMA IF EXISTS {s} CASCADE")
    db.init()
    yield db
    if db._duck is not None:
        db._duck.close()
    db._ready, db._duck = False, None
