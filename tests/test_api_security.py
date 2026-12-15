"""API, Google Shopping (merge, cota, cache) e segurança."""
import asyncio
import logging

import httpx
import pytest

from app import main
from app.scrapers import google_shopping
from app.security import RedactingFilter, redact, safe_url
from tests.conftest import FAKE_KEY, XSS, dump


def search(client, **params):
    params.setdefault("q", "fone jbl")
    return client.get("/api/search", params=params)


# ---------------- API básica ----------------

def test_search_ok_sorted_and_shape(client):
    r = search(client)
    assert r.status_code == 200
    d = r.json()
    prices = [p["price"] for p in d["products"]]
    assert prices == sorted(prices)
    assert {s["key"] for s in d["stores"]} == set(main.SCRAPERS)
    for p in d["products"]:
        assert {"store", "title", "price", "url", "used"} <= p.keys()


@pytest.mark.parametrize("params,code", [
    ({"q": ""}, 422), ({"q": "a"}, 422), ({"q": "x" * 121}, 422),
    ({"limit": 0}, 422), ({"limit": 61}, 422), ({"limit": "abc"}, 422),
    ({"stores": "naoexiste"}, 400), ({"stores": ",,,"}, 400), ({"strict": "talvez"}, 422),
    ({"stores": "x" * 201}, 422),
])
def test_invalid_input(client, params, code):
    assert search(client, **params).status_code == code


def test_store_selection_and_whitespace(client, net):
    d = search(client, stores=" kabum , amazon ").json()
    assert [s["key"] for s in d["stores"]] == ["kabum", "amazon"]
    assert not net.google_calls


def test_weird_queries_do_not_break(client):
    for q in ["açaí", "c++ 20", "<script>alert(1)</script>", "' OR 1=1 --", "🔥🔥", "../../.env", "   iphone   15   "]:
        r = search(client, q=q)
        assert r.status_code == 200, q
        assert "<script>" not in r.json()["query"] or r.json()["query"] == q  # devolvido como dado JSON


def test_empty_results(client, net):
    net.google_body = {"error": "Google hasn't returned any results for this query."}
    d = search(client, q="xyzxyz produto inexistente", stores="google").json()
    assert d["products"] == []
    assert d["stores"][0]["status"] == "ok"
    assert len(d["popular"]) == 8 and not any(s["found"] for s in d["popular"])


# ---------------- Filtros na API ----------------

def test_used_and_accessory_hidden_by_default(client):
    d = search(client, stores="google").json()
    titles = [p["title"] for p in d["products"]]
    assert not any("usado" in t.lower() for t in titles)
    assert not any("Ponteiras" in t for t in titles)
    assert "Mouse gamer" not in titles
    d2 = search(client, stores="google", used="true", strict="false").json()
    t2 = [p["title"] for p in d2["products"]]
    assert any("usado" in t.lower() for t in t2) and "Mouse gamer" in t2


def test_javascript_links_dropped(client):
    d = search(client, stores="google", strict="false", used="true").json()
    assert all(p["url"].startswith(("https://", "http://")) for p in d["products"])
    assert not any("javascript" in dump(p).lower() for p in d["products"])


def test_products_without_price_ignored(client):
    d = search(client, stores="google", strict="false", used="true").json()
    assert "Fone JBL sem preço" not in [p["title"] for p in d["products"]]


def test_duplicates_removed(client, net, monkeypatch):
    from tests import conftest
    orig = conftest.google_items
    monkeypatch.setattr(conftest, "google_items", lambda q: orig(q) + orig(q)[:1] + [
        {**orig(q)[0], "source": "MAGALU", "title": "fone jbl tune 510bt"}])
    d = search(client, stores="google").json()
    keys = [(p["store"].lower(), p["title"].lower(), p["price"]) for p in d["products"]]
    assert len(keys) == len(set(keys))


# ---------------- Google Shopping: lojas prioritárias, cota, cache ----------------

def test_priority_stores_fetched_and_filtered(client, net):
    d = search(client, stores="google").json()
    qs = sorted(c.url.params["q"].lower() for c in net.google_calls)
    assert qs == ["fone jbl", "fone jbl aliexpress", "fone jbl mercado livre", "fone jbl shopee"]
    stores = {p["store"] for p in d["products"]}
    assert "Shopee" in stores and "AliExpress" in stores
    assert "Loja Qualquer" not in stores  # de busca extra só entra a loja-alvo
    pop = {s["name"]: s for s in d["popular"]}
    assert pop["Shopee"]["found"] and pop["AliExpress"]["price"] == 60.0  # ponteira de R$ 7,50 filtrada


def test_google_cache_avoids_second_call(client, net):
    search(client, stores="google")
    n = len(net.google_calls)
    main._cache.clear()  # força passar pelo cache próprio do Google
    search(client, stores="google", q="  FONE   jbl ")
    assert len(net.google_calls) == n


def test_daily_budget(client, net, monkeypatch):
    monkeypatch.setenv("SERPAPI_DAILY_BUDGET", "2")
    d = search(client, stores="google").json()
    assert len(net.google_calls) == 2  # principal + 1 extra
    d = search(client, stores="google", q="outra coisa").json()
    assert d["stores"][0]["status"] == "quota"
    assert len(net.google_calls) == 2


def test_no_key(client, net, monkeypatch):
    monkeypatch.setenv("SERPAPI_KEY", "")
    d = search(client, stores="google").json()
    assert d["stores"][0]["status"] == "config" and not net.google_calls


@pytest.mark.parametrize("status,expected", [(401, "config"), (429, "quota"), (500, "error"), (503, "error")])
def test_google_errors_mapped(client, net, status, expected):
    net.google_status = status
    d = search(client, stores="google").json()
    assert d["stores"][0]["status"] == expected


# ---------------- Segurança ----------------

def test_key_never_in_responses(client, net):
    for status in (200, 401, 429, 500):
        net.google_status = status
        main._cache.clear(); google_shopping._cache.clear()
        r = search(client, q=f"teste {status}")
        assert FAKE_KEY not in r.text
    for path in ["/", "/api/stores", "/static/app.js", "/static/app.css"]:
        assert FAKE_KEY not in client.get(path).text


def test_key_never_in_logs(client, net, caplog):
    caplog.set_level(logging.INFO)
    for h in logging.getLogger().handlers:
        h.addFilter(RedactingFilter())
    net.google_status = 500
    search(client)

    def boom(req):
        raise httpx.ConnectError(f"falhou {req.url}", request=req)
    net.handler = boom
    main._cache.clear(); google_shopping._cache.clear()
    search(client, q="outra")
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "google falhou" in text
    assert FAKE_KEY not in text


def test_error_messages_are_generic(client, net):
    net.google_status = 500
    s = search(client, stores="google").json()["stores"][0]
    assert s["error"] == main.PUBLIC_ERRORS["error"]
    assert "serpapi" not in dump(s).lower()


@pytest.mark.parametrize("path", [
    "/static/../.env", "/static/..%2f..%2f.env", "/static/%2e%2e/%2e%2e/.env", "/.env", "/static/../../.env",
    "/static/..\\..\\.env", "/static/../app/config.py", "/.git/config", "/static/.env",
])
def test_no_path_traversal(client, path):
    r = client.get(path)
    assert FAKE_KEY not in r.text
    assert "SERPAPI_KEY" not in r.text
    assert r.status_code in (404, 400, 405) or r.headers.get("content-type", "").startswith("text/html")


def test_security_headers(client):
    for path in ["/", "/api/stores", "/static/app.js"]:
        h = client.get(path).headers
        assert "script-src 'self'" in h["content-security-policy"]
        assert h["x-frame-options"] == "DENY"
        assert h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "no-referrer"
    assert client.get("/api/stores").headers["cache-control"] == "no-store"


def test_docs_disabled(client):
    for p in ["/docs", "/redoc", "/openapi.json"]:
        assert client.get(p).status_code == 404


def test_method_not_allowed(client):
    assert client.post("/api/search?q=abc").status_code == 405
    assert client.delete("/api/stores").status_code == 405


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(main.search_limiter, "limit", 3)
    codes = [search(client, q=f"produto {i}", stores="kabum").status_code for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    # cache não conta no limite
    assert search(client, q="produto 0", stores="kabum").status_code == 200


def test_redact_variants():
    assert FAKE_KEY not in redact(f"https://x?q=1&api_key={FAKE_KEY}&b=2")
    assert FAKE_KEY not in redact(f"erro com a chave {FAKE_KEY} no meio")
    assert "token=***" in redact("https://x?token=abc123")


@pytest.mark.parametrize("url,ok", [
    ("https://a.com/x", True), ("http://a.com", True), ("javascript:alert(1)", False),
    ("JaVaScRiPt:alert(1)", False), ("data:text/html,<script>", False), ("//evil.com", False),
    ("ftp://a.com", False), ("", False), (None, False), ("https://", False), (" javascript:x", False),
    ("vbscript:x", False),
])
def test_safe_url(url, ok):
    assert (safe_url(url) is not None) is ok


def test_cache_bounded(client, monkeypatch):
    monkeypatch.setattr(main, "CACHE_MAX", 5)
    for i in range(12):
        search(client, q=f"produto {i}", stores="kabum")
    assert len(main._cache) <= 5


def test_parallel_requests(client):
    """Vários visitantes ao mesmo tempo não se atrapalham."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(lambda i: search(client, q=f"item {i}", stores="kabum,carrefour").status_code, range(16)))
    assert all(c == 200 for c in codes)


def test_api_requires_header(net):
    from fastapi.testclient import TestClient
    c = TestClient(main.app)  # sem o cabeçalho X-Comparador
    assert c.get("/api/search", params={"q": "fone jbl"}).status_code == 403
    assert c.get("/api/stores").status_code == 403
    assert c.get("/").status_code == 200  # a página continua abrindo
    assert not net.calls  # nada foi buscado


def test_dns_rebinding_blocked(net):
    from fastapi.testclient import TestClient
    c = TestClient(main.app, headers={"X-Comparador": "1", "Host": "evil.example"})
    assert c.get("/api/stores").status_code == 400
    assert c.get("/").status_code == 400


def test_cors_preflight_allowed_origin(client):
    from tests.conftest import PAGES
    r = client.options("/api/search", headers={
        "Origin": PAGES, "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-comparador"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == PAGES
    assert "x-comparador" in r.headers["access-control-allow-headers"].lower()


def test_cors_get_from_pages(client):
    from tests.conftest import PAGES
    r = client.get("/api/stores", headers={"Origin": PAGES})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == PAGES


def test_cors_other_origin_refused(client):
    r = client.options("/api/search", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "x-comparador"})
    assert "access-control-allow-origin" not in r.headers
    r = client.get("/api/stores", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_cors_no_post(client):
    from tests.conftest import PAGES
    r = client.options("/api/search", headers={"Origin": PAGES, "Access-Control-Request-Method": "POST"})
    assert r.status_code == 400
