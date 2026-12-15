"""Tipos e utilitários compartilhados pelos scrapers."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, asdict, field

import httpx

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
}


@dataclass
class Product:
    store: str
    title: str
    price: float  # menor preço encontrado (ex.: à vista / Pix)
    url: str
    image: str | None = None
    regular_price: float | None = None  # preço "cheio", se diferente
    installments: str | None = None
    seller: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class StoreBlocked(Exception):
    """A loja recusou a requisição (anti-bot, 403, captcha...)."""


class NotConfigured(Exception):
    """A fonte precisa de configuração (ex.: chave de API no .env)."""


class QuotaExceeded(Exception):
    """O orçamento de chamadas da fonte acabou por hoje."""


class Scraper:
    name: str = "base"
    label: str = "Base"
    homepage: str = ""

    async def search(self, client: httpx.AsyncClient, query: str, limit: int) -> list[Product]:
        raise NotImplementedError


def parse_brl(text: str | None) -> float | None:
    """'R$ 3.499,00' -> 3499.0"""
    if not text:
        return None
    m = re.search(r"\d[\d.]*(?:,\d{1,2})?", text.replace("\xa0", " "))
    if not m:
        return None
    try:
        return float(m.group(0).replace(".", "").replace(",", "."))
    except ValueError:
        return None


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


USED_WORDS = ("usado", "recondicionado", "seminovo", "vitrine", "open box", "openbox", "refurbished")


# Lojas que vendem basicamente itens usados / recondicionados.
USED_STORES = ("enjoei", "olx", "trocafone", "back market", "backmarket", "mercado usado", "brechó")


def is_used(title: str, store: str = "") -> bool:
    t = normalize(title)
    s = normalize(store)
    return any(w in t for w in USED_WORDS) or any(normalize(u) in s for u in USED_STORES)


ACCESSORY_WORDS = (
    "capa", "capinha", "case", "pelicula", "ponteira", "ponteiras", "almofada", "almofadas", "espuma",
    "suporte", "cabo", "carregador", "adaptador", "protetor", "estojo", "bolsa", "skin", "adesivo",
    "substituicao", "reposicao", "peca", "pecas", "controle remoto", "kit de", "borracha", "tampa",
)


def is_accessory(title: str, query: str) -> bool:
    """Acessório para o produto buscado (ex.: 'Capa para iPhone 15'), quando a busca não pediu acessório."""
    t, q = normalize(title), normalize(query)
    words = [w for w in ACCESSORY_WORDS if w not in q]
    first = " ".join(t.split()[:3])
    # Começa com palavra de acessório ("Capa ...", "Ponteiras de silicone ...")
    if any(first.startswith(w) or f" {w} " in f" {first} " for w in words):
        return True
    # "... para fone JBL", "... compatível com iPhone"
    first_word = q.split()[0] if q else ""
    return bool(first_word) and any(f"{p} {first_word}" in t for p in ("para", "compativel com"))


def _has_number_word(w: str, text: str) -> bool:
    """'50' casa com 'tv 50 4k' e '50pol', mas não com 'h5000f'."""
    return re.search(rf"(?<![0-9]){re.escape(w)}(?![0-9])", text) is not None


def matches_query(title: str, query: str) -> bool:
    """Mantém só produtos cujo título contém todas as palavras da busca."""
    t = normalize(title)
    words = t.split()
    tokens = set(words)
    pairs = {a + b for a, b in zip(words, words[1:])}  # "128 gb" casa com "128gb"

    def ok(w: str) -> bool:
        if w in tokens or w in pairs:
            return True
        if any(c.isdigit() for c in w):
            return _has_number_word(w, t)
        if len(w) > 3 and w in t:  # "fone" casa com "fones"
            return True
        # "rtx" casa com "rtx4060"
        return any(tok.startswith(w) and tok[len(w):len(w) + 1].isdigit() for tok in tokens)

    return all(ok(w) for w in normalize(query).split())
