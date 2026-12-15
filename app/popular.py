"""Lojas populares que sempre aparecem na página: com o menor preço encontrado,
ou com um link para a busca na própria loja quando não houver oferta nos resultados."""
from __future__ import annotations

from urllib.parse import quote, quote_plus

from .scrapers.base import normalize

# nome exibido, apelidos para reconhecer a loja nas ofertas, montador do link de busca
POPULAR = [
    ("Mercado Livre", ("mercadolivre", "mercado livre"),
     lambda q: f"https://lista.mercadolivre.com.br/{quote('-'.join(normalize(q).split()))}"),
    ("Shopee", ("shopee",),
     lambda q: f"https://shopee.com.br/search?keyword={quote_plus(q)}"),
    ("AliExpress", ("aliexpress",),
     lambda q: f"https://pt.aliexpress.com/w/wholesale-{quote('-'.join(normalize(q).split()))}.html"),
    ("Amazon", ("amazon",),
     lambda q: f"https://www.amazon.com.br/s?k={quote_plus(q)}"),
    ("Magalu", ("magalu", "magazine luiza", "magazineluiza"),
     lambda q: f"https://www.magazineluiza.com.br/busca/{quote(q)}/"),
    ("Americanas", ("americanas",),
     lambda q: f"https://www.americanas.com.br/busca/{quote('-'.join(normalize(q).split()))}"),
    ("Casas Bahia", ("casas bahia", "casasbahia"),
     lambda q: f"https://www.casasbahia.com.br/{quote('-'.join(normalize(q).split()))}/b"),
    ("KaBuM!", ("kabum",),
     lambda q: f"https://www.kabum.com.br/busca/{quote('-'.join(normalize(q).split()))}"),
]


def _matches(store: str, aliases: tuple[str, ...]) -> bool:
    s = normalize(store)
    compact = s.replace(" ", "")
    return any(a in s or a.replace(" ", "") in compact for a in aliases)


def popular_summary(query: str, products: list[dict]) -> list[dict]:
    """products já vem filtrado e ordenado por preço."""
    out = []
    for name, aliases, search_url in POPULAR:
        best = next((p for p in products if _matches(p["store"], aliases)), None)
        out.append({
            "name": name,
            "price": best["price"] if best else None,
            "title": best["title"] if best else None,
            "url": best["url"] if best else search_url(query),
            "found": best is not None,
        })
    # Lojas com preço primeiro (mais barata no topo), depois as que só têm link.
    out.sort(key=lambda x: (not x["found"], x["price"] or 0))
    return out
