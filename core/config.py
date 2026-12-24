"""Configuração central (variáveis de ambiente com valores por omissão)."""
from __future__ import annotations

import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

BASE_DIR = Path(__file__).resolve().parent.parent
APP_NAME = "DataPulse"
APP_TAGLINE = "Da origem ao insight: ingestão, ETL, qualidade e agente IA"
APP_VERSION = "1.2.0"

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()          # vazio = DuckDB local
DATABASE_URL_RO = os.getenv("DATABASE_URL_RO", "").strip()    # opcional: utilizador só de leitura para o agente
DUCKDB_PATH = os.getenv("DUCKDB_PATH", str(BASE_DIR / "datapulse.duckdb"))

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-6")

APP_PASSWORD = os.getenv("APP_PASSWORD", "").strip()
APP_SECRET_KEY = os.getenv("APP_SECRET_KEY", "").strip()      # cifra credenciais e pseudonimiza dados pessoais
ON_RENDER = bool(os.getenv("RENDER"))

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "50"))
MAX_ROWS = int(os.getenv("MAX_ROWS", "500000"))               # máximo de linhas por ingestão
SQL_TIMEOUT_S = int(os.getenv("SQL_TIMEOUT_S", "30"))
AGENT_MAX_ROWS = int(os.getenv("AGENT_MAX_ROWS", "200"))
ALLOW_PRIVATE_HOSTS = os.getenv("ALLOW_PRIVATE_HOSTS", "0") == "1"   # APIs em redes internas

LAYERS = ("raw", "staging", "warehouse", "marts")
LAYER_LABEL = {"raw": "🟤 raw — original", "staging": "⚪ staging — limpo",
               "warehouse": "🔵 warehouse — negócio", "history": "🟣 history — histórico", "marts": "🟢 marts — consumo"}


def ai_enabled() -> bool:
    return bool(ANTHROPIC_API_KEY)
