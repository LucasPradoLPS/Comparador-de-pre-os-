"""Google Shopping via SerpApi: uma busca traz ofertas de centenas de lojas.

Precisa de SERPAPI_KEY no arquivo .env (plano gratuito: 250 buscas/mês).

Lojas prioritárias (GOOGLE_PRIORITY_STORES) que não vierem na busca principal ganham
uma busca extra focada ("<produto> <loja>"), da qual só ficam as ofertas daquela loja.
Todas as chamadas descontam de um orçamento diário global (SERPAPI_DAILY_BUDGET).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import time

import httpx

from .. import config
from .base import NotConfigured, Product, QuotaExceeded, Scraper, StoreBlocked, normalize

ENDPOINT = "https://serpapi.com/search.json"
EXTRA_PER_STORE = 10
CACHE_TTL = 1800  # segundos
_cache: dict[tuple, tuple[float, list[Product]]] = {}
USED_HINTS = ("usado", "recondicionado", "seminovo", "used", "refurbished", "pre owned")


class DailyBudget:
    """Contador de chamadas por dia, compartilhado por todos os visitantes."""

    def __init__(self):
        self.day, self.used = dt.date.today(), 0

    def take(self) -> bool:
        limit = int(config.get("SERPAPI_DAILY_BUDGET") or "8")
        today = dt.date.today()
        if today != self.day:
            self.day, self.used = today, 0
        if self.used >= limit:
            return False
        self.used += 1
        return True


budget = DailyBudget()


def priority_stores() -> list[str]:
    raw = config.get("GOOGLE_PRIORITY_STORES", "Mercado Livre,Shopee,AliExpress")
    return [s.strip() for s in raw.split(",") if s.strip()]


def same_store(source: str, wanted: str) -> bool:
    a, b = normalize(source).replace(" ", ""), normalize(wanted).replace(" ", "")
    return bool(b) and b in a


class GoogleShoppingScraper(Scraper):
    name = "google"
    label = "Google Shopping"
    homepage = "https://shopping.google.com.br"

    async def _query(self, client: httpx.AsyncClient, key: str, q: str) -> list[dict]:
        r = await client.get(ENDPOINT, params={
            "engine": "google_shopping",
            "q": q,
            "gl": "br",
            "hl": "pt-br",
            "google_domain": "google.com.br",
            "api_key": key,
        })
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code in (401, 403):
            raise NotConfigured(f"chave recusada: {data.get('error', r.status_code)}")
        if r.status_code == 429:
            raise QuotaExceeded("limite de buscas do SerpApi atingido")
        if r.status_code >= 500:
            r.raise_for_status()  # falha do serviço: status "error", não "bloqueou"
        if data.get("error") and not data.get("shopping_results"):
            # "Google hasn't returned any results" também chega como error
            if "hasn't returned any results" in data["error"]:
                return []
            raise StoreBlocked(data["error"])
        r.raise_for_status()
        return data.get("shopping_results", [])

    def _to_product(self, item: dict) -> Product | None:
        price, title = item.get("extracted_price"), item.get("title")
        if not price or not title:
            return None
        extensions = " ".join(item.get("extensions") or [])
        hint = normalize(f"{extensions} {item.get('second_hand_condition', '')}")
        return Product(
            store=item.get("source") or "Loja desconhecida",
            title=title,
            price=float(price),
            regular_price=item.get("extracted_old_price"),
            url=item.get("link") or item.get("product_link") or "",
            image=item.get("thumbnail") or item.get("serpapi_thumbnail"),
            installments=item.get("delivery") or None,
            extra={
                "via": self.label,
                "used": any(h in hint for h in USED_HINTS),
                "rating": item.get("rating"),
                "reviews": item.get("reviews"),
            },
        )

    async def search(self, client: httpx.AsyncClient, query: str, limit: int) -> list[Product]:
        key = config.get("SERPAPI_KEY")
        if not key:
            raise NotConfigured("defina SERPAPI_KEY no arquivo .env")

        # Cache próprio: buscas repetidas não gastam cota, mesmo se outra fonte falhar.
        ckey = (normalize(query), limit)
        hit = _cache.get(ckey)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]

        if not budget.take():
            raise QuotaExceeded("orçamento diário do SerpApi esgotado")

        items = (await self._query(client, key, query))[:limit]

        # Busca extra só para as lojas prioritárias que faltaram, enquanto houver orçamento.
        # Cada loja extra contribui com no máximo EXTRA_PER_STORE ofertas, somadas às principais.
        missing = [s for s in priority_stores() if not any(same_store(i.get("source", ""), s) for i in items)]
        extra_stores = [s for s in missing if budget.take()]
        if extra_stores:
            extra = await asyncio.gather(
                *(self._query(client, key, f"{query} {s}") for s in extra_stores), return_exceptions=True)
            for store, res in zip(extra_stores, extra):
                if isinstance(res, list):
                    items += [i for i in res if same_store(i.get("source", ""), store)][:EXTRA_PER_STORE]

        out = [p for p in map(self._to_product, items) if p]
        if len(_cache) >= 300:
            _cache.pop(next(iter(_cache)))
        _cache[ckey] = (time.time(), out)
        return out
