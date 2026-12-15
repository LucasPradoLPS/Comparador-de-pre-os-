"""Registro das lojas. Para adicionar uma loja, crie um Scraper e inclua aqui."""
from .amazon import AmazonScraper
from .base import NotConfigured, Product, QuotaExceeded, Scraper, StoreBlocked
from .carrefour import CarrefourScraper
from .google_shopping import GoogleShoppingScraper
from .kabum import KabumScraper

SCRAPERS: dict[str, Scraper] = {
    s.name: s
    for s in (GoogleShoppingScraper(), KabumScraper(), AmazonScraper(), CarrefourScraper())
}

__all__ = ["SCRAPERS", "NotConfigured", "Product", "QuotaExceeded", "Scraper", "StoreBlocked"]
