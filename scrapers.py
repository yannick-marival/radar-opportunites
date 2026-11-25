"""
Collecte multi-plateformes résiliente (X/Twitter, Reddit, Hacker News, TikTok, Instagram).
Utilise DuckDuckGo (X), Apify (Reddit, et TikTok/Instagram/X en option) et l'API
publique Algolia de Hacker News, avec gestion d'erreurs isolée par plateforme.
"""
import html
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Dict, Any, Optional
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
import requests
from apify_client import ApifyClient
try:
    from ddgs import DDGS
except ImportError:
    # Fallback to old package name
    from duckduckgo_search import DDGS
import budget
import config
import database


class ScraperError(Exception):
    """Exception de base pour les erreurs de scraping."""
    pass


class RatelimitException(Exception):
    """Exception pour rate limiting DuckDuckGo."""
    pass


# Numéro de tweet dans une URL x.com / twitter.com: .../status/1234567890
_X_STATUS_RE = re.compile(r"/status(?:es)?/(\d+)")


def x_external_id(url: str) -> Optional[str]:
    """Identifiant X stable « x:<numéro /status/> », ou None si l'URL n'en a pas."""
    match = _X_STATUS_RE.search(url or "")
    return f"x:{match.group(1)}" if match else None


# Les identifiants de tweet sont des Snowflake: les 41 bits de poids fort
# donnent l'heure de création en ms depuis l'époque Twitter.
_TWITTER_EPOCH_MS = 1288834974657

# Compteurs du passage en cours (remis à zéro par reset_run_stats)
RUN_STATS = {"ddg_queries": 0, "ddg_results": 0, "reddit_posts": 0, "hn_posts": 0}


def reset_run_stats():
    RUN_STATS.update(ddg_queries=0, ddg_results=0, reddit_posts=0, hn_posts=0)


def tweet_datetime(external_id: str) -> Optional[datetime]:
    """Date de création (UTC) déduite de l'identifiant « x:<numéro> », ou None."""
    match = re.fullmatch(r"x:(\d+)", external_id or "")
    if not match:
        return None
    snowflake = int(match.group(1))
    if snowflake < (1 << 22):  # identifiant antérieur aux Snowflake (2010)
        return None
    ms = (snowflake >> 22) + _TWITTER_EPOCH_MS
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def newest_tweet(posts: List[Dict[str, Any]]) -> Optional[datetime]:
    """Date du tweet le plus récent d'une liste de posts, ou None."""
    dates = [d for d in (tweet_datetime(p.get("id", "")) for p in posts) if d]
    return max(dates) if dates else None


def format_age(when: Optional[datetime], now: Optional[datetime] = None) -> str:
    """« il y a 3 h 05 min (2026-11-23 06:12 UTC) » ou « aucun tweet »."""
    if when is None:
        return "aucun tweet"
    now = now or datetime.now(timezone.utc)
    minutes = max(0, int((now - when).total_seconds() // 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    age = f"{days} j {hours} h" if days else f"{hours} h {mins:02d} min"
    return f"il y a {age} ({when.strftime('%Y-%m-%d %H:%M')} UTC)"


def _safe_get(data: dict, *keys, default=""):
    """Récupère une valeur imbriquée de manière sécurisée."""
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key, {})
        else:
            return default
    return data if data != {} else default


def check_apify_credit() -> bool:
    """
    Vérifie les crédits Apify restants.
    Retourne False si sous le seuil MIN_APIFY_CREDIT_PCT (en pourcentage).
    """
    if not config.APIFY_TOKEN:
        return False

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        user = client.user("me").get()
        monthly_usage = user.get("usage", {}).get("ACTOR_COMPUTE_UNITS", {})

        # Crédits restants (en pourcentage)
        used = monthly_usage.get("current", 0)
        limit = monthly_usage.get("limit", 0)
        remaining_pct = ((limit - used) / limit * 100) if limit > 0 else 0

        if remaining_pct < config.MIN_APIFY_CREDIT_PCT:
            print(f"  ⚠️ Crédits Apify faibles: {remaining_pct:.1f}% restants (seuil: {config.MIN_APIFY_CREDIT_PCT}%)")
            return False

        return True
    except Exception as e:
        print(f"  ⚠️ Impossible de vérifier les crédits Apify: {e}")
        # En cas d'erreur, on continue (fail open)
        return True


def normalize_item(item: Dict[str, Any], platform: str) -> Optional[Dict[str, Any]]:
    """
    Normalise un item selon la plateforme (gère les variations de champs entre actors).
    Retourne None si l'ID ou l'URL manque.
    """
    # Essayer plusieurs clés pour l'ID
    native_id = item.get("id") or item.get("pk") or item.get("postId") or ""
    if not native_id:
        return None

    # Essayer plusieurs clés pour le texte
    text = (item.get("text") or
            item.get("desc") or
            item.get("caption") or
            item.get("description") or "").strip()

    # Essayer plusieurs clés pour l'URL
    url = (item.get("webVideoUrl") or
           item.get("url") or
           item.get("link") or
           item.get("shortcode", ""))

    if not url:
        return None

    # Essayer plusieurs clés pour l'auteur
    if platform.lower() == "tiktok":
        author = _safe_get(item, "authorMeta", "name") or item.get("author", "unknown")
    elif platform.lower() == "instagram":
        author = item.get("ownerUsername") or item.get("username", "unknown")
    elif platform.lower() == "x":
        author = _safe_get(item, "author", "userName") or item.get("username", "unknown")
    else:
        author = "unknown"

    return {
        "id": database.make_external_id(platform, str(native_id)),
        "platform": platform,
        "text": text,
        "author": author,
        "url": url,
        "created_at": item.get("createTime") or item.get("timestamp") or item.get("createdAt", ""),
        "comments": item.get("commentCount") or item.get("commentsCount") or item.get("replyCount", 0),
        "raw_data": item
    }


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type((ScraperError, ConnectionError))
)
def scrape_tiktok(query: str) -> List[Dict[str, Any]]:
    """
    Collecte sur TikTok via Apify (clockworks/free-tiktok-scraper).
    Limite à 10 résultats récents pour économiser les crédits.
    """
    if not config.APIFY_TOKEN:
        raise ScraperError("APIFY_TOKEN manquant pour TikTok")

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        run_input = {
            "searchQueries": [query],
            "resultsPerPage": config.COLLECTION_LIMITS["tiktok"],
            "shouldDownloadVideos": False,
            "shouldDownloadCovers": False,
            "shouldDownloadSlideshowImages": False
        }

        print(f"  🎵 TikTok: Lancement de la recherche pour '{query}'...")
        if budget.apify_blocked(0.0, "TikTok (Apify)"):
            return []
        run = client.actor(config.APIFY_ACTORS["tiktok"]).call(run_input=run_input)
        budget.add_apify_cost(run, None, "TikTok (Apify)")

        results = []
        for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            results.append({
                "id": f"tiktok_{item.get('id', '')}",
                "platform": "TikTok",
                "text": _safe_get(item, "text", default=""),
                "author": _safe_get(item, "authorMeta", "name", default="unknown"),
                "url": _safe_get(item, "webVideoUrl", default=""),
                "created_at": _safe_get(item, "createTime", default=""),
                "comments": item.get("commentCount", 0),
                "raw_data": item
            })

        print(f"  ✅ TikTok: {len(results)} résultats collectés")
        return results

    except Exception as e:
        print(f"  ⚠️ TikTok: Erreur lors de la collecte - {str(e)}")
        raise ScraperError(f"Erreur TikTok: {str(e)}")


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10)
)
def scrape_instagram(hashtags: List[str]) -> List[Dict[str, Any]]:
    """
    Collecte sur Instagram via Apify (instagram-hashtag-scraper).
    Collecte plusieurs hashtags d'intention.
    """
    if not config.APIFY_TOKEN:
        raise ScraperError("APIFY_TOKEN manquant pour Instagram")

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        run_input = {
            "hashtags": hashtags,
            "resultsLimit": config.COLLECTION_LIMITS["instagram"]
        }

        print(f"  📸 Instagram: Lancement de la recherche sur {len(hashtags)} hashtags...")
        if budget.apify_blocked(0.0, "Instagram (Apify)"):
            return []
        run = client.actor(config.APIFY_ACTORS["instagram"]).call(run_input=run_input)
        budget.add_apify_cost(run, None, "Instagram (Apify)")

        results = []
        for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            caption = _safe_get(item, "caption", default="")
            results.append({
                "id": f"instagram_{item.get('id', '')}",
                "platform": "Instagram",
                "text": caption,
                "author": _safe_get(item, "ownerUsername", default="unknown"),
                "url": _safe_get(item, "url", default=""),
                "created_at": _safe_get(item, "timestamp", default=""),
                "comments": item.get("commentsCount", 0),
                "raw_data": item
            })

        print(f"  ✅ Instagram: {len(results)} résultats collectés")
        return results

    except Exception as e:
        print(f"  ⚠️ Instagram: Erreur lors de la collecte - {str(e)}")
        raise ScraperError(f"Erreur Instagram: {str(e)}")


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10)
)
def scrape_x_apify(query: str) -> List[Dict[str, Any]]:
    """
    Collecte sur X/Twitter via Apify (mode payant).
    """
    if not config.APIFY_TOKEN:
        raise ScraperError("APIFY_TOKEN manquant pour X (Apify)")

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        run_input = {
            "searchTerms": [query],
            "maxItems": config.COLLECTION_LIMITS["x_twitter"]
        }

        print(f"  🐦 X (Apify): Lancement de la recherche pour '{query}'...")
        if budget.apify_blocked(0.0, "X (Apify)"):
            return []
        run = client.actor(config.APIFY_ACTORS["x_twitter"]).call(run_input=run_input)
        budget.add_apify_cost(run, None, "X (Apify)")

        results = []
        skipped = 0
        for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            url = _safe_get(item, "url", default="")
            external_id = x_external_id(url)
            if not external_id:
                skipped += 1  # pas de numéro /status/: résultat ignoré
                continue
            results.append({
                "id": external_id,
                "platform": "X",
                "text": _safe_get(item, "text", default=""),
                "author": _safe_get(item, "author", "userName", default="unknown"),
                "url": url,
                "created_at": _safe_get(item, "createdAt", default=""),
                "comments": item.get("replyCount", 0),
                "raw_data": item
            })

        print(f"  ✅ X (Apify): {len(results)} résultats collectés ({skipped} sans /status/ ignorés)")
        return results

    except Exception as e:
        print(f"  ⚠️ X (Apify): Erreur lors de la collecte - {str(e)}")
        raise ScraperError(f"Erreur X (Apify): {str(e)}")


_NO_RESULTS = "No results found."

try:
    from ddgs.engines import ENGINES as _DDG_ENGINES
    # Moteurs web texte réellement disponibles dans la version installée de ddgs
    # (encyclopédies exclues: inutiles pour des tweets).
    DDG_VALID_ENGINES = set(_DDG_ENGINES["text"]) - {"wikipedia", "grokipedia"}
except Exception:  # ancien paquet duckduckgo_search
    DDG_VALID_ENGINES = None


def _ddg_engines() -> List[str]:
    """Moteurs de config.DDG_BACKENDS, dans l'ordre, sans les noms inconnus.

    Un nom inconnu de ddgs (ex. google, bing, yandex en 9.16) n'est pas une
    erreur pour ddgs: il le saute, et si plus aucun nom n'est valide il passe
    en « auto » (Wikipédia d'abord). On l'écarte donc nous-mêmes, avec un log.
    """
    wanted = [e.strip() for e in config.DDG_BACKENDS.split(",") if e.strip()]
    if DDG_VALID_ENGINES is None:
        return wanted
    engines = [e for e in wanted if e in DDG_VALID_ENGINES]
    unknown = [e for e in wanted if e not in DDG_VALID_ENGINES]
    if unknown:
        print(f"    ⚠️ ddgs: moteur(s) inconnu(s) ou exclu(s) ignoré(s): {', '.join(unknown)} "
              f"(disponibles: {', '.join(sorted(DDG_VALID_ENGINES))})")
    if not engines:
        engines = ["yahoo"]
        print("    ⚠️ ddgs: aucun moteur valide dans DDG_BACKENDS, repli sur yahoo")
    return engines


def _ddg_pass(ddgs_query: str, engines: List[str], limit: int):
    """Un passage: chaque moteur interrogé seul, dans l'ordre; résultats fusionnés."""
    merged: Dict[str, Dict[str, Any]] = {}
    errors = []
    for engine in engines:
        try:
            with DDGS() as ddgs:
                rows = list(ddgs.text(
                    ddgs_query,
                    region="wt-wt",
                    safesearch="off",
                    timelimit="w",  # 7 derniers jours
                    max_results=limit,
                    backend=engine,
                ))
        except Exception as e:
            if str(e) != _NO_RESULTS:
                errors.append(f"{engine}: {type(e).__name__}: {str(e)[:120]}")
            continue
        for row in rows:
            merged.setdefault(row.get("href") or repr(row), row)
        if len(merged) >= limit:
            break
    for message in errors:
        print(f"    ⚠️ ddgs, moteur en échec (ignoré): {message}")
    return list(merged.values())[:limit], len(errors)


def _ddg_text(ddgs_query: str) -> List[Dict[str, Any]]:
    """Recherche ddgs moteur par moteur, dans l'ordre de config.DDG_BACKENDS.

    Pourquoi un appel par moteur: avec plusieurs moteurs dans un même appel,
    ddgs les mélange (l'ordre configuré est ignoré), en lance 4 en parallèle et
    rend la main dès qu'un moteur lève une erreur: un moteur qui échoue vite
    fait perdre les résultats des autres.

    Pourquoi plusieurs passages: diagnostic du 2026-11-23, Yahoo (seul moteur
    qui renvoie des tweets depuis ce poste) répond environ 1 fois sur 3 pour une
    même requête, 0 résultat sinon. Un passage vide est donc rejoué jusqu'à
    config.DDG_EMPTY_RETRIES fois, après config.DDG_RETRY_PAUSE secondes.
    """
    engines = _ddg_engines()
    limit = config.COLLECTION_LIMITS["duckduckgo"]
    retries = config.DDG_EMPTY_RETRIES
    for attempt in range(retries + 1):
        results, failed = _ddg_pass(ddgs_query, engines, limit)
        if results:
            if attempt:
                print(f"    ✅ ddgs: {len(results)} résultat(s) au nouvel essai {attempt}/{retries}")
            return results
        cause = "tous les moteurs en échec" if failed == len(engines) else "0 résultat"
        if attempt < retries:
            print(f"    ↻ ddgs: {cause}, nouvel essai {attempt + 1}/{retries} dans {config.DDG_RETRY_PAUSE} s...")
            time.sleep(config.DDG_RETRY_PAUSE)
        else:
            print(f"    ❌ ddgs: {cause} après {retries} nouvel(s) essai(s), requête abandonnée, on passe à la suite")
    return []


def scrape_x_duckduckgo(query: str) -> List[Dict[str, Any]]:
    """
    Collecte sur X/Twitter via DuckDuckGo (100% gratuit).
    Recherche 'site:x.com + mots-clés' sur les 7 derniers jours, 30 résultats max.
    """
    try:
        ddgs_query = f"site:x.com {query}"
        print(f"  🦆 X (DuckDuckGo): Recherche pour '{ddgs_query}'...")

        search_results = _ddg_text(ddgs_query)

        RUN_STATS["ddg_queries"] += 1
        RUN_STATS["ddg_results"] += len(search_results)

        results = []
        skipped = 0
        for item in search_results:
            # Identifiant tiré du numéro /status/ de l'URL; sinon on ignore
            # (profil, recherche, hashtag... ne sont pas des tweets)
            url = item.get("href", "")
            external_id = x_external_id(url)
            if not external_id:
                skipped += 1
                continue

            results.append({
                "id": external_id,
                "platform": "X",
                "text": item.get("body", ""),
                "author": "unknown",  # DuckDuckGo ne fournit pas l'auteur
                "url": url,
                "created_at": tweet_datetime(external_id).isoformat() if tweet_datetime(external_id) else "",
                "comments": 0,
                "raw_data": item
            })

        print(f"  ✅ X (DuckDuckGo): {len(search_results)} résultats, {len(results)} tweets retenus "
              f"({skipped} sans /status/ ignorés), plus récent: {format_age(newest_tweet(results))}")
        return results

    except Exception as e:
        print(f"  ⚠️ X (DuckDuckGo): Erreur lors de la collecte - {str(e)}")
        # On ne raise pas d'exception pour DuckDuckGo (mode dégradé acceptable)
        return []


# ---------------------------------------------------------------------------
# Reddit (flux RSS publics) et Hacker News (API Algolia), sans clé
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_BLOCK_TAG_RE = re.compile(r"<\s*(?:br|/p|p|/div|/li|li|/h\d)\b[^>]*>", re.IGNORECASE)
_REDDIT_ID_RE = re.compile(r"/comments/([a-z0-9]+)(?:/|$)", re.IGNORECASE)
_URL_RE = re.compile(r"https?://\S+")


def _error_text(e: Exception) -> str:
    """« Type: message » sans URL (les logs, dont --explain, ne montrent aucun lien)."""
    return f"{type(e).__name__}: {_URL_RE.sub('[url]', str(e))[:100]}"


def html_to_text(fragment: Optional[str]) -> str:
    """HTML -> texte brut: balises retirées (sauts de ligne gardés), entités décodées."""
    text = _BLOCK_TAG_RE.sub("\n", fragment or "")
    text = html.unescape(_TAG_RE.sub("", text))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def truncate_text(text: str, limit: Optional[int] = None) -> str:
    """Tronque à `limit` caractères (config.MAX_POST_CHARS), sur une fin de mot, avec « … »."""
    limit = limit or config.MAX_POST_CHARS
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    if space > limit // 2:
        cut = cut[:space]
    return cut.rstrip() + "…"


def post_text(title: Optional[str], body: Optional[str]) -> str:
    """« titre\n\ncorps » nettoyé et tronqué (titre ou corps seul si l'autre manque)."""
    parts = [p for p in (html_to_text(title), html_to_text(body)) if p]
    return truncate_text("\n\n".join(parts))


def reddit_external_id(item_id: Optional[str], url: str = "") -> Optional[str]:
    """« reddit:<id> » depuis l'id Apify (« 1qw5kwf » ou « t3_1qw5kwf »), sinon depuis
    une URL .../comments/<id>/..., ou None."""
    raw = str(item_id or "").strip().lower()
    raw = raw[3:] if raw.startswith("t3_") else raw
    if re.fullmatch(r"[a-z0-9]{3,12}", raw):
        return f"reddit:{raw}"
    match = _REDDIT_ID_RE.search(url or "")
    return f"reddit:{match.group(1).lower()}" if match else None


def reddit_canonical_url(item: Dict[str, Any]) -> str:
    """Lien vers le post Reddit (permalink), sans paramètres de suivi."""
    link = str(item.get("permalink") or item.get("url") or "")
    if link.startswith("/"):
        link = "https://www.reddit.com" + link
    return link.split("?")[0]


def reddit_subreddit_urls(subreddits: List[str]) -> List[str]:
    """Listes « nouveaux posts » des subreddits ciblés (la recherche Reddit est bloquée)."""
    return [f"https://www.reddit.com/r/{sub}/new/" for sub in subreddits]


def _normalize_for_match(text: str) -> str:
    return (text or "").lower().replace("\u2019", "'")


def keyword_match(text: str, keywords: List[str]) -> Optional[str]:
    """Premier mot-clé présent dans le texte, ou None. Insensible à la casse;
    le mot-clé doit commencer un mot (« api » trouve « APIs » mais pas
    « capital », « lead gen » trouve « lead generation »). Un seul suffit."""
    lowered = _normalize_for_match(text)
    for keyword in keywords:
        needle = _normalize_for_match(keyword).strip()
        if needle and re.search(r"(?<!\w)" + re.escape(needle), lowered):
            return keyword
    return None


def reddit_input(keywords: List[str], subreddits: List[str]) -> Dict[str, Any]:
    """Input économique de l'Actor: listes /new/, 20 posts par subreddit, pas de
    commentaires, mots-clés filtrés côté Actor (posts écartés non facturés)."""
    # Format exigé par l'Actor: liste d'objets {"url": ...}. Des chaînes simples
    # sont refusées (« Items in input.urls ... do not contain valid URLs »,
    # constaté le 2026-11-24 sur un vrai run).
    return {
        "urls": [{"url": url} for url in reddit_subreddit_urls(subreddits)],
        "sort": "new",
        "maxPostsPerSource": config.COLLECTION_LIMITS["reddit"],
        "includeComments": False,
        "filterKeywords": [k.lower() for k in keywords if k],
    }


def normalize_reddit_item(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Post de l'Actor -> post du radar (même format que X et Hacker News).
    L'auteur n'est jamais repris (NLPD). Les commentaires sont ignorés."""
    if item.get("type") not in (None, "post"):
        return None
    url = reddit_canonical_url(item)
    external_id = reddit_external_id(item.get("id"), url)
    if not external_id:
        return None
    body = item.get("selfText") or ""
    if body.strip() in ("[removed]", "[deleted]"):
        body = ""
    text = post_text(item.get("title"), body)
    if not text:
        return None
    return {
        "id": external_id,
        "platform": "Reddit",
        "text": text,
        "author": "unknown",  # jamais stocké (NLPD)
        "url": url,
        "created_at": item.get("createdAt") or "",
        "comments": item.get("numComments") or 0,
    }


def _reddit_items(client, run: Dict[str, Any], limit: int) -> List[Dict[str, Any]]:
    """Posts du run: dataset nommé « posts » s'il existe, sinon dataset par défaut."""
    dataset_id = (run.get("namedDatasetIds") or {}).get("posts") or run.get("defaultDatasetId")
    if not dataset_id:
        return []
    return list(client.dataset(dataset_id).list_items(limit=limit).items)


def scrape_reddit_apify(keywords: List[str], subreddits: List[str]) -> List[Dict[str, Any]]:
    """Reddit via l'Actor Apify config.APIFY_REDDIT_ACTOR_ID (SDK apify-client).

    UN seul run par niche et par passage, sur les subreddits de la niche: les
    listes /new/ ne dépendent pas de la requête, les relancer par requête
    paierait plusieurs fois les mêmes posts. Les mots-clés de la niche vont
    dans filterKeywords (posts écartés non facturés) puis sont revérifiés ici
    (keyword_match): seul un post qui contient un mot-clé est envoyé au FILTER,
    avec ce mot-clé en « query ».

    Sans token Apify: avertissement et []. Toute erreur (réseau, quota, délai,
    run en échec) est notée dans le log et donne []: X et Hacker News continuent.
    """
    keywords = [k for k in keywords if k]
    subreddits = [s for s in subreddits if s]
    if not config.APIFY_TOKEN:
        print("  ⚠️ Reddit (Apify): APIFY_API_TOKEN absent, Reddit ignoré (X et Hacker News continuent)")
        return []
    if not keywords or not subreddits:
        return []
    actor_id = config.APIFY_REDDIT_ACTOR_ID
    max_items = len(subreddits) * config.COLLECTION_LIMITS["reddit"]
    print(f"  👽 Reddit (Apify {actor_id}): {len(subreddits)} subreddit(s) en /new/, "
          f"{len(keywords)} mot(s)-clé(s), {config.COLLECTION_LIMITS['reddit']} posts max par subreddit...")
    if budget.apify_blocked(config.APIFY_REDDIT_MAX_CHARGE_USD, "Reddit (Apify)"):
        return []
    try:
        client = ApifyClient(config.APIFY_TOKEN)
        run = client.actor(actor_id).call(
            run_input=reddit_input(keywords, subreddits),
            max_items=max_items,
            max_total_charge_usd=Decimal(str(config.APIFY_REDDIT_MAX_CHARGE_USD)),
            timeout_secs=config.APIFY_REDDIT_TIMEOUT_SECS,
            wait_secs=config.APIFY_REDDIT_TIMEOUT_SECS + 30,
            logger=None,
        )
        if not run:
            print("  ⚠️ Reddit (Apify): aucun run renvoyé, Reddit ignoré")
            return []
        budget.add_apify_cost(run, config.APIFY_REDDIT_MAX_CHARGE_USD, "Reddit (Apify)")
        status = run.get("status")
        if status != "SUCCEEDED":
            print(f"  ⚠️ Reddit (Apify): run terminé avec le statut {status}, Reddit ignoré")
            return []
        items = _reddit_items(client, run, max_items)
    except Exception as e:
        print(f"  ⚠️ Reddit (Apify): erreur {_error_text(e)}, Reddit ignoré")
        return []

    posts, seen_ids, dropped = [], set(), 0
    for item in items:
        post = normalize_reddit_item(item)
        if not post or post["id"] in seen_ids:
            continue
        matched = keyword_match(post["text"], keywords)
        if not matched:
            dropped += 1  # filtre local: jamais envoyé au FILTER
            continue
        seen_ids.add(post["id"])
        posts.append({**post, "query": matched})
    RUN_STATS["reddit_posts"] += len(posts)
    print(f"  ✅ Reddit (Apify): {len(items)} élément(s) reçu(s), {len(posts)} post(s) retenu(s) "
          f"({dropped} sans mot-clé écarté(s))")
    return posts


HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"
HN_TAGS = "(ask_hn,comment)"
HN_WINDOW_DAYS = 7


def parse_hn_hits(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Réponse JSON Algolia HN -> posts du radar (Ask HN et commentaires)."""
    posts = []
    for hit in data.get("hits") or []:
        object_id = str(hit.get("objectID") or "").strip()
        if not object_id.isdigit():
            continue
        body = hit.get("story_text") or hit.get("comment_text") or ""
        text = post_text(hit.get("title"), body)
        if not text:
            continue
        posts.append({
            "id": f"hn:{object_id}",
            "platform": "HN",
            "text": text,
            "author": "unknown",  # jamais stocké (NLPD)
            "url": f"https://news.ycombinator.com/item?id={object_id}",
            "created_at": hit.get("created_at") or "",
            "comments": hit.get("num_comments") or 0,
        })
    return posts


def scrape_hackernews(query: str, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Recherche Hacker News via l'API publique Algolia (sans clé): Ask HN et
    commentaires des 7 derniers jours, les plus récents d'abord. Une erreur HTTP
    ou un délai dépassé donne [] avec un log (la collecte continue)."""
    now = now or datetime.now(timezone.utc)
    since = int((now - timedelta(days=HN_WINDOW_DAYS)).timestamp())
    params = {"query": query, "tags": HN_TAGS, "numericFilters": f"created_at_i>{since}",
              "hitsPerPage": str(config.COLLECTION_LIMITS["hn"])}
    print(f"  🟧 Hacker News (Algolia): '{query}'...")
    try:
        response = requests.get(HN_SEARCH_URL, params=params, timeout=config.HTTP_TIMEOUT,
                                headers={"User-Agent": config.HTTP_USER_AGENT})
        if response.status_code != 200:
            print(f"  ⚠️ Hacker News: HTTP {response.status_code}, requête ignorée")
            return []
        posts = parse_hn_hits(response.json())[:config.COLLECTION_LIMITS["hn"]]
    except Exception as e:
        print(f"  ⚠️ Hacker News: erreur {_error_text(e)}, requête ignorée")
        return []
    RUN_STATS["hn_posts"] += len(posts)
    print(f"  ✅ Hacker News: {len(posts)} post(s)")
    return posts


def post_datetime(post: Dict[str, Any]) -> Optional[datetime]:
    """Date d'un post: Snowflake pour X, champ created_at (ISO 8601) sinon."""
    when = tweet_datetime(post.get("id", ""))
    if when:
        return when
    raw = (post.get("created_at") or "").strip()
    if not raw:
        return None
    try:
        when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def collect_all_platforms(niche_name: str, niche_config: dict, dry_run: bool = False) -> List[Dict[str, Any]]:
    """
    Collecte sur toutes les plateformes pour une niche donnée.
    Gestion d'erreurs isolée : si une plateforme échoue, les autres continuent.
    """
    if dry_run:
        print(f"\n🧪 Mode DRY-RUN: Simulation de collecte pour '{niche_name}'")
        return _generate_demo_data(niche_name)

    all_results = []

    # TikTok (seulement si actif, voir config.ENABLED_PLATFORMS)
    tiktok_keywords = niche_config["keywords"][:2] if config.platform_enabled("tiktok") else []
    for keyword in tiktok_keywords:  # Limite à 2 mots-clés pour économiser
        try:
            results = scrape_tiktok(keyword)
            all_results.extend(results)
            time.sleep(2)  # Rate limiting basique
        except Exception as e:
            print(f"  ❌ TikTok échoué pour '{keyword}': {str(e)}")
            # Continue avec les autres plateformes

    # Instagram (seulement si actif)
    if config.platform_enabled("instagram"):
        try:
            results = scrape_instagram(niche_config["instagram_hashtags"])
            all_results.extend(results)
            time.sleep(2)
        except Exception as e:
            print(f"  ❌ Instagram échoué: {str(e)}")

    # X/Twitter
    x_keywords = niche_config["keywords"][:2] if config.platform_enabled("x") else []
    for keyword in x_keywords:
        try:
            if config.USE_APIFY_X:
                results = scrape_x_apify(keyword)
            else:
                results = scrape_x_duckduckgo(keyword)

            all_results.extend(results)
            time.sleep(2)
        except Exception as e:
            print(f"  ❌ X échoué pour '{keyword}': {str(e)}")

    print(f"  📊 Total collecté pour '{niche_name}': {len(all_results)} posts")
    return all_results


def _generate_demo_data(niche_name: str) -> List[Dict[str, Any]]:
    """Génère des données de démonstration pour le mode --dry-run (aucun appel réseau)."""
    demo_posts = [
        {
            "id": "x:1000000000000000001",
            "platform": "X",
            "text": "What's the best alternative to Notion AI? Need something for my team that's not so expensive. Any recommendations?",
            "author": "demo_user_1",
            "url": "https://x.com/demo/status/1000000000000000001",
            "created_at": "",
            "comments": 15
        },
        {
            "id": "x:1000000000000000002",
            "platform": "X",
            "text": "Quel logiciel pour faire mes factures en freelance ? Mon outil actuel est devenu trop cher.",
            "author": "demo_user_2",
            "url": "https://x.com/demo/status/1000000000000000002",
            "created_at": "",
            "comments": 4
        },
        {
            "id": "x:1000000000000000003",
            "platform": "X",
            "text": "Looking for a tool to schedule posts on X and LinkedIn, Buffer is too expensive for a solo founder.",
            "author": "demo_user_3",
            "url": "https://x.com/demo/status/1000000000000000003",
            "created_at": "",
            "comments": 7
        }
    ]

    print(f"  🧪 Généré {len(demo_posts)} posts de démonstration")
    return demo_posts


if __name__ == "__main__":
    # Test du scraper en mode dry-run
    print("Test du scraper en mode dry-run...")
    test_niche = {
        "keywords": ["test"],
        "instagram_hashtags": ["test"]
    }
    results = collect_all_platforms("Test Niche", test_niche, dry_run=True)
    print(f"\n✅ Test terminé: {len(results)} résultats générés")
