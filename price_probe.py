"""
Prix réels constatés, sans coût d'API (DuckDuckGo via ddgs, gratuit).

Le produit n'est nommé par l'IA que dans l'appel qui calcule aussi unit_economics.
Pour ne pas payer un second appel, la recherche part du texte disponible AVANT
l'analyse: légende TikTok (hashtags, mentions et liens retirés) ou titre de la
tendance. Les prix en CHF, EUR et USD visibles dans les titres et extraits des
résultats sont ajoutés au texte envoyé au QUALIFIER, avec le site d'origine et la
mention « non vérifiés »: ils peuvent concerner une variante ou un autre produit.

Aucun résultat, moteur en échec ou ddgs absent: liste vide, l'analyse continue
comme avant (estimation). Jamais appelé en dry-run.
"""
import re
import urllib.parse
from typing import Any, Dict, List

import config
import scrapers

# Montant: « 1,299.00 », « 1.299,00 », « 1’299 », « 29.99 », « 29,99 », « 49 »
_AMOUNT = r"(\d{1,3}(?:[.,’' ]\d{3})+(?:[.,]\d{1,2})?|\d{1,6}(?:[.,]\d{1,2})?)(?![\d.,]?\d)"
_PATTERNS = [
    ("CHF", re.compile(r"(?<![A-Za-z])(?:CHF|SFr\.?|Fr\.)\s?" + _AMOUNT)),
    ("CHF", re.compile(_AMOUNT + r"\s?(?:CHF|SFr)(?![A-Za-z])")),
    ("EUR", re.compile(r"(?:€|(?<![A-Za-z])EUR)\s?" + _AMOUNT)),
    ("EUR", re.compile(_AMOUNT + r"\s?(?:€|EUR(?![A-Za-z]))")),
    ("USD", re.compile(r"(?:(?<![A-Za-z])US)?\$\s?" + _AMOUNT)),
    ("USD", re.compile(r"(?<![A-Za-z])USD\s?" + _AMOUNT)),
    ("USD", re.compile(_AMOUNT + r"\s?USD(?![A-Za-z])")),
    ("USD", re.compile(_AMOUNT + r"\s?\$")),                       # « 800 $ » (écriture française)
]
_URL_RE = re.compile(r"https?://\S+")
_TAG_RE = re.compile(r"[#@][\w.]+")
_WORD_RE = re.compile(r"[^\W\d_][\w'’-]*")


def parse_amount(text: str) -> float:
    """« 1,299.00 » -> 1299.0, « 29,99 » -> 29.99, « 1’299 » -> 1299.0."""
    decimals = re.search(r"[.,](\d{1,2})$", text)
    integer = text[:decimals.start()] if decimals else text
    value = float(re.sub(r"\D", "", integer) or "0")
    return value + (float("0." + decimals.group(1)) if decimals else 0.0)


def extract_prices(text: str) -> List[Dict[str, Any]]:
    """Prix (montant, devise) trouvés dans un texte, dans l'ordre, sans doublon."""
    found, seen = [], set()
    for currency, pattern in _PATTERNS:
        for match in pattern.finditer(text or ""):
            amount = parse_amount(match.group(1))
            if not config.PRICE_MIN_AMOUNT <= amount <= config.PRICE_MAX_AMOUNT:
                continue
            key = (round(amount, 2), currency)
            if key not in seen:
                seen.add(key)
                found.append({"start": match.start(), "amount": round(amount, 2), "currency": currency})
    found.sort(key=lambda p: p["start"])
    return [{"amount": p["amount"], "currency": p["currency"]} for p in found]


def query_from_text(text: str) -> str:
    """Requête de recherche: liens, #hashtags et @mentions retirés, 8 premiers mots.
    Vide si moins de 2 mots (pas de recherche)."""
    words = _WORD_RE.findall(_TAG_RE.sub(" ", _URL_RE.sub(" ", text or "")))
    return " ".join(words[:8]) if len(words) >= 2 else ""


def _domain(url: str) -> str:
    host = urllib.parse.urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _search(query: str) -> List[Dict[str, Any]]:
    """Moteurs ddgs dans l'ordre de config.DDG_BACKENDS, premier moteur qui répond. Toute
    erreur est avalée: la recherche de prix ne doit jamais bloquer l'analyse."""
    for engine in scrapers._ddg_engines():
        try:
            with scrapers.DDGS() as ddgs:
                rows = list(ddgs.text(query, region="wt-wt", safesearch="off",
                                      max_results=config.PRICE_SEARCH_RESULTS, backend=engine))
        except Exception:
            continue
        if rows:
            return rows
    return []


def lookup(text: str) -> Dict[str, Any]:
    """{"query": requête, "prices": [{"amount", "currency", "domain"}...]} au plus
    config.PRICE_MAX_RESULTS prix. Rien si la recherche est désactivée ou impossible."""
    query = query_from_text(text)
    if not config.PRICE_LOOKUP or not query or scrapers.DDGS is None:
        return {"query": query, "prices": []}
    query = f"{query} price"
    prices, seen = [], set()
    for row in _search(query):
        domain = _domain(row.get("href") or "")
        for price in extract_prices(f"{row.get('title') or ''} {row.get('body') or ''}"):
            key = (price["amount"], price["currency"], domain)
            if key not in seen:
                seen.add(key)
                prices.append({**price, "domain": domain or "?"})
    prices = prices[:config.PRICE_MAX_RESULTS]
    print(f"  💲 Prix constatés (DuckDuckGo, « {query} »): "
          + (", ".join(format_price(p) for p in prices) if prices else "aucun"))
    return {"query": query, "prices": prices}


def format_price(price: Dict[str, Any]) -> str:
    return f"{price['amount']:.2f} {price['currency']} ({price['domain']})"


def prices_context(result: Dict[str, Any]) -> str:
    """Section ajoutée au texte envoyé au QUALIFIER. Vide sans prix."""
    if not result.get("prices"):
        return ""
    lines = "\n".join(f"- {format_price(p)}" for p in result["prices"])
    return (f"PRIX CONSTATÉS (résultats de recherche pour « {result['query']} », non vérifiés, "
            f"peuvent concerner une variante ou un autre produit):\n{lines}\n"
            "Consigne: si ces prix correspondent manifestement au produit, base unit_economics "
            "dessus et écris « prix constaté »; sinon écris « estimation ».")
