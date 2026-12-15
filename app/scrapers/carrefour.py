"""Carrefour: lê os cards de resultado da página de busca."""
from __future__ import annotations

from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from .base import Product, Scraper, StoreBlocked, parse_brl


class CarrefourScraper(Scraper):
    name = "carrefour"
    label = "Carrefour"
    homepage = "https://www.carrefour.com.br"

    async def search(self, client: httpx.AsyncClient, query: str, limit: int) -> list[Product]:
        r = await client.get(f"{self.homepage}/busca/{quote(query)}")
        if r.status_code in (403, 429, 503):
            raise StoreBlocked(f"HTTP {r.status_code}")
        r.raise_for_status()

        soup = BeautifulSoup(r.content.decode("utf-8", "replace"), "lxml")
        out: list[Product] = []
        for card in soup.select('a[data-testid="search-product-card"]'):
            title_el = card.select_one("h2")
            price_el = card.select_one("h2 + div span.font-bold") or card.select_one("span.text-lg")
            price = parse_brl(price_el.get_text() if price_el else None)
            if not title_el or not price:
                continue
            card_el = card.select_one("p span.text-blue-bank")  # "ou R$ X em 12x"
            regular = parse_brl(card_el.get_text()) if card_el else None
            text = card.get_text(" ", strip=True)
            img = card.select_one("img")
            out.append(Product(
                store=self.label,
                title=title_el.get_text(" ", strip=True),
                price=price,
                regular_price=regular if regular and regular > price else None,
                url=self.homepage + card.get("href", ""),
                image=img.get("src") if img else None,
                extra={"pix": "Pix" in text},
            ))
            if len(out) >= limit:
                break
        return out
