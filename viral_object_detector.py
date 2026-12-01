"""
Pré-tri mathématique gratuit des vidéos virales (aucun appel IA), appliqué dans le
pipeline --ecommerce APRÈS ecommerce.prefilter() et AVANT le QUALIFIER Groq: une vidéo
écartée ici ne coûte aucun token.

Règles, dans cet ordre (la première qui rejette l'emporte):
1. Fraîcheur: rejet seulement si l'âge est connu et > 720 h (30 jours). Âge inconnu ou
   invalide (absent, négatif, NaN): gardé, sans signal de vitesse (virale / Early-Bird).
2. Bruit: légende d'actualité, sport, concert, prank, mème, politique, guerre...
   (NOISE_PATTERNS, mots entiers, sans casse): ce n'est pas un objet à vendre.
3. Anti-bots: >= 50 000 vues sans aucun partage, enregistrement ni commentaire: rejet.
4. Candidate si au moins UN signal:
   - virale: likes par heure >= 400 et propagation >= 12 %;
   - Early-Bird: 20 <= likes par heure < 400 et propagation >= 15 %;
   - curiosité acheteuse: >= 1 commentaire qui pose une question d'achat ou dit en vouloir;
   - partages: partages / likes >= 5 %.
   propagation = (partages + enregistrements + commentaires) / likes.
   Assoupli le 2026-11-27 (72 h et 2 questions: 1 vidéo gardée sur 25 sur un vrai run), puis
   le 2026-12-01 (120 h, Early-Bird 50 likes/h et 25 %, partages 8 %: 2 vidéos sur 24).
   Bonus (score seulement): marketplace citée (temu, amazon, aliexpress, shein, tiktok shop).

Confiance « Élevée » si un signal de vitesse (virale ou Early-Bird) ET la curiosité
acheteuse sont réunis, « Moyenne » sinon. Score mathématique sur 10.
Entrées nettoyées: None, texte, négatif ou NaN -> 0; jamais d'exception.
"""
import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

MAX_AGE_HOURS = 720.0
BOT_MIN_VIEWS = 50_000
VIRAL_MIN_LIKES_PER_HOUR = 400.0
VIRAL_MIN_RATIO = 0.12
EARLY_MIN_LIKES_PER_HOUR = 20.0
EARLY_MIN_RATIO = 0.15
MIN_CURIOSITY_HITS = 1
MIN_SHARE_RATIO = 0.05

CONFIDENCE_HIGH = "Élevée"
CONFIDENCE_MEDIUM = "Moyenne"

# Légendes qui ne parlent pas d'un objet à vendre (anglais, français). Pas de « but »
# (français pour goal, mais conjonction anglaise) ni de « match » (« perfect match »).
NOISE_PATTERNS = ["news", "breaking news", "accident", "goal", "goals", "highlights",
                  "concert", "festival", "prank", "meme", "memes", "politics", "election", "war",
                  "actualité", "actualités", "politique", "élection", "guerre"]

# Questions d'acheteurs dans les commentaires (une par commentaire au plus)
CURIOSITY_PATTERNS = ["where to buy", "where can i buy", "where did you get", "where'd you get",
                      "link", "links", "how much", "price", "prices", "what is this called",
                      "what's it called", "name of", "need this", "need one", "want one", "want this",
                      "où acheter", "où l'acheter", "lien", "le lien", "combien", "prix", "c'est quoi",
                      "ça s'appelle",
                      # envie d'achat déclarée (ajouté le 2026-12-01)
                      "need it", "want it", "ordered",
                      "got mine", "add to cart", "j'en veux", "je veux", "commandé",
                      # redirection lien / bio (ajouté le 2026-12-01)
                      "lien stp", "lien svp", "ou acheter", "c'est où", "sur amazon", "référence",
                      "lien en bio", "dans ma bio", "en bio", "sur mon profil", "commente",
                      "link please", "link plz", "where from", "amazon link", "drop the link", "send link",
                      "need the link", "link in bio", "in my bio", "check bio", "comment"]

MARKETPLACES = ["temu", "amazon", "aliexpress", "shein", "tiktok shop"]


def _words_re(words: Iterable[str]) -> re.Pattern:
    alternatives = sorted((re.escape(w) for w in words), key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(alternatives) + r")(?!\w)", re.IGNORECASE)


_NOISE_RE = _words_re(NOISE_PATTERNS)
_CURIOSITY_RE = _words_re(CURIOSITY_PATTERNS)
_MARKETPLACE_RE = _words_re(MARKETPLACES)


def _number(value: Any) -> float:
    """None, texte, négatif, NaN ou infini -> 0.0."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) and number > 0 else 0.0


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


@dataclass
class SocialPostMetrics:
    platform: str = ""
    title_or_caption: str = ""
    age_hours: Optional[float] = None
    views: Any = 0
    likes: Any = 0
    shares: Any = 0
    saves: Any = 0
    comments_count: Any = 0
    top_comments: List[str] = field(default_factory=list)


@dataclass
class ViralObjectResult:
    is_candidate: bool
    confidence: str            # « Élevée », « Moyenne », ou "" si rejetée
    velocity_per_hour: float   # likes par heure
    propagation_ratio: float   # (partages + enregistrements + commentaires) / likes
    curiosity_hits: int
    math_score: float          # sur 10
    reason: str


def curiosity_hits(comments: Iterable[Any]) -> int:
    """Nombre de commentaires qui posent une question d'achat."""
    return sum(1 for c in comments or [] if _CURIOSITY_RE.search(_text(c)))


def noise_word(caption: str) -> Optional[str]:
    match = _NOISE_RE.search(_text(caption))
    return match.group(0).lower() if match else None


def _reject(reason: str, velocity: float = 0.0, ratio: float = 0.0, hits: int = 0) -> ViralObjectResult:
    return ViralObjectResult(False, "", round(velocity, 1), round(ratio, 4), hits, 0.0, reason)


def detect_viral_object_bulletproof(post: SocialPostMetrics) -> ViralObjectResult:
    """Verdict du pré-tri pour une vidéo. Ne lève jamais d'exception."""
    caption = _text(getattr(post, "title_or_caption", ""))
    raw_age = getattr(post, "age_hours", None)
    try:
        age = float(raw_age) if raw_age is not None else None
    except (TypeError, ValueError):
        age = None
    if age is not None and (not math.isfinite(age) or age < 0):
        age = None  # date invalide ou dans le futur: traitée comme inconnue
    if age is not None and age > MAX_AGE_HOURS:
        return _reject(f"plus de {MAX_AGE_HOURS:.0f} h")

    noise = noise_word(caption)
    if noise:
        return _reject(f"bruit (« {noise} »): pas un objet à vendre")

    views, likes = _number(post.views), _number(post.likes)
    engagement = _number(post.shares) + _number(post.saves) + _number(post.comments_count)
    if views >= BOT_MIN_VIEWS and engagement == 0:
        return _reject(f"{views:.0f} vues sans partage, enregistrement ni commentaire (bots)")

    velocity = likes / max(age, 1.0) if age is not None else 0.0  # âge inconnu: pas de vitesse
    ratio = engagement / likes if likes else 0.0
    comments = getattr(post, "top_comments", None) or []
    hits = curiosity_hits(comments if isinstance(comments, (list, tuple)) else [comments])
    viral = velocity >= VIRAL_MIN_LIKES_PER_HOUR and ratio >= VIRAL_MIN_RATIO
    early = EARLY_MIN_LIKES_PER_HOUR <= velocity < VIRAL_MIN_LIKES_PER_HOUR and ratio >= EARLY_MIN_RATIO
    curious = hits >= MIN_CURIOSITY_HITS
    share_ratio = _number(post.shares) / likes if likes else 0.0
    shared = share_ratio >= MIN_SHARE_RATIO
    marketplace = bool(_MARKETPLACE_RE.search(" ".join([caption, *(_text(c) for c in comments)])))
    if not (viral or early or curious or shared):
        return _reject("ni virale, ni Early-Bird, ni question d'acheteur, ni partages", velocity, ratio, hits)

    # Au plus 4 (vitesse) + 4 (questions) + 1 (marketplace) + 1 (propagation >= 25 %) = 10
    score = (4.0 if viral else 3.0 if early else 0.0) + min(hits, 4) + (1.0 if marketplace else 0.0)
    score += 1.0 if ratio >= EARLY_MIN_RATIO else 0.0
    signals = [s for s, on in (("virale", viral), ("Early-Bird", early),
                                (f"{hits} question(s) d'acheteurs", curious),
                                (f"{share_ratio:.0%} de partages par like", shared),
                                ("marketplace citée", marketplace)) if on]
    confidence = CONFIDENCE_HIGH if (viral or early) and curious else CONFIDENCE_MEDIUM
    return ViralObjectResult(True, confidence, round(velocity, 1), round(ratio, 4), hits,
                             score, ", ".join(signals))


def metrics_from_post(post: Dict[str, Any], age_hours: Optional[float]) -> SocialPostMetrics:
    """Post du pipeline --ecommerce (ecommerce.normalize_video) -> métriques."""
    return SocialPostMetrics(
        platform=post.get("platform") or "", title_or_caption=post.get("caption") or "",
        age_hours=age_hours, views=post.get("plays"), likes=post.get("likes"), shares=post.get("shares"),
        saves=post.get("saves"), comments_count=post.get("comment_count"),
        top_comments=list(post.get("comments") or []))
