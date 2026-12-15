"""KaBuM: lê o JSON __NEXT_DATA__ embutido na página de busca."""
from __future__ import annotations

import json
import re
from urllib.parse import quote

import httpx

from .base import Product, Scraper, StoreBlocked, normalize

NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


class KabumScraper(Scraper):
    name = "kabum"
    label = "KaBuM!"
    homepage = "https://www.kabum.com.br"

    async def search(self, client: httpx.AsyncClient, query: str, limit: int) -> list[Product]:
        slug = quote("-".join(normalize(query).split()))
        r = await client.get(f"{self.homepage}/busca/{slug}")
        if r.status_code in (403, 429):
            raise StoreBlocked(f"HTTP {r.status_code}")
        r.raise_for_status()

        m = NEXT_DATA.search(r.content.decode("utf-8", "replace"))
        if not m:
            raise StoreBlocked("página sem dados de produtos")
        page = json.loads(m.group(1))["props"]["pageProps"]
        data = page.get("data")
        if isinstance(data, str):
            data = json.loads(data)
        items = (data or {}).get("catalogServer", {}).get("data", []) or []

        out: list[Product] = []
        for p in items:
            if not p.get("available", True):
                continue
            regular = p.get("price") or None
            pix = p.get("priceWithDiscount") or None
            price = min(x for x in (regular, pix) if x) if (regular or pix) else None
            if not price:
                continue
            out.append(Product(
                store=self.label,
                title=p.get("name", "").strip(),
                price=float(price),
                regular_price=float(regular) if regular and regular != price else None,
                url=f"{self.homepage}/produto/{p['code']}/{p.get('friendlyName', '')}",
                image=p.get("image") or p.get("thumbnail"),
                installments=p.get("maxInstallment") or None,
                seller=p.get("sellerName") or None,
                extra={"pix": bool(pix and regular and pix < regular)},
            ))
            if len(out) >= limit:
                break
        return out
