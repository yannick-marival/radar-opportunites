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
   config.IMPULSE_PRICE_MAX_USD en « Affiliation Rapide »: frein affiché dans la ligne
   Risques de la fiche (les achats impulsifs TikTok se font surtout entre 15 et 80 $).
   CHF, EUR et USD comparés tels quels: ordre de grandeur seulement.
4. Disponibilité « US uniquement » (précommande, édition limitée ou vente réservée aux
   États-Unis, non affiliable en Europe): note plafonnée à config.GUARD_US_ONLY_MAX_SCORE (6).
5. Marge (CFO), fiches e-commerce: prix estimé < config.CFO_MIN_PRICE_USD (10 $, gadget dont la
   commission fait quelques centimes) ou disponibilité EU/CH non vérifiée (ni « Achetable EU/CH »
   ni « US uniquement », déjà plafonnée par la règle 4): note plafonnée à config.GUARD_MARGIN_MAX_SCORE (6).
7. Gain minime, fiches « Affiliation Rapide » et « E-commerce Physique » (--ecommerce et
   --trends): gain estimé par vente (estimated_gain: borne haute des montants après le
   dernier « soit » ou « marge » de unit_economics) < config.GUARD_MIN_GAIN_PER_SALE (2):
   note plafonnée à config.GUARD_LOW_GAIN_MAX_SCORE (6). Gain illisible ou « Inconnu »:
   rien n'est plafonné (on n'invente pas de chiffre).
6. Modèle d'affaires: « Potentiel Boutique » si la marge nette prudente (net_margin_chf) dépasse
   config.BOUTIQUE_MIN_NET_MARGIN_CHF (12 CHF) ET que le marché CH/FR est vierge, sinon
   « Affiliation rapide ». Affiché sur la fiche, ne change pas la note.

risk_line() fusionne tout en UNE ligne pour la fiche: « ✅ Risques : Aucun blocage… »
seulement si rien ne bloque ET que le produit est déclaré achetable en Europe/Suisse.
"""
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional

import config
import price_probe

TYPE_AFFILIATION = "Affiliation Rapide"
AVAILABLE_EU = "Achetable EU/CH"
US_ONLY = "US uniquement"
US_ONLY_REASON = "Disponible aux États-Unis uniquement (précommande ou édition limitée non affiliable en Europe)"
UNVERIFIED_EU = "Disponibilité EU/CH non vérifiée"
BUSINESS_BOUTIQUE = "🏪 Potentiel Boutique"
BUSINESS_AFFILIATION = "⚡ Affiliation rapide"
NO_BLOCKER = "✅ Risques : Aucun blocage (achetable EU/CH, sans marque protégée)"
_NO_RISK = ("", "aucun", "none", "aucun risque")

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


def _no_risk(text: str) -> bool:
    return str(text or "").strip().rstrip(".").strip().lower() in _NO_RISK


def _cap(analysis: Dict[str, Any], limit: int, reason: str) -> bool:
    """Plafonne la note et ajoute la raison aux risques. True si la note a baissé."""
    risks = str(analysis.get("risks") or "").strip()
    if _no_risk(risks):
        risks = ""
    analysis["risks"] = f"{reason}. {risks}".strip() if risks else f"{reason}."
    if float(analysis.get("score") or 0) > limit:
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


def check_availability(analysis: Dict[str, Any]) -> bool:
    """Règle 4: « US uniquement » -> note plafonnée, raison ajoutée aux risques."""
    if analysis.get("availability_eu") != US_ONLY:
        return False
    _cap(analysis, config.GUARD_US_ONLY_MAX_SCORE, US_ONLY_REASON)
    return True


def check_margin(analysis: Dict[str, Any]) -> bool:
    """Règle 5. True si au moins un plafond s'applique (même si la note était déjà basse)."""
    capped = False
    price = estimated_price(str(analysis.get("unit_economics") or ""))
    if price is not None and price < config.CFO_MIN_PRICE_USD:
        _cap(analysis, config.GUARD_MARGIN_MAX_SCORE,
             f"Prix estimé ≈ {price:.2f} $, sous {config.CFO_MIN_PRICE_USD:.0f} $: commission ou marge trop faible")
        capped = True
    if analysis.get("availability_eu") not in (AVAILABLE_EU, US_ONLY):
        _cap(analysis, config.GUARD_MARGIN_MAX_SCORE, UNVERIFIED_EU)
        capped = True
    return capped


def _margin(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def business_model(analysis: Dict[str, Any]) -> str:
    """Règle 6: libellé « Potentiel Boutique » ou « Affiliation rapide », avec la raison."""
    margin = _margin(analysis.get("net_margin_chf"))
    if margin > config.BOUTIQUE_MIN_NET_MARGIN_CHF and analysis.get("ch_fr_market_untapped") is True:
        return f"{BUSINESS_BOUTIQUE} (marge nette ≈ {margin:.0f} CHF, marché CH/FR vierge)"
    return BUSINESS_AFFILIATION


_GAIN_KEY_RE = re.compile(r"\b(?:soit|marge)\b", re.IGNORECASE)
_GAIN_AMOUNT_RE = re.compile(r"(\d+(?:[.,]\d+)?)(?!\s*[.,]?\d)(?!\s*%)")
GAIN_TYPES = (TYPE_AFFILIATION, "E-commerce Physique")


def estimated_gain(unit_economics: str, prudent: bool = False) -> Optional[float]:
    """Gain par vente: plus grand montant du dernier passage, après « soit » ou « marge », qui
    contient un montant (« soit 0,6-1 CHF de marge nette par vente » -> 1.0, « marge nette
    prudente 30-35 CHF » -> 35.0). None si le texte commence par « Inconnu » ou ne donne pas
    de gain lisible. prudent=True: borne basse de la fourchette (0,6-1 CHF -> 0.6)."""
    text = str(unit_economics or "").strip()
    keys = list(_GAIN_KEY_RE.finditer(text))
    if not keys or text.lower().startswith("inconnu"):
        return None
    ends = [k.start() for k in keys[1:]] + [len(text)]
    for key, end in reversed(list(zip(keys, ends))):
        amounts = [float(a.replace(",", ".")) for a in _GAIN_AMOUNT_RE.findall(text[key.end():end])]
        if amounts:
            return min(amounts) if prudent else max(amounts)
    return None


def check_low_gain(analysis: Dict[str, Any]) -> bool:
    """Règle 7. True si la note a été plafonnée pour un gain par vente trop faible."""
    if analysis.get("opportunity_type") not in GAIN_TYPES:
        return False
    gain = estimated_gain(str(analysis.get("unit_economics") or ""))
    if gain is None or gain >= config.GUARD_MIN_GAIN_PER_SALE:
        return False
    return _cap(analysis, config.GUARD_LOW_GAIN_MAX_SCORE,
                f"Gain estimé ≈ {gain:.2f} par vente, sous {config.GUARD_MIN_GAIN_PER_SALE:.0f} CHF: "
                "trop faible pour le temps de publication")


def estimated_price(unit_economics: str) -> Optional[float]:
    """Montant le plus élevé (CHF, EUR ou USD) du texte unit_economics, ou None."""
    prices = price_probe.extract_prices(unit_economics or "")
    return max(p["amount"] for p in prices) if prices else None


def price_warning(item: Dict[str, Any]) -> str:
    """Règle 3: frein « prix » (texte brut) pour la ligne Risques, ou ""."""
    if item.get("opportunity_type") != TYPE_AFFILIATION:
        return ""
    price = estimated_price(str(item.get("unit_economics") or ""))
    if price is None or price <= config.IMPULSE_PRICE_MAX_USD:
        return ""
    return (f"prix estimé ≈ {price:.0f} $, au-dessus de {config.IMPULSE_PRICE_MAX_USD:.0f} $ "
            f"(achat impulsif TikTok : {config.IMPULSE_PRICE_RANGE_USD})")


def risk_line(item: Dict[str, Any], brand_fields: Iterable[str]) -> str:
    """UNE ligne Risques pour la fiche (texte brut): tous les freins séparés par « · »,
    ou NO_BLOCKER si rien ne bloque et que le produit est achetable en Europe/Suisse."""
    blockers: List[str] = []
    risks = " ".join(str(item.get("risks") or "").split())
    if not _no_risk(risks):
        blockers.append(risks.rstrip("."))
    texts: List[str] = []
    for field in brand_fields:
        value = item.get(field)
        texts += [str(v) for v in value] if isinstance(value, list) else [str(value or "")]
    brand = protected_brand(texts)
    if brand and brand not in risks:                       # ancienne fiche, avant les garde-fous
        blockers.append(f"marque protégée ({brand})")
    price = price_warning(item)
    if price:
        blockers.append(price)
    availability = item.get("availability_eu")
    if availability == US_ONLY and "États-Unis uniquement" not in risks:
        blockers.append("disponible aux États-Unis uniquement")
    elif availability != AVAILABLE_EU and availability != US_ONLY and UNVERIFIED_EU.lower() not in risks.lower():
        blockers.append("disponibilité EU/CH non vérifiée")
    return "⚠️ Risques : " + " · ".join(blockers) if blockers else NO_BLOCKER
