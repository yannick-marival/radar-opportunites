"""
Pipeline e-commerce: détection de produits viraux sur TikTok (radar.py --ecommerce).

1. Collecte: UN run de l'Actor Apify config.APIFY_TIKTOK_ACTOR_ID, recherche de vidéos
   (config.ECOMMERCE_SEARCH_QUERIES) du dernier mois (videoSearchDateFilter),
   au plus config.ECOMMERCE_MAX_COMMENTS commentaires par vidéo, sans
   téléchargement de vidéo ni de couverture, coût estimé avant le run, plafond de facturation
   config.ECOMMERCE_MAX_CHARGE_USD (APIFY_ECOM_MAX_COST_USD, défaut 0,50 $, minimum
   accepté par l'API Apify pour cet Actor) par run; coût réel: quelques centimes.
2. Pré-filtre Python, AVANT tout appel IA (gratuit):
   - déjà vu ou déjà stocké dans leads.db -> ignoré;
   - vidéo de plus de 30 jours -> ignorée (date absente: gardée);
   - compilation multi-produits (légende) -> ignorée;
   - moins de config.ECOMMERCE_MIN_BUY_SIGNALS (défaut 1) signal d'achat dans les
     commentaires (jamais la légende, écrite par le créateur) -> ignorée.
   Score de vélocité: les vidéos de moins de 72 h, entre 2 000 et 50 000 likes, à plus de
   1,5 % de commentaires par like (sans commentaire compté: plus de 15 % de partages par
   like, sinon au moins 1 000 vues par heure) sont des tendances naissantes (avant
   saturation): elles passent en tête, puis les autres par taux de commentaires décroissant.
3. Analyse de rentabilité et de risques par le QUALIFIER (LLMClient.qualify_product),
   avec les 5 derniers produits rejetés sur Telegram comme exemples négatifs.
4. Stockage (table ecommerce_products) puis fiche Telegram si score >= ECOMMERCE_ALERT_SCORE
   (7 par défaut), une seule fois,
   avec un lien d'affiliation (affiliate_matcher) et les boutons « ✅ Pépite » / « ❌ Rejeter ».
   Les clics sont lus au début du passage suivant (getUpdates, ecommerce_telegram.poll_feedback).

NLPD: ni pseudo d'auteur ni pseudo de commentateur n'est envoyé au LLM ni stocké;
seuls la légende, le texte des commentaires (envoyé au LLM, jamais stocké) et le lien
de la vidéo sont utilisés.
"""
import os
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import affiliate_matcher
import budget
import config
import database
import ecommerce_telegram
import guardrails
import scoring
import launchpad
import price_probe
import scrapers
import viral_object_detector
from llm_client import LLMClient, UnpricedModelError

MAX_LLM_CHARS = 2500


# --- Collecte TikTok ----------------------------------------------------------

def tiktok_input() -> Dict[str, Any]:
    """Input économique de l'Actor TikTok (noms de champs de son schéma d'entrée)."""
    return {
        "searchQueries": list(config.ECOMMERCE_SEARCH_QUERIES),
        "searchSection": "/video",
        "videoSearchDateFilter": config.ECOMMERCE_SEARCH_DATE_FILTER,
        "resultsPerPage": config.ECOMMERCE_RESULTS_PER_QUERY,
        "commentsPerPost": config.ECOMMERCE_MAX_COMMENTS,
        "shouldDownloadVideos": False,
        "shouldDownloadCovers": False,
        "shouldDownloadSlideshowImages": False,
        "shouldDownloadAvatars": False,
        "shouldDownloadMusicCovers": False,
        "downloadSubtitlesOptions": "NEVER_DOWNLOAD_SUBTITLES",
        "scrapeRelatedVideos": False,
        "proxyCountryCode": "None",
    }


def estimated_cost() -> float:
    """Coût maximal estimé d'un run (prix par événement de config.TIKTOK_EVENT_PRICES):
    démarrage + par vidéo (résultat, filtre de date, commentaires)."""
    prices = config.TIKTOK_EVENT_PRICES
    per_video = prices["result"] + config.ECOMMERCE_MAX_COMMENTS * prices["comment-dataset-item"]
    if config.ECOMMERCE_SEARCH_DATE_FILTER != "ALL_TIME":
        per_video += prices["filter-applied"]
    videos = len(config.ECOMMERCE_SEARCH_QUERIES) * config.ECOMMERCE_RESULTS_PER_QUERY
    return round(prices["actor-start"] + videos * per_video, 4)


_DATASET_RE = re.compile(r"/datasets/([A-Za-z0-9~_-]+)")
_COMMENT_TEXT_KEYS = ("text", "comment", "commentText")
_COMMENT_VIDEO_KEYS = ("videoWebUrl", "submittedVideoUrl", "awemeId", "aweme_id", "videoId", "postId")


def comment_text(comment: Dict[str, Any]) -> str:
    """Texte d'un commentaire (nom de champ non documenté par l'Actor: plusieurs essais)."""
    for key in _COMMENT_TEXT_KEYS:
        value = comment.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _comments_by_video(client, videos: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Commentaires de chaque vidéo, lus dans le(s) dataset(s) commentsDatasetUrl (nom
    réel du champ; le schéma de l'Actor écrit commentsDatasetURL, accepté aussi).
    Dataset propre à une vidéo: tous ses commentaires lui reviennent. Dataset
    partagé: un commentaire est rattaché à la vidéo dont l'id apparaît dans ses
    champs de lien (videoWebUrl, awemeId...)."""
    by_dataset: Dict[str, List[str]] = {}
    # Pseudo du créateur de chaque vidéo, en mémoire seulement (jamais stocké ni envoyé au
    # LLM): ses réponses (« link in bio! ») ne sont pas une preuve de demande.
    authors = {str(v.get("id")): str((v.get("authorMeta") or {}).get("name") or "").strip().lower()
               for v in videos}
    for video in videos:
        match = _DATASET_RE.search(str(video.get("commentsDatasetUrl") or video.get("commentsDatasetURL") or ""))
        if match:
            by_dataset.setdefault(match.group(1), []).append(str(video.get("id")))
    comments: Dict[str, List[str]] = {}
    for dataset_id, video_ids in by_dataset.items():
        limit = config.ECOMMERCE_MAX_COMMENTS * len(video_ids)
        items = list(client.dataset(dataset_id).list_items(limit=limit).items)
        for item in items:
            text = comment_text(item)
            if not text:
                continue
            if len(video_ids) == 1:
                owner = video_ids[0]
            else:
                links = " ".join(str(item.get(k) or "") for k in _COMMENT_VIDEO_KEYS)
                owner = next((vid for vid in video_ids if vid and vid in links), None)
            commenter = str(item.get("uniqueId") or "").strip().lower()
            if owner and commenter and commenter == authors.get(owner):
                continue  # réponse du créateur
            if owner and len(comments.setdefault(owner, [])) < config.ECOMMERCE_MAX_COMMENTS:
                comments[owner].append(text)
    return comments


def video_datetime(video: Dict[str, Any]) -> Optional[datetime]:
    """Date de publication: createTimeISO, sinon createTime (secondes Unix)."""
    raw = str(video.get("createTimeISO") or "").strip()
    if raw:
        try:
            when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(int(video.get("createTime")), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def normalize_video(video: Dict[str, Any], comments: List[str]) -> Optional[Dict[str, Any]]:
    """Vidéo de l'Actor -> post du pipeline. Sans auteur (NLPD)."""
    if video.get("errorCode") or video.get("isAd") or video.get("isSponsored"):
        return None
    video_id = str(video.get("id") or "").strip()
    url = str(video.get("webVideoUrl") or "").strip()
    if not video_id.isdigit() or not url:
        return None
    when = video_datetime(video)
    return {
        "id": f"tiktok:{video_id}",
        "platform": "TikTok",
        "url": url.split("?")[0],
        "caption": scrapers.html_to_text(video.get("text") or ""),
        "comments": [scrapers.html_to_text(c) for c in comments[:config.ECOMMERCE_MAX_COMMENTS]],
        "created_at": when.isoformat() if when else "",
        "created": when,
        "plays": video.get("playCount") or 0,
        "likes": _count(video.get("diggCount")),
        "comment_count": _count(video.get("commentCount")),
        "shares": _count(video.get("shareCount")),
        "saves": _count(video.get("collectCount")),
    }


def _count(value: Any) -> int:
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def velocity(post: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """Score de vélocité (gratuit, avant IA). Tendance naissante: < 72 h, 2 000 à 50 000
    likes et un signal d'engagement fort, choisi dans cet ordre:
    - commentaires / likes > 1,5 % si la vidéo a des commentaires comptés;
    - sinon partages / likes > 15 %;
    - sinon (ni commentaires ni partages comptés) vues / âge en heures >= 1 000.
    « signal » dit lequel a servi."""
    now = now or datetime.now(timezone.utc)
    likes, comments = _count(post.get("likes")), _count(post.get("comment_count"))
    shares, plays = _count(post.get("shares")), _count(post.get("plays"))
    ratio = comments / likes if likes else 0.0
    share_ratio = shares / likes if likes else 0.0
    created = post.get("created")
    age_hours = (now - created).total_seconds() / 3600 if created else None
    views_per_hour = plays / max(age_hours, 1.0) if age_hours is not None else 0.0
    if comments:
        signal, strong = "commentaires", ratio > config.ECOMMERCE_EMERGING_MIN_COMMENT_RATIO
    elif shares:
        signal, strong = "partages", share_ratio > config.ECOMMERCE_EMERGING_MIN_SHARE_RATIO
    else:
        signal, strong = "vues", views_per_hour >= config.ECOMMERCE_EMERGING_MIN_VIEWS_PER_HOUR
    emerging = (age_hours is not None and age_hours < config.ECOMMERCE_EMERGING_MAX_AGE_HOURS and strong
                and config.ECOMMERCE_EMERGING_MIN_LIKES <= likes <= config.ECOMMERCE_EMERGING_MAX_LIKES)
    return {"likes": likes, "comment_count": comments, "comment_ratio": round(ratio, 4),
            "share_ratio": round(share_ratio, 4), "views_per_hour": round(views_per_hour, 1),
            "signal": signal, "age_hours": round(age_hours, 1) if age_hours is not None else None,
            "emerging": emerging}


def collect_tiktok() -> List[Dict[str, Any]]:
    """UN run Apify TikTok. Sans token ou en cas d'erreur: avertissement et []."""
    if not config.APIFY_TOKEN:
        print("  ⚠️ TikTok (Apify): APIFY_API_TOKEN absent, collecte ignorée")
        return []
    for old, new in (("ECOMMERCE_MAX_CHARGE_USD", "APIFY_ECOM_MAX_COST_USD"),
                     ("ECOMMERCE_HASHTAGS", "ECOMMERCE_SEARCH_QUERIES"),
                     ("ECOMMERCE_RESULTS_PER_HASHTAG", "ECOMMERCE_RESULTS_PER_QUERY")):
        if os.getenv(old):
            print(f"  ⚠️ TikTok (Apify): {old} est ignorée, utilisez {new}")
    if config.ECOMMERCE_SEARCH_DATE_FILTER not in config.TIKTOK_SEARCH_DATE_FILTERS:
        print(f"  ⚠️ TikTok (Apify): ECOMMERCE_SEARCH_DATE_FILTER={config.ECOMMERCE_SEARCH_DATE_FILTER!r} "
              f"inconnu ({', '.join(config.TIKTOK_SEARCH_DATE_FILTERS)}), collecte ignorée")
        return []
    if config.ECOMMERCE_MAX_CHARGE_USD < config.APIFY_ECOM_MIN_COST_USD:
        print(f"  ⚠️ TikTok (Apify): plafond {config.ECOMMERCE_MAX_CHARGE_USD} $ inférieur au minimum "
              f"de {config.APIFY_ECOM_MIN_COST_USD} $ accepté par l'Actor, collecte ignorée "
              f"(APIFY_ECOM_MAX_COST_USD)")
        return []
    queries = config.ECOMMERCE_SEARCH_QUERIES
    max_items = len(queries) * config.ECOMMERCE_RESULTS_PER_QUERY
    estimate = estimated_cost()
    print(f"  🎵 TikTok (Apify {config.APIFY_TIKTOK_ACTOR_ID}): {len(queries)} recherche(s) de vidéos "
          f"({config.ECOMMERCE_SEARCH_DATE_FILTER}), {config.ECOMMERCE_RESULTS_PER_QUERY} vidéos et "
          f"{config.ECOMMERCE_MAX_COMMENTS} commentaires max par vidéo, coût estimé {estimate} $, "
          f"plafond {config.ECOMMERCE_MAX_CHARGE_USD} $...")
    if estimate > config.ECOMMERCE_MAX_CHARGE_USD:
        print(f"  ⚠️ TikTok (Apify): coût estimé {estimate} $ > plafond {config.ECOMMERCE_MAX_CHARGE_USD} $: "
              f"Apify arrêtera le run au plafond et les dernières recherches seront incomplètes "
              f"(baissez ECOMMERCE_RESULTS_PER_QUERY ou ECOMMERCE_MAX_COMMENTS)")
    # Coupe-circuit: le run peut coûter jusqu'à son plafond
    if budget.apify_blocked(config.ECOMMERCE_MAX_CHARGE_USD, "TikTok (Apify)"):
        return []
    try:
        client = scrapers.ApifyClient(config.APIFY_TOKEN)
        run = client.actor(config.APIFY_TIKTOK_ACTOR_ID).call(
            run_input=tiktok_input(),
            max_items=max_items,
            max_total_charge_usd=Decimal(str(config.ECOMMERCE_MAX_CHARGE_USD)),
            timeout_secs=config.ECOMMERCE_TIMEOUT_SECS,
            wait_secs=config.ECOMMERCE_TIMEOUT_SECS + 30,
            logger=None,
        )
        if not run:
            print("  ⚠️ TikTok (Apify): aucun run renvoyé")
            return []
        # Run lancé = facturé, quel que soit son statut
        cost = budget.add_apify_cost(run, config.ECOMMERCE_MAX_CHARGE_USD, "TikTok (Apify)")
        print(f"  💵 TikTok (Apify): coût du run {cost:.4f} $")
        status = run.get("status")
        if status == "TIMED-OUT":
            # Délai dépassé (constaté le 2026-11-24: requêtes de recherche bloquées par TikTok,
            # « Please login your account first »): les vidéos déjà récupérées sont dans le
            # dataset et déjà facturées, on les lit.
            print(f"  ⚠️ TikTok (Apify): délai de {config.ECOMMERCE_TIMEOUT_SECS} s dépassé, lecture des "
                  f"résultats partiels déjà facturés (ECOMMERCE_TIMEOUT_SECS pour allonger le délai)")
        elif status != "SUCCEEDED":
            print(f"  ⚠️ TikTok (Apify): run terminé avec le statut {status}")
            return []
        videos = list(client.dataset(run["defaultDatasetId"]).list_items(limit=max_items).items)
        comments = _comments_by_video(client, videos)
    except Exception as e:
        print(f"  ⚠️ TikTok (Apify): erreur {scrapers._error_text(e)}, collecte ignorée")
        return []
    posts = [p for p in (normalize_video(v, comments.get(str(v.get("id")), [])) for v in videos) if p]
    with_comments = sum(1 for p in posts if p["comments"])
    print(f"  ✅ TikTok (Apify): {len(videos)} élément(s), {len(posts)} vidéo(s) exploitable(s), "
          f"{with_comments} avec commentaires")
    return posts


# --- Pré-filtre Python --------------------------------------------------------

def _signals_re() -> re.Pattern:
    # Le plus long d'abord: « where to buy » compte une fois, pas aussi comme « buy ».
    signals = sorted(config.ECOMMERCE_BUY_SIGNALS, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(s) for s in signals) + r")(?:s|es)?(?!\w)",
                      re.IGNORECASE)


def count_buy_signals(comments: List[str]) -> int:
    """Occurrences de signaux d'achat dans les commentaires (jamais dans la légende,
    écrite par le créateur)."""
    text = "\n".join(comments or []).replace("’", "'")
    return len(_signals_re().findall(text))


def _compilation_re() -> re.Pattern:
    nouns = sorted(config.ECOMMERCE_COMPILATION_NOUNS, key=len, reverse=True)
    noun = "|".join(re.escape(n).replace(r"\ ", r"[\s-]+").replace(r"\-", r"[\s-]*") for n in nouns)
    return re.compile(r"(?<![\w#])(\d{1,3})\s+(?:[^\W\d_][\w'’-]*\s+){0,3}(?:" + noun + r")(?!\w)", re.IGNORECASE)


_SERIES_RE = re.compile(r"(?<!\w)(?:day|part|pt|ep|episode|no)\.?\s*$", re.IGNORECASE)


def compilation_reason(caption: str) -> Optional[str]:
    """Raison pour laquelle la légende annonce une compilation multi-produits, ou None."""
    text = caption or ""
    for match in _compilation_re().finditer(text):
        # « Day 4 of amazon finds », « part 3 »: épisode d'une série, pas un nombre de produits
        if _SERIES_RE.search(text[:match.start()]):
            continue
        if int(match.group(1)) >= config.ECOMMERCE_COMPILATION_MIN_COUNT:
            return match.group(0)
    for word in config.ECOMMERCE_COMPILATION_WORDS:
        if re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text, re.IGNORECASE):
            return word
    return None


def sponsor_marker(caption: str) -> Optional[str]:
    """Marqueur de sponsoring de la légende (#ad, #sponsored, paid partnership...), ou None.
    Mot entier: « #adhd » ou « #adorable » ne comptent pas."""
    for marker in config.ECOMMERCE_SPONSOR_MARKERS:
        if re.search(r"(?<![\w#])" + re.escape(marker) + r"(?!\w)", caption or "", re.IGNORECASE):
            return marker
    return None


def prefilter(posts: List[Dict[str, Any]], now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Garde seulement les vidéos jamais vues, de moins de 30 jours (ou sans date), qui ne sont pas des
    compilations multi-produits et ont au moins config.ECOMMERCE_MIN_BUY_SIGNALS signal(s)
    d'achat dans leurs commentaires.
    Aucun appel IA ici."""
    now = now or datetime.now(timezone.utc)
    oldest = now - timedelta(days=config.ECOMMERCE_MAX_AGE_DAYS)
    kept, counts, seen_ids = [], {"vu": 0, "ancien": 0, "sans_date": 0, "compilation": 0, "sponsor": 0, "signaux": 0}, set()
    for post in posts:
        if post["id"] in seen_ids or database.is_seen(post["id"]) or database.product_exists(post["id"]):
            counts["vu"] += 1
            continue
        seen_ids.add(post["id"])
        if not post.get("created"):
            counts["sans_date"] += 1  # date absente des métadonnées Apify: gardée
        elif post["created"] < oldest:
            counts["ancien"] += 1
            continue
        if compilation_reason(post["caption"]):
            counts["compilation"] += 1
            continue
        if sponsor_marker(post["caption"]):
            counts["sponsor"] += 1  # pub déguisée: pas une viralité organique
            continue
        signals = count_buy_signals(post["comments"])
        if signals < config.ECOMMERCE_MIN_BUY_SIGNALS:
            counts["signaux"] += 1
            continue
        kept.append({**post, **velocity(post, now), "buy_signals": signals})
    # Tendances naissantes d'abord, puis taux de commentaires décroissant (tri stable)
    kept.sort(key=lambda p: (not p["emerging"], -p["comment_ratio"], -p["share_ratio"]))
    emerging = sum(1 for p in kept if p["emerging"])
    print(f"  🧹 Pré-filtre: {len(kept)} retenue(s) sur {len(posts)} — déjà vues: {counts['vu']}, "
          f"plus de {config.ECOMMERCE_MAX_AGE_DAYS} jours: {counts['ancien']}, "
          f"sans date (gardées): {counts['sans_date']}, "
          f"compilations: {counts['compilation']}, sponsorisées (#ad...): {counts['sponsor']}, "
          f"moins de {config.ECOMMERCE_MIN_BUY_SIGNALS} signal(aux) d'achat en commentaires: {counts['signaux']}")
    print(f"  🚀 Vélocité: {emerging} tendance(s) naissante(s) (< {config.ECOMMERCE_EMERGING_MAX_AGE_HOURS} h, "
          f"{config.ECOMMERCE_EMERGING_MIN_LIKES}-{config.ECOMMERCE_EMERGING_MAX_LIKES} likes, "
          f"> {config.ECOMMERCE_EMERGING_MIN_COMMENT_RATIO:.1%} de commentaires par like, sinon "
          f"> {config.ECOMMERCE_EMERGING_MIN_SHARE_RATIO:.0%} de partages par like, sinon "
          f">= {config.ECOMMERCE_EMERGING_MIN_VIEWS_PER_HOUR} vues/h), analysée(s) en premier")
    return kept


def viral_presort(posts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Pré-tri mathématique (viral_object_detector) des vidéos du pré-filtre, avant tout
    appel au QUALIFIER: une vidéo écartée ici ne coûte aucun token. Ajoute à chaque vidéo
    gardée « confidence » (Élevée / Moyenne) et « math_score » (sur 10)."""
    kept, reasons = [], {}
    for post in posts:
        result = viral_object_detector.detect_viral_object_bulletproof(
            viral_object_detector.metrics_from_post(post, post.get("age_hours")))
        if result.is_candidate:
            kept.append({**post, "confidence": result.confidence, "math_score": result.math_score})
        else:
            key = result.reason.split(" (")[0].split(":")[0]
            reasons[key] = reasons.get(key, 0) + 1
    detail = ", ".join(f"{reason}: {count}" for reason, count in reasons.items())
    print(f"  🎯 Pré-tri viral: {len(kept)} gardée(s) sur {len(posts)}" + (f" — écartées: {detail}" if detail else ""))
    return kept


def llm_text(post: Dict[str, Any]) -> str:
    comments = "\n".join(f"- {c}" for c in post["comments"] if c) or "(aucun commentaire)"
    return scrapers.truncate_text(f"LÉGENDE:\n{post['caption'] or '(vide)'}\n\nCOMMENTAIRES:\n{comments}",
                                  MAX_LLM_CHARS)


# --- Analyse, stockage, notification ------------------------------------------

def demo_posts(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Vidéos de démonstration pour --ecommerce --dry-run (aucun appel réseau)."""
    now = now or datetime.now(timezone.utc)
    return [
        {"id": "tiktok:9000000000000000001", "platform": "TikTok",
         "url": "https://www.tiktok.com/@demo/video/9000000000000000001",
         "caption": "This magnetic cable organizer saved my desk #tiktokmademebuyit",
         "comments": ["link please!", "where to buy this?", "need this", "price?"],
         "created": now - timedelta(days=1), "created_at": "", "plays": 120000,
         "likes": 8000, "comment_count": 240},
        {"id": "tiktok:9000000000000000002", "platform": "TikTok",
         "url": "https://www.tiktok.com/@demo/video/9000000000000000002",
         "caption": "My morning routine", "comments": ["so cute", "love it"],
         "created": now - timedelta(days=2), "created_at": "", "plays": 5000,
         "likes": 300, "comment_count": 2},
    ]


def demo_analysis(post: Dict[str, Any]) -> Dict[str, Any]:
    return {**ecommerce_telegram.DEMO_PRODUCT, "score": 9, "url": post["url"]}


def run_ecommerce(dry_run: bool = False) -> Dict[str, int]:
    """Un passage du pipeline e-commerce. En dry-run: vidéos de démo, aucun appel
    (ni Apify, ni LLM, ni Telegram) et base temporaire: leads.db n'est pas touché."""
    if not dry_run:
        return _run_ecommerce(dry_run=False)
    real_db_path, real_launches = config.DB_PATH, config.LAUNCHES_DIR
    with tempfile.TemporaryDirectory(prefix="ecommerce-dry-run-") as tmpdir:
        config.DB_PATH = os.path.join(tmpdir, "dry_run_leads.db")
        config.LAUNCHES_DIR = os.path.join(tmpdir, "launches")  # kits de démo jetés à la fin
        try:
            return _run_ecommerce(dry_run=True)
        finally:
            database.close_connection()
            config.DB_PATH, config.LAUNCHES_DIR = real_db_path, real_launches


def _run_ecommerce(dry_run: bool) -> Dict[str, int]:
    print("🛍️ PIPELINE E-COMMERCE (produits viraux TikTok)"
          + (" — DRY-RUN: démo, aucun appel d'API, base temporaire" if dry_run else ""))
    client = None
    if not dry_run:
        try:
            client = LLMClient()
        except UnpricedModelError as e:
            print(f"❌ Démarrage refusé: {e}")
            raise SystemExit(1)
    database.init_database()
    budget.reset_session()
    stats = {"collected": 0, "candidates": 0, "analysed": 0, "stored": 0, "notified": 0}
    try:
        return _ecommerce_pass(client, stats, dry_run)
    finally:
        if not dry_run:
            # Même après une erreur: un run Apify lancé est facturé et compte dans le budget
            budget.record_run("ecommerce", client.total_cost, stats["analysed"], stats["notified"],
                              default_source="TikTok")
            print(f"💰 Budget: {database.costs_since_days(7):.4f} $ dépensés sur 7 jours, plafond "
                  f"{config.WEEKLY_MAX_BUDGET_USD:.2f} $ (WEEKLY_MAX_BUDGET_USD)")


def _ecommerce_pass(client, stats: Dict[str, int], dry_run: bool) -> Dict[str, int]:
    # Clics « ✅ Pépite » / « ❌ Rejeter » depuis le dernier passage (aucun appel en dry-run)
    ecommerce_telegram.poll_feedback(dry_run=dry_run)
    rejected = database.recent_rejected_products(config.ECOMMERCE_REJECTED_EXAMPLES)
    if rejected:
        print(f"  🧠 {len(rejected)} produit(s) rejeté(s) montré(s) au QUALIFIER comme exemples négatifs")

    posts = demo_posts() if dry_run else collect_tiktok()
    candidates = viral_presort(prefilter(posts))
    stats.update(collected=len(posts), candidates=len(candidates))

    affiliates = affiliate_matcher.load_affiliates()
    last_call = None
    for post in candidates:
        if not dry_run and last_call is not None:
            # Délai minimal entre deux analyses (limite de débit Groq)
            pause = config.ECOMMERCE_LLM_MIN_INTERVAL_SECS - (time.monotonic() - last_call)
            if pause > 0:
                time.sleep(pause)
        if not dry_run:
            last_call = time.monotonic()
        if dry_run:
            analysis = demo_analysis(post)
        else:
            context = price_probe.prices_context(price_probe.lookup(post["caption"]))
            analysis = client.qualify_product(llm_text(post) + (f"\n\n{context}" if context else ""), rejected)
        if analysis is None:
            continue  # échec (fail closed): pas marqué vu, réessayé au prochain passage
        stats["analysed"] += 1
        # Note publiée calculée en code (scoring.py), puis plafonds des garde-fous.
        scoring.apply(analysis, post, post["id"])
        # Marge d'abord: chaque garde-fou ajoute sa raison en tête des risques, la marque
        # protégée ou « US uniquement » restent donc affichées en premier.
        guardrails.check_margin(analysis)
        guardrails.check_brand(analysis, ecommerce_telegram.PRODUCT_BRAND_FIELDS)
        guardrails.check_low_gain(analysis)
        guardrails.check_availability(analysis)
        analysis["business_model"] = guardrails.business_model(analysis)
        product = {**analysis, "external_id": post["id"], "platform": post["platform"], "url": post["url"],
                   "caption": post["caption"][:1500], "buy_signals": post["buy_signals"],
                   "likes": post["likes"], "comment_count": post["comment_count"],
                   "comment_ratio": post["comment_ratio"], "emerging": post["emerging"],
                   "confidence": post.get("confidence") or ""}
        if database.insert_product(product):
            stats["stored"] += 1
            affiliate = affiliate_matcher.match_affiliate(product, affiliates) if affiliates else None
            paths = launchpad.create_kit(product, client, affiliate, dry_run)
            if paths:
                database.set_launch_kit("ecommerce_products", post["id"], paths)
        database.mark_seen(post["id"], "ecommerce_analysed", f"score {analysis['score']}/10")

    stats["notified"] = ecommerce_telegram.notify_products(dry_run=dry_run)
    cost = 0.0 if dry_run else client.total_cost
    print(f"📊 E-commerce: {stats['collected']} vidéo(s) collectée(s), {stats['candidates']} après pré-filtre, "
          f"{stats['analysed']} analysée(s), {stats['stored']} stockée(s), {stats['notified']} fiche(s) "
          f"Telegram envoyée(s), coût LLM ${cost:.6f}")
    return stats
