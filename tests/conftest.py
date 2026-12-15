"""Testes rodam sem internet e sem gastar cota: toda requisição externa é simulada."""
import json
import os
from pathlib import Path

import httpx
import pytest

# Chave falsa ANTES de importar o app (o .env real não sobrescreve variável já definida).
FAKE_KEY = "FAKEKEY_test_0123456789abcdef"
os.environ["SERPAPI_KEY"] = FAKE_KEY
os.environ["SERPAPI_DAILY_BUDGET"] = "1000"
os.environ["SEARCHES_PER_MINUTE"] = "1000"
os.environ["GOOGLE_PRIORITY_STORES"] = "Mercado Livre,Shopee,AliExpress"
os.environ["ALLOWED_ORIGINS"] = "https://lucaspradolps.github.io"
PAGES = "https://lucaspradolps.github.io"

FIX = Path(__file__).parent / "fixtures"

XSS = '<img src=x onerror=alert(1)>"\'><script>alert(2)</script>'


def google_items(query: str) -> list[dict]:
    q = query.lower()
    if q.endswith("shopee"):
        return [{"title": "Fone JBL Tune Shopee", "extracted_price": 150.0, "source": "Shopee",
                 "product_link": "https://shopee.com.br/x"},
                {"title": "Fone JBL outro", "extracted_price": 90.0, "source": "Loja Qualquer",
                 "product_link": "https://loja.com/y"}]
    if q.endswith("aliexpress"):
        return [{"title": "Ponteiras de silicone para fones JBL", "extracted_price": 7.5, "source": "AliExpress",
                 "product_link": "https://aliexpress.com/a"},
                {"title": "Fone JBL Bluetooth AliExpress", "extracted_price": 60.0, "source": "AliExpress",
                 "product_link": "https://aliexpress.com/b"}]
    if q.endswith("mercado livre"):
        return []
    return [
        {"title": "Fone JBL Tune 510BT", "extracted_price": 199.9, "extracted_old_price": 299.9,
         "source": "Magalu", "product_link": "https://www.magazineluiza.com.br/p/1", "thumbnail": "https://img/1.jpg"},
        {"title": f"Fone JBL {XSS}", "extracted_price": 120.0, "source": f"Loja {XSS}",
         "product_link": "https://evil.example/ok"},
        {"title": "Fone JBL link malicioso", "extracted_price": 50.0, "source": "Malicia",
         "product_link": "javascript:alert(document.cookie)"},
        {"title": "Fone JBL usado", "extracted_price": 30.0, "source": "Enjoei.com",
         "product_link": "https://enjoei.com.br/x"},
        {"title": "Fone JBL sem preço", "source": "Sem Preço", "product_link": "https://a.com"},
        {"title": "Mouse gamer", "extracted_price": 10.0, "source": "Outra", "product_link": "https://b.com"},
    ]


class Net:
    """Roteia requisições simuladas e registra o que foi chamado."""

    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.google_status = 200
        self.google_body = None

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        host = req.url.host
        if host == "serpapi.com":
            if self.google_status != 200 or self.google_body is not None:
                return httpx.Response(self.google_status, json=self.google_body or {"error": "falha"})
            return httpx.Response(200, json={"shopping_results": google_items(req.url.params["q"])})
        if "kabum" in host:
            return httpx.Response(200, content=(FIX / "kabum.html").read_bytes())
        if "amazon" in host:
            return httpx.Response(200, content=(FIX / "amazon.html").read_bytes())
        if "carrefour" in host:
            return httpx.Response(200, content=(FIX / "carrefour.html").read_bytes())
        return httpx.Response(404)

    @property
    def google_calls(self):
        return [c for c in self.calls if c.url.host == "serpapi.com"]


@pytest.fixture
def net(monkeypatch):
    from app import main
    from app.scrapers import google_shopping

    n = Net()
    real = httpx.AsyncClient

    def factory(*a, **kw):
        kw["transport"] = httpx.MockTransport(n.handler)
        return real(*a, **kw)

    monkeypatch.setattr(main.httpx, "AsyncClient", factory)
    main._cache.clear()
    google_shopping._cache.clear()
    google_shopping.budget.used = 0
    main.search_limiter.hits.clear()
    return n


@pytest.fixture
def client(net):
    from fastapi.testclient import TestClient
    from app import main
    return TestClient(main.app, headers={"X-Comparador": "1"})


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
