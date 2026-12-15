"""Lê variáveis do arquivo .env na raiz do projeto (sem dependências extras)."""
from __future__ import annotations

import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env() -> None:
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def get(key: str, default: str | None = None) -> str | None:
    """Valor da variável; uma variável definida mas vazia retorna "" (e não o padrão)."""
    load_env()
    value = os.environ.get(key)
    return default if value is None else value
