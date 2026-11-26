"""
Garde-fous en code, appliqués APRÈS la qualification IA et avant le stockage (donc avant
le kit de lancement et la fiche Telegram). Le LLM peut se tromper malgré la consigne:
ces règles ne dépendent pas de lui.

1. Marque ou licence protégée (config.PROTECTED_BRANDS) dans le nom ou les mots-clés
   d'une fiche: note plafonnée à config.GUARD_BRAND_MAX_SCORE (6, sous le seuil
   d'envoi de 7) et risque ajouté. Comparaison sans casse, sans accents, tirets et
   espaces ignorés (« Spider-Man », « spider man », « spiderman »).
2. Sujet Google Trends qui ressemble à un nom de personne (2 à 4 mots, lettres seules,
   hors événements commerciaux de config.GUARD_COMMERCIAL_EVENTS comme Black Friday) sans signal explicite de sortie produit dans le sujet ni dans les titres d'actualité
   liés: note plafonnée à config.GUARD_PERSON_MAX_SCORE (6). Heuristique: un nom de
   produit en 2 mots peut être pris pour une personne, ce qui ne coûte qu'un plafond.
3. Prix estimé (montant le plus élevé du texte unit_economics) au-dessus de
   config.IMPULSE_PRICE_MAX_USD en « Affiliation Rapide »: avertissement sur la fiche
   (les achats impulsifs TikTok se font surtout entre 15 et 80 $). CHF, EUR et USD
   comparés tels quels: ordre de grandeur seulement.
"""
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional

import config
import price_probe

TYPE_AFFILIATION = "Affiliation Rapide"

# Sortie produit explicite (anglais, français, allemand: sujets CH et US)
_RELEASE_RE = re.compile(
    r"\b(release[sd]?|launch(?:es|ed)?|pre-?orders?|on sale|now available|available now|in stores|"
    r"collection|merch(?:andise)?|edition|unveil(?:s|ed)?|sortie|lancement|pr[ée]commande|disponible|"
    r"en vente|erscheint|ver[öo]ffentlicht|vorbestell\w*)\b", re.IGNORECASE)
_NAME_WORD_RE = re.compile(r"^[^\W\d_]+(?:[.'’-][^\W\d_]*)*$")  # « b. », « o'neil », « jean-luc »


def _normalize(text: str) -> str:
    """Minuscules, sans accents, tout ce qui n'est ni lettre ni chiffre devient espace."""
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split()) + " "


def protected_brand(texts: Iterable[str]) -> Optional[str]:
    """Première marque de config.PROTECTED_BRANDS trouvée (mot entier) dans les textes."""
    haystack = " ".join(_normalize(t) for t in texts if t)
    joined = haystack.replace(" ", "")
    for brand in config.PROTECTED_BRANDS:
        words = _normalize(brand)
        if not words.strip():
            continue
        # « spider man » cherché tel quel, et « spiderman » collé (mots composés seulement)
        if words in haystack or (len(words.split()) > 1 and words.replace(" ", "") in joined):
            return brand
    return None


def looks_like_person(title: str) -> bool:
    """« tobey maguire », « courtney b. vance »: 2 à 4 mots faits de lettres seulement.
    Un événement commercial connu (« black friday ») n'est jamais une personne."""
    words = str(title or "").split()
    normalized = _normalize(title)
    if any(_normalize(event) in normalized for event in config.GUARD_COMMERCIAL_EVENTS):
        return False
    return 2 <= len(words) <= 4 and all(_NAME_WORD_RE.match(w) for w in words)


def release_signal(text: str) -> bool:
    return bool(_RELEASE_RE.search(str(text or "")))


def _cap(analysis: Dict[str, Any], limit: int, reason: str) -> bool:
    """Plafonne la note et ajoute la raison aux risques. True si la note a baissé."""
    risks = str(analysis.get("risks") or "").strip()
    if risks.lower() in ("", "aucun", "aucun.", "none"):
        risks = ""
    analysis["risks"] = f"{reason}. {risks}".strip() if risks else f"{reason}."
    if int(analysis.get("score") or 0) > limit:
        print(f"  🛡️ Garde-fou: {reason}, note {analysis['score']}/10 plafonnée à {limit}/10")
        analysis["score"] = limit
        return True
    return False


def check_brand(analysis: Dict[str, Any], fields: List[str]) -> Optional[str]:
    """Règle 1, sur les champs donnés (texte ou liste de textes). Retourne la marque."""
    texts: List[str] = []
    for field in fields:
        value = analysis.get(field)
        texts += [str(v) for v in value] if isinstance(value, list) else [str(value or "")]
    brand = protected_brand(texts)
    if brand:
        _cap(analysis, config.GUARD_BRAND_MAX_SCORE,
             f"Marque ou licence protégée ({brand}): revendeur officiel ou programme d'affiliation "
             "de la marque uniquement")
    return brand


def check_person_topic(analysis: Dict[str, Any], title: str, context: str) -> bool:
    """Règle 2, pour un sujet Google Trends: titre et titres d'actualité liés."""
    if not looks_like_person(title) or release_signal(f"{title}\n{context}"):
        return False
    _cap(analysis, config.GUARD_PERSON_MAX_SCORE,
         "Sujet Google Trends = nom de personne sans sortie produit explicite")
    return True


def estimated_price(unit_economics: str) -> Optional[float]:
    """Montant le plus élevé (CHF, EUR ou USD) du texte unit_economics, ou None."""
    prices = price_probe.extract_prices(unit_economics or "")
    return max(p["amount"] for p in prices) if prices else None


def price_warning(item: Dict[str, Any]) -> str:
    """Règle 3: ligne d'avertissement pour la fiche Telegram (texte brut), ou ""."""
    if item.get("opportunity_type") != TYPE_AFFILIATION:
        return ""
    price = estimated_price(str(item.get("unit_economics") or ""))
    if price is None or price <= config.IMPULSE_PRICE_MAX_USD:
        return ""
    return (f"⚠️ Prix estimé ≈ {price:.0f} $ : au-dessus de {config.IMPULSE_PRICE_MAX_USD:.0f} $, hors de la "
            f"zone d'achat impulsif TikTok ({config.IMPULSE_PRICE_RANGE_USD}), conversion probablement faible")
