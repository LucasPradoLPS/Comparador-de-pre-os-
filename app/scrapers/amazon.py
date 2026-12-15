"""Amazon Brasil: lê os cards de resultado da página de busca."""
from __future__ import annotations

import asyncio

import httpx
from bs4 import BeautifulSoup

import re

from .base import Product, Scraper, StoreBlocked, parse_brl

INSTALLMENTS = re.compile(r"\d{1,2}x de R\$ ?[\d.]+,\d{2}(?: sem juros)?")


class AmazonScraper(Scraper):
    name = "amazon"
    label = "Amazon"
    homepage = "https://www.amazon.com.br"

    async def search(self, client: httpx.AsyncClient, query: str, limit: int) -> list[Product]:
        r = await client.get(f"{self.homepage}/s", params={"k": query})
        if r.status_code == 503:  # instabilidade comum: uma nova tentativa após 1 s
            await asyncio.sleep(1)
            r = await client.get(f"{self.homepage}/s", params={"k": query})
        if r.status_code in (403, 429, 503):
            raise StoreBlocked(f"HTTP {r.status_code}")
        r.raise_for_status()
        if "captcha" in r.text[:5000].lower():
            raise StoreBlocked("captcha")

        soup = BeautifulSoup(r.text, "lxml")
        out: list[Product] = []
        seen: set[str] = set()
        for card in soup.select('div[data-component-type="s-search-result"]'):
            asin = card.get("data-asin")
            if not asin or asin in seen:
                continue
            title_el = card.select_one("h2")
            price_el = card.select_one("span.a-price:not(.a-text-price) > span.a-offscreen")
            price = parse_brl(price_el.get_text() if price_el else None)
            if not title_el or not price:
                continue
            seen.add(asin)
            # Preço riscado tem data-a-strike="true"; o outro "a-text-price" é o valor da parcela.
            old_el = card.select_one('span.a-price[data-a-strike="true"] > span.a-offscreen')
            old = parse_brl(old_el.get_text()) if old_el else None
            inst = INSTALLMENTS.search(card.get_text(" ", strip=True).replace("\xa0", " "))
            img = card.select_one("img.s-image")
            out.append(Product(
                store=self.label,
                title=title_el.get_text(" ", strip=True),
                price=price,
                regular_price=old if old and old > price else None,
                url=f"{self.homepage}/dp/{asin}",
                image=img.get("src") if img else None,
                installments=inst.group(0) if inst else None,
            ))
            if len(out) >= limit:
                break
        return out
