"""Proteções do servidor: ocultar segredos, validar links, limitar uso, cabeçalhos HTTP."""
from __future__ import annotations

import logging
import re
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit

from . import config

SECRET_ENV_KEYS = ("SERPAPI_KEY",)
# Qualquer parâmetro de URL com cara de credencial: api_key=..., token=..., key=...
_SECRET_PARAM = re.compile(r"(?i)\b(api_key|apikey|key|token|access_token|secret)=([^&\s\"']+)")


def redact(text: object) -> str:
    """Remove chaves de API de qualquer texto antes de ir para log ou para o navegador."""
    s = _SECRET_PARAM.sub(r"\1=***", str(text))
    for name in SECRET_ENV_KEYS:
        value = config.get(name)
        if value and len(value) >= 6:
            s = s.replace(value, "***")
    return s


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Mantém a estrutura (msg + args), que alguns formatadores do uvicorn exigem,
        # e oculta segredos em cada pedaço.
        record.msg = redact(record.msg) if isinstance(record.msg, str) else record.msg
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: redact(v) if isinstance(v, str) else v for k, v in record.args.items()}
        return True


def install_log_redaction() -> None:
    # O httpx registra a URL completa de cada requisição (com a chave) em nível INFO.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    f = RedactingFilter()
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "app"):
        logger = logging.getLogger(name)
        logger.addFilter(f)
        for h in logger.handlers:
            h.addFilter(f)


def safe_url(url: str | None) -> str | None:
    """Aceita só links http(s) com host; descarta javascript:, data:, etc."""
    if not url or not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in ("https", "http") or not parts.netloc:
        return None
    return redact(url.strip())


class RateLimiter:
    """Janela deslizante em memória: no máximo `limit` chamadas por `window` segundos por chave."""

    def __init__(self, limit: int, window: float):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self.hits) > 10_000:  # evita crescer sem limite
            self.hits.clear()
        return True


SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' https: data:; connect-src 'self'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'; object-src 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
