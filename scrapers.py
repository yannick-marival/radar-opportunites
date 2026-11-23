"""
Collecte multi-plateformes résiliente (TikTok, Instagram, X/Twitter).
Utilise Apify et DuckDuckGo avec gestion d'erreurs isolée par plateforme.
"""
import re
import time
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from apify_client import ApifyClient
try:
    from ddgs import DDGS
except ImportError:
    # Fallback to old package name
    from duckduckgo_search import DDGS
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
RUN_STATS = {"ddg_queries": 0, "ddg_results": 0}


def reset_run_stats():
    RUN_STATS.update(ddg_queries=0, ddg_results=0)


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
        run = client.actor(config.APIFY_ACTORS["tiktok"]).call(run_input=run_input)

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
        run = client.actor(config.APIFY_ACTORS["instagram"]).call(run_input=run_input)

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
        run = client.actor(config.APIFY_ACTORS["x_twitter"]).call(run_input=run_input)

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
