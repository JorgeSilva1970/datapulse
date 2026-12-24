"""Cifra de credenciais e pseudonimização. As chaves derivam de APP_SECRET_KEY."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re

from . import config


class NoSecretKey(RuntimeError):
    pass


def _key(purpose: str) -> bytes:
    if not config.APP_SECRET_KEY:
        raise NoSecretKey("Defina APP_SECRET_KEY (variável de ambiente) para guardar credenciais ou pseudonimizar dados. "
                          "Em alternativa, use a referência env:SRC_NOME.")
    return hashlib.sha256(f"{purpose}:{config.APP_SECRET_KEY}".encode()).digest()


def encrypt(text: str) -> str:
    from cryptography.fernet import Fernet

    return Fernet(base64.urlsafe_b64encode(_key("fernet"))).encrypt(text.encode()).decode()


def store(text: str) -> str:
    """`env:SRC_X` guarda-se como referência; tudo o resto é cifrado."""
    text = (text or "").strip()
    if not text:
        return ""
    return text if text.startswith("env:") else encrypt(text)


def reveal(stored: str | None) -> str:
    if not stored:
        return ""
    if stored.startswith("env:"):
        var = stored[4:].strip()
        if not re.match(r"^SRC_[A-Z0-9_]+$", var):  # nunca expor ANTHROPIC_API_KEY, DATABASE_URL, etc.
            raise ValueError("Só são aceites variáveis de ambiente com o prefixo SRC_ (ex.: env:SRC_ERP).")
        val = os.getenv(var, "")
        if not val:
            raise ValueError(f"A variável de ambiente {var} não está definida.")
        return val
    from cryptography.fernet import Fernet, InvalidToken

    try:
        return Fernet(base64.urlsafe_b64encode(_key("fernet"))).decrypt(stored.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Não foi possível decifrar a credencial: a APP_SECRET_KEY mudou. Volte a introduzi-la.") from exc


def pseudonym(value: str) -> str:
    """Código estável (permite junções) que não revela o valor original."""
    return "p_" + hmac.new(_key("pseudonym"), value.strip().lower().encode(), hashlib.sha256).hexdigest()[:16]
