"""
Collecte multi-plateformes résiliente (TikTok, Instagram, X/Twitter).
Utilise Apify et DuckDuckGo avec gestion d'erreurs isolée par plateforme.
"""
import re
import time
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


def scrape_x_duckduckgo(query: str) -> List[Dict[str, Any]]:
    """
    Collecte sur X/Twitter via DuckDuckGo (100% gratuit).
    Recherche 'site:x.com + mots-clés' avec filtre 24h.
    """
    try:
        ddgs_query = f"site:x.com {query}"
        print(f"  🦆 X (DuckDuckGo): Recherche pour '{ddgs_query}'...")

        with DDGS() as ddgs:
            search_results = list(ddgs.text(
                ddgs_query,
                region="wt-wt",
                safesearch="off",
                timelimit="d",  # Dernières 24 heures
                max_results=config.COLLECTION_LIMITS["duckduckgo"]
            ))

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
                "created_at": "",  # Pas de date précise via DDG
                "comments": 0,
                "raw_data": item
            })

        print(f"  ✅ X (DuckDuckGo): {len(results)} tweets retenus ({skipped} sans /status/ ignorés)")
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
    """Génère des données de démonstration réalistes pour le mode --dry-run."""
    demo_posts = [
        {
            "id": "demo_tiktok_1",
            "platform": "TikTok",
            "text": "Anyone know a good video editor for TikTok content? Need someone ASAP for my brand, budget is around $500/month for 15 videos. DM me!",
            "author": "startup_founder",
            "url": "https://tiktok.com/@demo/video/123",
            "created_at": "2024-01-15",
            "comments": 12
        },
        {
            "id": "demo_instagram_1",
            "platform": "Instagram",
            "text": "URGENT: My Shopify store checkout is broken and I'm losing sales. Need a developer who can fix this TODAY. Will pay premium for fast work. #shopifyhelp",
            "author": "ecommerce_store",
            "url": "https://instagram.com/p/demo123",
            "created_at": "2024-01-15",
            "comments": 8
        },
        {
            "id": "demo_x_1",
            "platform": "X",
            "text": "Looking for someone who can automate my lead generation workflow with Make.com or n8n. I have the process mapped out, just need technical help. Budget: $1000-1500",
            "author": "saas_founder",
            "url": "https://x.com/demo/status/123",
            "created_at": "2024-01-15",
            "comments": 5
        },
        {
            "id": "demo_x_2",
            "platform": "X",
            "text": "What's the best alternative to Notion AI? Need something for my team that's not so expensive. Any recommendations?",
            "author": "product_manager",
            "url": "https://x.com/demo/status/124",
            "created_at": "2024-01-15",
            "comments": 15
        }
    ]

    # Filtre selon la niche
    relevant_keywords = ["video", "shopify", "automate", "alternative", "landing"]
    filtered = [
        p for p in demo_posts
        if any(kw in p["text"].lower() for kw in relevant_keywords)
    ]

    print(f"  🧪 Généré {len(filtered)} posts de démonstration")
    return filtered[:3]  # Limite à 3 pour le test


if __name__ == "__main__":
    # Test du scraper en mode dry-run
    print("Test du scraper en mode dry-run...")
    test_niche = {
        "keywords": ["test"],
        "instagram_hashtags": ["test"]
    }
    results = collect_all_platforms("Test Niche", test_niche, dry_run=True)
    print(f"\n✅ Test terminé: {len(results)} résultats générés")
