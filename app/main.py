"""API do comparador: busca em todas as fontes em paralelo e ordena por preço."""
from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config
from .popular import popular_summary
from .scrapers import SCRAPERS, NotConfigured, QuotaExceeded, StoreBlocked
from .scrapers.base import HEADERS, is_accessory, is_used, matches_query, normalize
from .security import (
    SECURITY_HEADERS,
    RateLimiter,
    install_log_redaction,
    redact,
    safe_url,
)

STATIC = Path(__file__).parent / "static"
CACHE_TTL = 1800  # segundos; economiza a cota do SerpApi em buscas repetidas
CACHE_MAX = 500  # entradas
TIMEOUT = 20

log = logging.getLogger("app")
install_log_redaction()

# Sem /docs nem /openapi.json: não expõe a estrutura da API.
app = FastAPI(title="Comparador de Preços", docs_url=None, redoc_url=None, openapi_url=None)

_cache: dict[tuple, tuple[float, dict]] = {}
# Por IP: evita abuso. A cota paga do SerpApi tem orçamento diário próprio (SERPAPI_DAILY_BUDGET).
search_limiter = RateLimiter(limit=int(config.get("SEARCHES_PER_MINUTE") or "15"), window=60)

# Mensagens fixas para o navegador: detalhes técnicos ficam só no log do servidor (já sem segredos).
PUBLIC_ERRORS = {
    "blocked": "a loja recusou o acesso agora; tente de novo mais tarde",
    "error": "falha ao consultar esta fonte",
    "config": "fonte não configurada",
    "quota": "limite diário desta fonte atingido",
}


ALLOWED_HOSTS = [h.strip() for h in (config.get("ALLOWED_HOSTS") or "127.0.0.1,localhost").split(",") if h.strip()]
if config.get("RENDER_EXTERNAL_HOSTNAME"):  # definido automaticamente pelo Render
    ALLOWED_HOSTS.append(config.get("RENDER_EXTERNAL_HOSTNAME"))
# Contra DNS rebinding: só aceita requisições endereçadas aos nomes permitidos.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS + ["testserver"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    # A API exige um cabeçalho que só a nossa página envia. Outro site não consegue
    # enviá-lo sem permissão de CORS (que não damos), então não gasta nossa cota em segundo plano.
    if request.url.path.startswith("/api/") and request.headers.get("x-comparador") != "1":
        return JSONResponse({"detail": "requisição não permitida"}, status_code=403,
                            headers=SECURITY_HEADERS)
    response = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    else:
        # Página e arquivos estáticos: o navegador sempre confere se há versão nova (evita JS antigo em cache).
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):
    log.error("erro não tratado em %s: %s", request.url.path, redact(repr(exc)))
    return JSONResponse({"detail": "erro interno"}, status_code=500)


async def _run_store(client: httpx.AsyncClient, key: str, query: str, limit: int) -> dict:
    scraper = SCRAPERS[key]
    started = time.perf_counter()
    items, status = [], "ok"
    try:
        items = await asyncio.wait_for(scraper.search(client, query, limit), TIMEOUT)
    except NotConfigured as e:
        status = "config"
        log.warning("%s não configurado: %s", key, redact(e))
    except QuotaExceeded as e:
        status = "quota"
        log.warning("%s sem cota: %s", key, redact(e))
    except StoreBlocked as e:
        status = "blocked"
        log.warning("%s bloqueou: %s", key, redact(e))
    except Exception as e:  # rede, layout mudou, etc.
        status = "error"
        log.error("%s falhou: %s", key, redact(repr(e)))
    return {
        "store": scraper.label,
        "key": key,
        "status": status,
        "error": PUBLIC_ERRORS.get(status),
        "count": len(items),
        "ms": int((time.perf_counter() - started) * 1000),
        "items": [i.to_dict() for i in items],
    }


def _clean(p: dict) -> dict | None:
    """Garante que só links http(s) chegam ao navegador."""
    p["url"] = safe_url(p.get("url"))
    if not p["url"]:
        return None
    p["image"] = safe_url(p.get("image"))
    return p


def _client_ip(request: Request) -> str:
    # Atrás de um proxy reverso, configure o uvicorn com --proxy-headers para que isto seja o IP real.
    return request.client.host if request.client else "?"


@app.get("/api/stores")
def stores():
    return [{"key": k, "label": s.label} for k, s in SCRAPERS.items()]


@app.get("/api/search")
async def search(
    request: Request,
    q: str = Query(..., min_length=2, max_length=120),
    stores: str | None = Query(None, max_length=200, description="fontes separadas por vírgula"),
    strict: bool = Query(True, description="só títulos com todas as palavras da busca"),
    used: bool = Query(False, description="incluir usados / recondicionados"),
    limit: int = Query(30, ge=1, le=60),
):
    q = " ".join(q.split())
    keys = [k for k in ([s.strip() for s in stores.split(",")] if stores else SCRAPERS) if k in SCRAPERS]
    if not keys:
        raise HTTPException(400, "nenhuma fonte válida")

    cache_key = (q.lower(), tuple(sorted(keys)), strict, used, limit)
    hit = _cache.get(cache_key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return {**hit[1], "cached": True}

    ip = _client_ip(request)
    if not search_limiter.allow(ip):
        raise HTTPException(429, "muitas buscas seguidas; espere um minuto")

    async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True, timeout=TIMEOUT) as client:
        results = list(await asyncio.gather(*(_run_store(client, k, q, limit) for k in keys)))

    products, seen = [], set()
    for r in results:
        for p in r.pop("items"):
            p = _clean(p)
            if not p:
                continue
            dedup = (normalize(p["store"]), normalize(p["title"]), round(p["price"], 2))
            if dedup in seen:  # mesma oferta repetida (ex.: veio da busca principal e da extra)
                continue
            seen.add(dedup)
            p["used"] = bool(p.get("extra", {}).get("used")) or is_used(p["title"], p.get("store", ""))
            products.append(p)
    if strict:
        # Também esconde acessórios ("Capa para iPhone 15") quando a busca não pediu acessório.
        products = [p for p in products if matches_query(p["title"], q) and not is_accessory(p["title"], q)]
    if not used:
        products = [p for p in products if not p["used"]]
    products.sort(key=lambda p: p["price"])

    popular = []
    for s in popular_summary(q, products):
        s["url"] = safe_url(s["url"])
        if s["url"]:
            popular.append(s)

    payload = {"query": q, "stores": results, "products": products, "popular": popular, "cached": False}
    # Só guarda em cache quando todas as fontes responderam, para que uma nova tentativa funcione.
    if all(r["status"] == "ok" for r in results):
        if len(_cache) >= CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[cache_key] = (time.time(), payload)
    return payload


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


# CORS: só as origens listadas (ex.: a página no GitHub Pages) podem chamar a API pelo navegador.
# Adicionado por último para ficar por fora e responder às pré-verificações (OPTIONS).
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in (config.get("ALLOWED_ORIGINS") or "").split(",") if o.strip()]
if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_methods=["GET"],
        allow_headers=["X-Comparador"],
        allow_credentials=False,
        max_age=600,
    )
