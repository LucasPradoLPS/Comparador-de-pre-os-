"""Leitura das páginas das lojas e filtros de relevância."""
import asyncio

import httpx
import pytest

from app.popular import popular_summary
from app.scrapers.amazon import AmazonScraper
from app.scrapers.base import is_accessory, is_used, matches_query, normalize, parse_brl
from app.scrapers.carrefour import CarrefourScraper
from app.scrapers.kabum import KabumScraper
from tests.conftest import FIX


def run_scraper(scraper, fixture, status=200, query="iphone 15", limit=30):
    async def handler(req):
        return httpx.Response(status, content=(FIX / fixture).read_bytes() if fixture else b"")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await scraper.search(c, query, limit)
    return asyncio.run(go())


@pytest.mark.parametrize("scraper,fixture", [
    (KabumScraper(), "kabum.html"), (AmazonScraper(), "amazon.html"), (CarrefourScraper(), "carrefour.html")])
def test_parsers_return_valid_products(scraper, fixture):
    items = run_scraper(scraper, fixture)
    assert items, "nenhum produto lido"
    for p in items:
        assert p.title.strip()
        assert 1 < p.price < 100_000
        assert p.url.startswith("https://")
        assert p.regular_price is None or p.regular_price > p.price


def test_amazon_no_duplicate_asins():
    urls = [p.url for p in run_scraper(AmazonScraper(), "amazon.html")]
    assert len(urls) == len(set(urls))


def test_limit_is_respected():
    assert len(run_scraper(AmazonScraper(), "amazon.html", limit=5)) == 5


@pytest.mark.parametrize("scraper", [KabumScraper(), AmazonScraper(), CarrefourScraper()])
def test_blocked_store_raises_storeblocked(scraper):
    from app.scrapers.base import StoreBlocked
    with pytest.raises(StoreBlocked):
        run_scraper(scraper, None, status=403)


@pytest.mark.parametrize("scraper", [KabumScraper(), AmazonScraper(), CarrefourScraper()])
def test_layout_change_returns_empty_or_blocked(scraper):
    """Página sem produtos (layout mudou) não pode quebrar o servidor."""
    from app.scrapers.base import StoreBlocked

    async def handler(req):
        return httpx.Response(200, content=b"<html><body>nada aqui</body></html>")

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await scraper.search(c, "x", 10)
    try:
        assert asyncio.run(go()) == []
    except StoreBlocked:
        pass


@pytest.mark.parametrize("text,value", [
    ("R$ 3.499,00", 3499.0), ("R$\xa040,94", 40.94), ("R$ 7", 7.0), ("1.234.567,89", 1234567.89),
    ("", None), (None, None), ("grátis", None)])
def test_parse_brl(text, value):
    assert parse_brl(text) == value


@pytest.mark.parametrize("title,query,ok", [
    ("Apple iPhone 15 (128 GB) - Azul", "iphone 15 128gb", True),
    ("Iphone 15 Apple, 128GB", "iphone 15 128gb", True),
    ("Apple iPhone 15 Plus (256 GB)", "iphone 15 128gb", False),
    ("Fritadeira Air Fryer Mondial", "AIR FRYER", True),
    ("Açaí em pó", "acai", True),
    ("Fones de ouvido JBL", "fone jbl", True),
    ("iPhone 14", "iphone 15", False),
    ("RTX 4060 Ti", "rtx 4060", True),
    ("Placa de vídeo RTX4060", "rtx 4060", True),
    ("Placa de vídeo RTX 3060", "rtx 4060", False),
    ("Samsung Smart TV 32\" HD H5000F", "smart tv 50", False),
    ("Smart TV 50\" 4K Samsung", "smart tv 50", True),
    ("Smart TV 50pol LG", "smart tv 50", True),
    ("iPhone 15 128 GB", "iphone 15 128gb", True),
    ("iPhone 150", "iphone 15", False),
    ("Monitor 27 polegadas 144hz", "monitor 144hz", True),
])
def test_matches_query(title, query, ok):
    assert matches_query(title, query) is ok


@pytest.mark.parametrize("title,query,acc", [
    ("Capa para iPhone 15", "iphone 15", True),
    ("Capa iPhone 15", "capa iphone 15", False),
    ("Película de vidro iPhone 15", "iphone 15", True),
    ("Suporte de parede para Smart TV 50", "smart tv 50", True),
    ("Smart TV 50 Samsung", "smart tv 50", False),
    ("Cabo USB-C para iPhone 15", "iphone 15", True),
    ("Kit de limpeza para notebook", "notebook", True),
    ("Fone JBL para corrida", "fone jbl", False),
    ("Notebook Dell Inspiron com capa de brinde", "notebook dell", False),
    ("Carregador portátil 20000mAh", "carregador portatil", False),
])
def test_is_accessory(title, query, acc):
    assert is_accessory(title, query) is acc


@pytest.mark.parametrize("title,store,used", [
    ("iPhone 15 Usado", "Loja", True), ("Recondicionado - Notebook", "KaBuM!", True),
    ("Iphone 15 Vitrine", "Carrefour", True), ("iPhone 15", "Enjoei.com", True),
    ("iPhone 15", "Back Market", True), ("iPhone 15 Novo", "Magalu", False),
])
def test_is_used(title, store, used):
    assert is_used(title, store) is used


def test_normalize():
    assert normalize("  Açaí  PRO-Max! ") == "acai pro max"


def test_popular_summary_prices_and_links():
    products = [
        {"store": "Mercado Livre", "price": 10.0, "title": "a", "url": "https://ml/a"},
        {"store": "mercadolivre.com.br", "price": 20.0, "title": "b", "url": "https://ml/b"},
        {"store": "Amazon.com.br - Retail", "price": 15.0, "title": "c", "url": "https://amz/c"},
    ]
    out = {s["name"]: s for s in popular_summary("fone jbl", products)}
    assert out["Mercado Livre"]["price"] == 10.0
    assert out["Amazon"]["found"] and out["Amazon"]["price"] == 15.0
    assert not out["Shopee"]["found"] and "keyword=fone+jbl" in out["Shopee"]["url"]
    assert out["AliExpress"]["url"].startswith("https://pt.aliexpress.com/w/wholesale-fone-jbl")
    names = [s["name"] for s in popular_summary("fone jbl", products)]
    assert names[:2] == ["Mercado Livre", "Amazon"]  # com preço primeiro, mais barato antes


def test_popular_links_with_odd_query():
    for s in popular_summary('açaí "c++" <script>', []):
        assert s["url"].startswith("https://")
        assert "<" not in s["url"] and '"' not in s["url"] and " " not in s["url"]
