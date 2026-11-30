"""
Note finale publiée (/10) calculée en code à partir de critères économiques, pour les
fiches produit (« Affiliation Rapide » et « E-commerce Physique », --ecommerce et --trends).
La note du LLM n'est plus qu'un indice parmi d'autres dans la force de la demande; le LLM
garde l'angle, le script, la voix off et l'avis qualitatif sur les risques.

Six critères notés de 1 à 10, pondérés (somme des poids = 1, la note reste sur 10):
1. Marge nette estimée (30 %): gain par vente lu dans unit_economics, BORNE BASSE de la
   fourchette (guardrails.estimated_gain prudent: « 2-4,5 CHF » -> 2). Illisible -> 1. Sous MARGIN_HARD_CAP_CHF (4 CHF) OU illisible
   (mauvaise jusqu'à preuve du contraire), la note finale est plafonnée à HARD_CAP_SCORE (5).
2. Panier moyen (10 %): prix estimé (montant le plus élevé de unit_economics et de
   availability_detail). < 30: 2; 30-60: 5; 60-100: 7; 100-150: 9; > PRICE_IMPULSE_MAX (150): 7
   (hors achat impulsif organique). Inconnu: 2. Poids bas: en affiliation la marge est un
   pourcentage du prix, le prix compterait deux fois.
3. Force de la demande (25 %): volume de la source (likes, points, recherches), intention
   d'achat (commentaires « lien / prix / où acheter » ou preuve citée par le LLM) et note du
   LLM (composante mineure, 30 %). Note < DEMAND_MIN_NOTE (5): note finale plafonnée à
   DEMAND_CAP_SCORE (6), sous le seuil d'envoi (produit cher sans demande réelle).
4. Concurrence FR/CH/BE (15 %): avis du LLM (competition_fr_ch_be) et heuristiques
   (ch_fr_market_untapped, indice Google Suggest US vs CH/FR, mots de saturation dans
   arbitrage_ch_fr). Très saturé 2, saturé 4, modéré 6, faible 8, quasi inexistant 10.
   Rien de connu: 4 (prudence: on suppose le marché occupé).
5. Facilité EU/CH (10 %): logique de guardrails (availability_eu). « US uniquement » ou
   disponibilité non vérifiée: produit ÉLIMINÉ, note finale 1, sans calcul. Achetable:
   correct 6 (AliExpress, revendeur non précisé), bon 8 (Amazon FR/DE, grande enseigne
   européenne), excellent 10 (enseigne suisse: Galaxus, Digitec, Brack...).
6. Durée de vie probable (10 %): avis du LLM (lifespan) et type de produit (sujet Google
   Trends ou fête = court, catégorie du quotidien = durable). Flash < 7 jours 2; 1-3 semaines
   5; 3-6 semaines 7; > 6 semaines ou evergreen 9. Rien de connu: 5.

Note finale = somme(note x poids), arrondie à une décimale, entre 1 et 10, puis plafonds durs
(marge, demande).
Les garde-fous de guardrails.py (marque, personne, gain minime...) s'appliquent ensuite.
Chaque calcul est journalisé sur une ligne JSON « SCORE_JSON {...} » pour le débogage.
"""
import json
import re
import unicodedata
from typing import Any, Dict, Iterable, List, Optional, Tuple

import guardrails

WEIGHTS = {"marge": 0.30, "panier": 0.10, "demande": 0.25, "concurrence": 0.15,
           "facilite_eu_ch": 0.10, "duree_de_vie": 0.10}
MARGIN_HARD_CAP_CHF = 4.0
HARD_CAP_SCORE = 5.0
DEMAND_MIN_NOTE = 5.0
DEMAND_CAP_SCORE = 6.0
PRICE_IMPULSE_MAX = 150.0
ELIMINATED_SCORE = 1.0
SCORED_TYPES = guardrails.GAIN_TYPES          # fiches produit uniquement (pas Micro-SaaS)
LLM_DEMAND_SHARE = 0.30                       # part de la note LLM dans la force de la demande

# Valeurs attendues des champs LLM facultatifs (llm_client.MONETIZATION_FIELDS)
COMPETITION_LEVELS = {"tres sature": 2, "sature": 4, "modere": 6, "faible": 8, "quasi inexistant": 10}
LIFESPAN_LEVELS = {"flash": 2, "1-3 semaines": 5, "3-6 semaines": 7, "evergreen": 9}
COMPETITION_UNKNOWN = 4.0
LIFESPAN_UNKNOWN = 5.0

ARBITRAGE_NOTES = {"Vierge en CH/FR (indice)": 10, "Émergent en CH/FR (indice)": 8,
                   "Déjà recherché en CH/FR": 4}   # libellés de trends.ARBITRAGE_*

_SATURATED_RE = re.compile(r"satur|forte concurrence|tres concurrentiel|deja (?:tres |bien )?(?:present|vendu|connu)"
                           r"|nombreux (?:vendeurs|createurs|boutiques)|\bpartout\b")
_UNTAPPED_RE = re.compile(r"vierge|peu de (?:contenu|concurrence|videos|createurs|vendeurs)|quasi absent"
                          r"|aucun (?:createur|vendeur)|inexploite")
_SWISS_SHOP_RE = re.compile(r"\b(?:galaxus|digitec|brack|interdiscount|microspot|manor|fust|migros|coop|ricardo"
                            r"|melectronics)\b")
_EU_SHOP_RE = re.compile(r"\b(?:amazon|fnac|cdiscount|decathlon|ikea|boulanger|darty|zalando|mediamarkt)\b")
_FLASH_RE = re.compile(r"\b(?:black.friday|cyber.monday|halloween|noel|saint.valentin|fete des (?:meres|peres)"
                       r"|paques|coupe du monde|jeux olympiques|soldes|rentree)\b")
_EVERGREEN_RE = re.compile(r"\b(?:cuisine|bureau|rangement|nettoyage|menage|maison|outils?|bricolage|animaux|chiens?"
                           r"|chats?|auto|voiture|sport|fitness|jardin|salle de bain|organis\w*)\b")
_INTENT_RE = re.compile(r"\b(?:lien|prix|ou (?:l |en |le )?(?:acheter|trouver)|achet\w*|command\w*|veulent"
                        r"|cherchent|where to buy|link|price|need this|buy)\b")
_NO_INTENT_RE = re.compile(r"\b(?:aucune?|pas de|personne ne|absence|sans)\b")


def _plain(text: Any) -> str:
    """Minuscules sans accents, ponctuation réduite à des espaces (« Très saturé » -> « tres sature »)."""
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return " ".join(re.sub(r"[^a-z0-9<>+-]+", " ", text.lower()).split())


def _number(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _mean(values: Iterable[Optional[float]]) -> Optional[float]:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def _bracket(value: float, steps: List[Tuple[float, float]], top: float) -> float:
    """Première note dont la borne (exclusive) dépasse value, sinon top."""
    for limit, note in steps:
        if value < limit:
            return note
    return top


# --- Critères -----------------------------------------------------------------------

def margin_chf(item: Dict[str, Any]) -> Optional[float]:
    return guardrails.estimated_gain(str(item.get("unit_economics") or ""), prudent=True)


def note_margin(margin: Optional[float]) -> float:
    if margin is None:
        return 1.0
    return _bracket(margin, [(1, 1), (2, 2), (4, 3), (6, 5), (10, 7), (15, 8), (25, 9)], 10)


def basket_price(item: Dict[str, Any]) -> Optional[float]:
    """Plus grand montant de unit_economics et availability_detail (le prix de vente,
    même si unit_economics ne cite que le gain)."""
    prices = [guardrails.estimated_price(str(item.get(k) or "")) for k in ("unit_economics", "availability_detail")]
    known = [p for p in prices if p is not None]
    return max(known) if known else None


def note_basket(price: Optional[float]) -> float:
    if price is None:
        return 2.0
    if price > PRICE_IMPULSE_MAX:
        return 7.0
    return _bracket(price, [(30, 2), (60, 5), (100, 7)], 9)


def note_demand(item: Dict[str, Any]) -> float:
    """Volume de la source et intention d'achat (70 %), note du LLM (30 %)."""
    if "buy_signals" in item:                              # vidéo TikTok (--ecommerce)
        volume = _bracket(_number(item.get("likes")), [(1000, 2), (5000, 4), (20000, 6), (100000, 8)], 10)
        if item.get("emerging"):                           # vélocité forte malgré peu de likes
            volume = max(volume, 8)
        intent = _bracket(_number(item.get("buy_signals")), [(1, 2), (2, 4), (4, 6), (10, 8)], 10)
    else:                                                  # Reddit, HN, X, Google Trends (--trends)
        volume = _bracket(_number(item.get("points")) + _number(item.get("comments")),
                          [(50, 2), (200, 4), (1000, 6), (5000, 8)], 10)
        proof = _plain(item.get("demand_signal") or item.get("demand_proof"))
        intent = 7.0 if _INTENT_RE.search(proof) and not _NO_INTENT_RE.search(proof) else 3.0
    llm = min(max(_number(item.get("llm_score", item.get("score"))), 1.0), 10.0)
    return (1 - LLM_DEMAND_SHARE) * (volume + intent) / 2 + LLM_DEMAND_SHARE * llm


def _level(value: Any, levels: Dict[str, float]) -> Optional[float]:
    text = _plain(value)
    if not text:
        return None
    # « tres sature » avant « sature »: la clé la plus longue qui ouvre le texte gagne
    for key in sorted(levels, key=len, reverse=True):
        if text.startswith(key):
            return float(levels[key])
    return None


def note_competition(item: Dict[str, Any]) -> float:
    llm = _level(item.get("competition_fr_ch_be"), COMPETITION_LEVELS)
    hints: List[Optional[float]] = []
    if "ch_fr_market_untapped" in item:
        hints.append(8.0 if item.get("ch_fr_market_untapped") is True else 4.0)
    hints.append(ARBITRAGE_NOTES.get(str(item.get("arbitrage") or "")))
    text = _plain(item.get("arbitrage_ch_fr"))
    if _SATURATED_RE.search(text):
        hints.append(3.0)
    elif _UNTAPPED_RE.search(text):
        hints.append(8.0)
    note = _mean([llm, _mean(hints)])
    return COMPETITION_UNKNOWN if note is None else note


def note_eu_ch(item: Dict[str, Any]) -> Optional[float]:
    """None = produit éliminé (US uniquement ou disponibilité non vérifiée)."""
    if item.get("availability_eu") != guardrails.AVAILABLE_EU:
        return None
    detail = _plain(item.get("availability_detail"))
    if _SWISS_SHOP_RE.search(detail):
        return 10.0
    if _EU_SHOP_RE.search(detail):
        return 8.0
    return 6.0


def note_lifespan(item: Dict[str, Any]) -> float:
    llm = _level(item.get("lifespan"), LIFESPAN_LEVELS)
    text = _plain(" ".join(str(item.get(k) or "") for k in
                           ("product_name", "name", "category", "keyword_fr", "title")))
    if item.get("kind") == "evenement":                    # sujet Google Trends: pic de recherches
        hint: Optional[float] = 2.0
    elif _FLASH_RE.search(text):
        hint = 5.0
    elif _EVERGREEN_RE.search(text):
        hint = 9.0
    else:
        hint = None
    note = _mean([llm, hint])
    return LIFESPAN_UNKNOWN if note is None else note


# --- Note finale ----------------------------------------------------------------------

def compute_final_score(opportunity: Dict[str, Any]) -> float:
    """Note finale de 1 à 10 (une décimale). Détail des notes dans score_breakdown()."""
    return score_breakdown(opportunity)["final"]


def score_breakdown(opportunity: Dict[str, Any]) -> Dict[str, Any]:
    margin = margin_chf(opportunity)
    price = basket_price(opportunity)
    eu = note_eu_ch(opportunity)
    result: Dict[str, Any] = {"margin_chf": margin, "price": price,
                              "llm_score": opportunity.get("llm_score", opportunity.get("score")),
                              "notes": None, "capped": False, "eliminated": None}
    if eu is None:
        availability = opportunity.get("availability_eu")
        result["eliminated"] = (guardrails.US_ONLY_REASON if availability == guardrails.US_ONLY
                                else guardrails.UNVERIFIED_EU)
        result["final"] = ELIMINATED_SCORE
        return result
    notes = {"marge": note_margin(margin), "panier": note_basket(price), "demande": note_demand(opportunity),
             "concurrence": note_competition(opportunity), "facilite_eu_ch": eu,
             "duree_de_vie": note_lifespan(opportunity)}
    final = min(max(sum(notes[k] * WEIGHTS[k] for k in WEIGHTS), 1.0), 10.0)
    if (margin is None or margin < MARGIN_HARD_CAP_CHF) and final > HARD_CAP_SCORE:
        final, result["capped"] = HARD_CAP_SCORE, "marge"
    elif notes["demande"] < DEMAND_MIN_NOTE and final > DEMAND_CAP_SCORE:
        final, result["capped"] = DEMAND_CAP_SCORE, "demande"
    result["notes"] = {k: round(v, 2) for k, v in notes.items()}
    result["final"] = round(final, 1)
    return result


def apply(analysis: Dict[str, Any], signals: Optional[Dict[str, Any]] = None, ref: str = "") -> bool:
    """Remplace analysis["score"] (note du LLM, gardée dans analysis["llm_score"]) par la note
    calculée, pour une fiche produit. signals: données de la source (likes, buy_signals,
    points, arbitrage...). Journalise le détail. False (rien changé) pour un autre type."""
    if analysis.get("opportunity_type") not in SCORED_TYPES:
        return False
    analysis.setdefault("llm_score", analysis.get("score"))
    detail = score_breakdown({**(signals or {}), **analysis})
    analysis["score"] = detail["final"]
    log = {"ref": ref, "name": analysis.get("product_name") or analysis.get("name") or "", **detail}
    print("  🧮 SCORE_JSON " + json.dumps(log, ensure_ascii=False, sort_keys=True))
    return True
