"""
Pipeline gratuit --trends (radar.py --trends): tendances produits et idées de Micro-SaaS.

1. Collecte gratuite, sans clé ni Apify (sauf repli payant opt-in TRENDS_REDDIT_VIA_APIFY,
   voir collect_reddit_apify):
   - Reddit, API officielle OAuth (jeton « application only », REDDIT_CLIENT_ID et
     REDDIT_CLIENT_SECRET, User-Agent dédié): listes /hot et /new de deux familles de
     subreddits, produits physiques (config.TRENDS_PRODUCT_SUBS) et frustrations / idées
     d'outils (config.TRENDS_SAAS_SUBS). Le JSON public sans compte est refusé (HTTP 403,
     constaté le 2026-11-25). Identifiants absents, jeton refusé ou première erreur sur une
     liste: avertissement, Reddit ignoré pour ce passage, Hacker News et l'indice Google
     Suggest continuent.
   - Hacker News, API officielle Firebase (hacker-news.firebaseio.com/v0): listes
     showstories (nouveaux outils) et askstories (demandes), puis un appel par item.
   - Product Hunt, flux Atom public (www.producthunt.com/feed): nouveaux produits et
     outils lancés. Le nom de l'auteur du flux n'est jamais lu.
   - Google News US, flux RSS de recherche (news.google.com/rss/search, hl=en-US,
     gl=US, une requête par config.TRENDS_GNEWS_QUERIES, limitée aux derniers jours; par
     défaut une seule, ciblée sur les ruptures et la viralité): tendances produits grand
     public, croisées ensuite avec l'indice Google Suggest CH/FR. Pas de recherche de prix
     (price_probe): un titre d'article ne nomme pas un produit précis.
     Le flux est réservé par Google à un usage personnel et non commercial.
   - Google Trends, flux RSS officiel des recherches en forte hausse
     (trends.google.com/trending/rss?geo=XX, un flux par pays de config.TRENDS_GTRENDS_GEOS):
     sujet recherché, volume approximatif (« 2000+ ») et titres d'actualité liés. Famille
     « evenement »: le QUALIFIER cherche les produits dérivés légaux, accessoires hardware
     ou logiciels à promouvoir en affiliation (jamais de contrefaçon ni de piratage); le
     kit de lancement (scripts vidéo dans launches/) suit la règle LAUNCH_MIN_SCORE.
   Un flux RSS en erreur (HTTP, réseau, XML invalide): avertissement, flux ignoré, le
   reste du passage continue. XML avec DTD ou de plus de TRENDS_RSS_MAX_BYTES refusé.
2. Pré-filtre Python, AVANT tout appel IA: moins de 72 h, jamais vu par --trends,
   Reddit: score >= 40 ou >= 12 commentaires; Hacker News: score >= 30. Les plus
   engageants d'abord, au plus config.TRENDS_MAX_ANALYSES analyses par passage. Les flux
   RSS n'ont ni votes ni commentaires: les TRENDS_RSS_MAX_PER_SOURCE plus récents de
   chaque flux sont analysés en plus.
3. Qualification IA courte (LLMClient.qualify_trend): score, type d'opportunité, nom,
   mot-clé anglais, signal de demande, risques. JSON strict, texte brut.
4. Indice d'arbitrage géographique: nombre de suggestions Google (suggestqueries, endpoint
   public NON documenté, 10 au plus) du mot-clé anglais aux États-Unis et du mot-clé
   français en Suisse et en France (un mot anglais donne les mêmes suggestions partout,
   vérifié le 2026-11-25). Ce n'est PAS une mesure de volume de recherche, seulement un
   indice grossier: « quelqu'un tape-t-il déjà ça ici ? ». Au premier refus ou erreur,
   l'indice est « indisponible » pour le reste du passage.
5. Stockage (table trends), fiche Telegram si score >= TRENDS_ALERT_SCORE, une seule fois.

NLPD: aucun pseudo d'auteur n'est lu, stocké ni envoyé au LLM; seuls le titre, le
texte du post et son lien sont utilisés. Purge après 90 jours.
"""
import hashlib
import html
import json
import math
import os
import re
import tempfile
import time
import urllib.parse
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional

import requests

import budget
import affiliate_matcher
import config
import database
import ecommerce_telegram
import guardrails
import scoring
import launchpad
import price_probe
import scrapers
from llm_client import LLMClient, UnpricedModelError

REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_LISTING_URL = "https://oauth.reddit.com/r/{sub}/{listing}"
HN_API = "https://hacker-news.firebaseio.com/v0"
SUGGEST_URL = "https://suggestqueries.google.com/complete/search"
PRODUCT_HUNT = "Product Hunt"
GOOGLE_NEWS = "Google News"
GOOGLE_TRENDS = "Google Trends"
X_SOURCE = "X"
RSS_SOURCES = (PRODUCT_HUNT, GOOGLE_NEWS, GOOGLE_TRENDS)  # sans votes ni commentaires
KIND_EVENT = "evenement"  # sujet Google Trends: événement, jeu, sortie, saison
ATOM = "{http://www.w3.org/2005/Atom}"
HT = "{https://trends.google.com/trending/rss}"
PH_FOOTER = ("Discussion", "|", "Link", "Discussion | Link")
MAX_LLM_CHARS = 2500
# Garde-fou marques protégées: tous les textes de la fiche (une marque citée seulement dans la
# voix off ou la disponibilité a échappé au contrôle le 2026-11-28: maillots HSV et Bayern)
TREND_BRAND_FIELDS = ["name", "exact_name", "keyword", "keyword_fr", "availability_detail", "screen_text", "voice_over", "post_caption", "script_hook", "script_demo", "script_cta"]
SEEN_PREFIX = "trends:"  # clé seen_posts propre à --trends (le radar principal garde les siennes)

ARBITRAGE_VIRGIN = "Vierge en CH/FR (indice)"
ARBITRAGE_EMERGING = "Émergent en CH/FR (indice)"
ARBITRAGE_PRESENT = "Déjà recherché en CH/FR"
ARBITRAGE_NO_US = "Pas de demande US mesurable"
ARBITRAGE_UNKNOWN = "Indice indisponible"


def _get(url: str, params: Optional[Dict[str, Any]] = None,
         headers: Optional[Dict[str, str]] = None) -> requests.Response:
    return requests.get(url, params=params, timeout=config.HTTP_TIMEOUT,
                        headers={"User-Agent": config.TRENDS_USER_AGENT, **(headers or {})})


def _pause():
    if config.TRENDS_REQUEST_PAUSE_SECS > 0:
        time.sleep(config.TRENDS_REQUEST_PAUSE_SECS)


# --- Reddit (API officielle OAuth) --------------------------------------------------

def _redact(text: str) -> str:
    for secret in (config.REDDIT_CLIENT_SECRET, config.REDDIT_CLIENT_ID):
        if secret:
            text = text.replace(secret, "***")
    return text


def reddit_token() -> Optional[str]:
    """Jeton OAuth « application only » (lecture seule). None, avec un avertissement,
    si les identifiants manquent ou si Reddit refuse. Le secret n'apparaît jamais dans le log."""
    if not config.REDDIT_CLIENT_ID or not config.REDDIT_CLIENT_SECRET:
        print("  ⚠️ Reddit: REDDIT_CLIENT_ID ou REDDIT_CLIENT_SECRET absent, Reddit ignoré "
              "(Hacker News et Google Suggest continuent)")
        return None
    try:
        response = requests.post(REDDIT_TOKEN_URL, data={"grant_type": "client_credentials"},
                                 auth=(config.REDDIT_CLIENT_ID, config.REDDIT_CLIENT_SECRET),
                                 headers={"User-Agent": config.TRENDS_USER_AGENT}, timeout=config.HTTP_TIMEOUT)
        if response.status_code != 200:
            print(f"  ⚠️ Reddit: jeton OAuth refusé (HTTP {response.status_code}), Reddit ignoré pour ce passage "
                  f"(Hacker News et Google Suggest continuent)")
            return None
        token = (response.json() or {}).get("access_token")
    except Exception as e:
        print(f"  ⚠️ Reddit: erreur {_redact(scrapers._error_text(e))} à la demande du jeton OAuth, "
              f"Reddit ignoré pour ce passage")
        return None
    if not isinstance(token, str) or not token:
        print("  ⚠️ Reddit: réponse OAuth sans jeton, Reddit ignoré pour ce passage")
        return None
    return token

def normalize_reddit_post(data: Dict[str, Any], kind: str) -> Optional[Dict[str, Any]]:
    """Post d'une liste Reddit -> tendance. None pour un post épinglé, NSFW, ou sans id.
    Le pseudo de l'auteur n'est jamais lu."""
    if data.get("stickied") or data.get("over_18"):
        return None
    external_id = scrapers.reddit_external_id(data.get("name") or data.get("id"))
    created = data.get("created_utc")
    if not external_id or not isinstance(created, (int, float)):
        return None
    return {
        "id": external_id, "source": "Reddit", "community": f"r/{data.get('subreddit') or '?'}",
        "kind": kind, "url": scrapers.reddit_canonical_url(data),
        "title": str(data.get("title") or "").strip(),
        "text": scrapers.truncate_text(str(data.get("selftext") or ""), MAX_LLM_CHARS),
        "points": int(data.get("score") or 0), "comments": int(data.get("num_comments") or 0),
        "created": datetime.fromtimestamp(created, tz=timezone.utc),
    }


def collect_reddit() -> List[Dict[str, Any]]:
    """Listes /hot et /new de chaque subreddit via OAuth. Sans jeton: []. Premier refus
    (HTTP 403, 429, 5xx...) ou erreur réseau: Reddit abandonné pour ce passage (les posts
    déjà lus sont gardés), sans plantage. Sans identifiants et avec
    TRENDS_REDDIT_VIA_APIFY: repli payant collect_reddit_apify()."""
    if config.TRENDS_REDDIT_VIA_APIFY and not (config.REDDIT_CLIENT_ID and config.REDDIT_CLIENT_SECRET):
        return collect_reddit_apify()
    token = reddit_token()
    if not token:
        return []
    auth = {"Authorization": f"bearer {token}"}
    families = [("produit", config.TRENDS_PRODUCT_SUBS), ("saas", config.TRENDS_SAAS_SUBS)]
    posts: List[Dict[str, Any]] = []
    requests_done = 0
    for kind, subs in families:
        for sub in subs:
            for listing in config.TRENDS_REDDIT_LISTINGS:
                if requests_done:
                    _pause()
                requests_done += 1
                url = REDDIT_LISTING_URL.format(sub=sub, listing=listing)
                try:
                    response = _get(url, {"limit": config.TRENDS_REDDIT_LIMIT, "raw_json": 1}, auth)
                    if response.status_code != 200:
                        print(f"  ⚠️ Reddit (OAuth): HTTP {response.status_code} sur r/{sub}/{listing}, "
                              f"Reddit abandonné pour ce passage (Hacker News et Google Suggest continuent)")
                        return posts
                    children = (response.json().get("data") or {}).get("children") or []
                except Exception as e:
                    print(f"  ⚠️ Reddit (OAuth): erreur {_redact(scrapers._error_text(e))} sur r/{sub}/{listing}, "
                          f"Reddit abandonné pour ce passage (Hacker News et Google Suggest continuent)")
                    return posts
                for child in children:
                    post = normalize_reddit_post((child or {}).get("data") or {}, kind)
                    if post:
                        posts.append(post)
    print(f"  👽 Reddit (OAuth): {len(posts)} post(s) sur {requests_done} liste(s)")
    return posts


# --- Reddit (repli payant via Apify, opt-in) ------------------------------------------

def _apify_created(value: Any) -> Optional[datetime]:
    try:
        created = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return created if created.tzinfo else created.replace(tzinfo=timezone.utc)


def normalize_apify_reddit_post(item: Dict[str, Any], kinds: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """Post de l'Actor Reddit -> tendance (même format que normalize_reddit_post). None pour
    un commentaire, un post épinglé ou NSFW, sans id ni date, ou d'un subreddit non suivi.
    Le pseudo de l'auteur n'est jamais lu."""
    if item.get("type") not in (None, "post") or item.get("isStickied") or item.get("isNSFW"):
        return None
    sub = str(item.get("subreddit") or "").strip()
    sub = sub[2:] if sub.lower().startswith("r/") else sub
    kind = kinds.get(sub.lower())
    url = scrapers.reddit_canonical_url(item)
    external_id = scrapers.reddit_external_id(item.get("id"), url)
    created = _apify_created(item.get("createdAt"))
    if not kind or not external_id or created is None:
        return None
    body = str(item.get("selfText") or "")
    if body.strip() in ("[removed]", "[deleted]"):
        body = ""
    try:
        points, comments = int(item.get("score") or 0), int(item.get("numComments") or 0)
    except (TypeError, ValueError):
        return None
    return {
        "id": external_id, "source": "Reddit", "community": f"r/{sub}", "kind": kind, "url": url,
        "title": str(item.get("title") or "").strip(),
        "text": scrapers.truncate_text(body, MAX_LLM_CHARS),
        "points": points, "comments": comments, "created": created,
    }


def collect_reddit_apify() -> List[Dict[str, Any]]:
    """Listes /hot/ de TRENDS_PRODUCT_SUBS et TRENDS_SAAS_SUBS en UN run de l'Actor Reddit
    (TRENDS_APIFY_REDDIT_POSTS_PER_SUB posts par subreddit, sans commentaires ni filtre de
    mots-clés). Plafond TRENDS_APIFY_REDDIT_MAX_CHARGE_USD par run, coupe-circuit hebdomadaire.
    Sans token, budget dépassé ou erreur: avertissement et [], le reste continue."""
    label = "Reddit (Apify, repli payant)"
    if not config.APIFY_TOKEN:
        print(f"  ⚠️ {label}: APIFY_API_TOKEN absent, Reddit ignoré (Hacker News et Google Suggest continuent)")
        return []
    kinds = {sub.lower(): kind for kind, subs in (("saas", config.TRENDS_SAAS_SUBS),
                                                  ("produit", config.TRENDS_PRODUCT_SUBS)) for sub in subs}
    if not kinds:
        return []
    cap = config.TRENDS_APIFY_REDDIT_MAX_CHARGE_USD
    per_sub = config.TRENDS_APIFY_REDDIT_POSTS_PER_SUB
    max_items = len(kinds) * per_sub
    subs = config.TRENDS_PRODUCT_SUBS + [s for s in config.TRENDS_SAAS_SUBS if s.lower() not in
                                         {p.lower() for p in config.TRENDS_PRODUCT_SUBS}]
    print(f"  👽 {label}: {len(subs)} subreddit(s) en /hot/, {per_sub} posts max par subreddit, "
          f"plafond {cap} $...")
    if budget.apify_blocked(cap, label):
        return []
    try:
        client = scrapers.ApifyClient(config.APIFY_TOKEN)
        run = client.actor(config.APIFY_REDDIT_ACTOR_ID).call(
            run_input={"urls": [{"url": f"https://www.reddit.com/r/{sub}/"} for sub in subs],
                       "sort": "hot", "maxPostsPerSource": per_sub, "includeComments": False},
            max_items=max_items,
            max_total_charge_usd=Decimal(str(cap)),
            timeout_secs=config.APIFY_REDDIT_TIMEOUT_SECS,
            wait_secs=config.APIFY_REDDIT_TIMEOUT_SECS + 30,
            logger=None,
        )
        if not run:
            print(f"  ⚠️ {label}: aucun run renvoyé, Reddit ignoré")
            return []
        cost = budget.add_apify_cost(run, cap, label, source="Reddit")
        if run.get("status") != "SUCCEEDED" and not apify_partial(run, label, "Reddit"):
            return []
        items = scrapers._reddit_items(client, run, max_items)
    except Exception as e:
        print(f"  ⚠️ {label}: erreur {scrapers._error_text(e)}, Reddit ignoré")
        return []
    posts, ids = [], set()
    for item in items:
        post = normalize_apify_reddit_post(item, kinds)
        if post and post["id"] not in ids:
            ids.add(post["id"])
            posts.append(post)
    print(f"  👽 {label}: {len(posts)} post(s) sur {len(items)} élément(s), coût {cost:.4f} $")
    return posts


# --- X (repli payant via Apify, opt-in) -----------------------------------------------

X_COMMUNITIES = {"produit": "produits viraux", "saas": "idées d'outils"}


def _x_created(value: Any) -> Optional[datetime]:
    """« Thu Oct 17 09:30:41 +0000 2024 » (format X) ou ISO 8601 -> datetime UTC, sinon None."""
    text = str(value or "").strip()
    for parse in (lambda s: datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y"),
                  lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))):
        try:
            created = parse(text)
        except ValueError:
            continue
        return created if created.tzinfo else created.replace(tzinfo=timezone.utc)
    return None


def x_min_likes(kind: str) -> int:
    """Seuil de likes X: plus bas pour les idées d'outils (0 tweet à 50 likes, constaté le 2026-11-28)."""
    return config.TRENDS_X_SAAS_MIN_LIKES if kind == "saas" else config.TRENDS_X_MIN_LIKES


def apify_partial(run: Dict[str, Any], label: str, what: str) -> bool:
    """True si un run non réussi a pu laisser des éléments déjà facturés à garder: arrêté
    par le plafond de facturation (ABORTED, constaté le 2026-11-28: 17 posts Reddit payés
    0,15 $ puis jetés) ou délai dépassé (TIMED-OUT). Sinon avertissement et False."""
    status = run.get("status")
    if status in ("ABORTED", "TIMED-OUT"):
        print(f"  ⚠️ {label}: run arrêté ({status}, plafond de facturation ou délai), "
              f"éléments déjà collectés et facturés gardés")
        return True
    print(f"  ⚠️ {label}: run terminé avec le statut {status}, {what} ignoré(e)")
    return False


def x_search_term(query: str, now: datetime, kind: str = "produit") -> str:
    """Recherche X: phrase exacte, anglais, sans réponses ni retweets, assez de likes, récente."""
    since = (now - timedelta(hours=config.TRENDS_MAX_AGE_HOURS)).strftime("%Y-%m-%d")
    phrase = query.replace('"', "").strip()
    return (f'"{phrase}" lang:en -filter:replies -filter:nativeretweets '
            f"min_faves:{x_min_likes(kind)} since:{since}")


def normalize_x_tweet(item: Dict[str, Any], kind: str) -> Optional[Dict[str, Any]]:
    """Tweet de l'Actor -> tendance. None pour une réponse, un retweet, sans id ni date.
    L'auteur n'est jamais lu."""
    if item.get("type") not in (None, "tweet") or item.get("isReply") or item.get("isRetweet"):
        return None
    url = str(item.get("url") or item.get("twitterUrl") or "").split("?")[0]
    external_id = scrapers.x_external_id(url)
    created = _x_created(item.get("createdAt"))
    text = " ".join(str(item.get("text") or "").split())
    if not external_id or created is None or not text:
        return None
    try:
        likes, replies = int(item.get("likeCount") or 0), int(item.get("replyCount") or 0)
    except (TypeError, ValueError):
        return None
    return {
        "id": external_id, "source": X_SOURCE, "community": X_COMMUNITIES[kind], "kind": kind,
        "url": url, "title": scrapers.truncate_text(text, 200),
        "text": scrapers.truncate_text(text, MAX_LLM_CHARS),
        "points": likes, "comments": replies, "created": created,
    }


def collect_x_apify(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Un run de l'Actor X par famille (TRENDS_X_PRODUCT_QUERIES, TRENDS_X_SAAS_QUERIES),
    TRENDS_X_ITEMS_PER_QUERY tweets par requête, plafond TRENDS_X_MAX_CHARGE_USD partagé
    entre les runs, coupe-circuit hebdomadaire. Sans token, budget dépassé ou erreur:
    avertissement, famille ignorée, le reste continue."""
    label = "X (Apify, repli payant)"
    if not config.APIFY_TOKEN:
        print(f"  ⚠️ {label}: APIFY_API_TOKEN absent, X ignoré")
        return []
    now = now or datetime.now(timezone.utc)
    families = [(kind, queries) for kind, queries in (("produit", config.TRENDS_X_PRODUCT_QUERIES),
                                                      ("saas", config.TRENDS_X_SAAS_QUERIES)) if queries]
    if not families:
        return []
    cap = round(config.TRENDS_X_MAX_CHARGE_USD / len(families), 4)
    per_query = config.TRENDS_X_ITEMS_PER_QUERY
    posts, ids = [], set()
    for kind, queries in families:
        max_items = len(queries) * per_query
        print(f"  🐦 {label}: {len(queries)} requête(s) {X_COMMUNITIES[kind]}, {per_query} tweets par requête, "
              f"plafond {cap} $...")
        if budget.apify_blocked(cap, label):
            return posts
        try:
            client = scrapers.ApifyClient(config.APIFY_TOKEN)
            run = client.actor(config.APIFY_ACTORS["x_twitter"]).call(
                run_input={"searchTerms": [x_search_term(q, now, kind) for q in queries],
                           "maxItems": per_query, "queryType": "Latest"},
                max_items=max_items,
                max_total_charge_usd=Decimal(str(cap)),
                timeout_secs=config.APIFY_REDDIT_TIMEOUT_SECS,
                wait_secs=config.APIFY_REDDIT_TIMEOUT_SECS + 30,
                logger=None,
            )
            if not run:
                print(f"  ⚠️ {label}: aucun run renvoyé, famille {X_COMMUNITIES[kind]} ignorée")
                continue
            cost = budget.add_apify_cost(run, cap, label, source=X_SOURCE)
            if run.get("status") != "SUCCEEDED" and not apify_partial(run, label, f"famille {X_COMMUNITIES[kind]}"):
                continue
            dataset_id = run.get("defaultDatasetId")
            items = list(client.dataset(dataset_id).list_items(limit=max_items).items) if dataset_id else []
        except Exception as e:
            print(f"  ⚠️ {label}: erreur {scrapers._error_text(e)}, famille {X_COMMUNITIES[kind]} ignorée")
            continue
        kept = 0
        for item in items:
            post = normalize_x_tweet(item, kind)
            if post and post["id"] not in ids:
                ids.add(post["id"])
                posts.append(post)
                kept += 1
        print(f"  🐦 {label}: {kept} tweet(s) {X_COMMUNITIES[kind]} sur {len(items)} élément(s), coût {cost:.4f} $")
    return posts


# --- Hacker News (API officielle Firebase) ----------------------------------------

def normalize_hn_item(item: Dict[str, Any], community: str) -> Optional[Dict[str, Any]]:
    if not isinstance(item, dict) or item.get("deleted") or item.get("dead") or item.get("type") != "story":
        return None
    if not isinstance(item.get("id"), int) or not isinstance(item.get("time"), (int, float)):
        return None
    return {
        "id": f"hn:{item['id']}", "source": "Hacker News", "community": community, "kind": "saas",
        "url": f"https://news.ycombinator.com/item?id={item['id']}",
        "title": str(item.get("title") or "").strip(),
        "text": scrapers.truncate_text(scrapers.html_to_text(item.get("text")), MAX_LLM_CHARS),
        "points": int(item.get("score") or 0), "comments": int(item.get("descendants") or 0),
        "created": datetime.fromtimestamp(item["time"], tz=timezone.utc),
    }


def collect_hn() -> List[Dict[str, Any]]:
    """Show HN et Ask HN: les TRENDS_HN_MAX_ITEMS premiers items de chaque liste. Une
    erreur sur une liste l'ignore, une erreur sur un item l'ignore."""
    posts = []
    for listing, community in config.TRENDS_HN_LISTS:
        try:
            response = _get(f"{HN_API}/{listing}.json")
            if response.status_code != 200:
                print(f"  ⚠️ Hacker News (API): HTTP {response.status_code} sur {listing}, liste ignorée")
                continue
            ids = [i for i in (response.json() or []) if isinstance(i, int)][:config.TRENDS_HN_MAX_ITEMS]
        except Exception as e:
            print(f"  ⚠️ Hacker News (API): erreur {scrapers._error_text(e)} sur {listing}, liste ignorée")
            continue
        for item_id in ids:
            try:
                response = _get(f"{HN_API}/item/{item_id}.json")
                item = response.json() if response.status_code == 200 else None
            except Exception:
                item = None
            post = normalize_hn_item(item, community) if item else None
            if post:
                posts.append(post)
    print(f"  🟧 Hacker News (API officielle): {len(posts)} post(s)")
    return posts


# --- Flux RSS (Product Hunt, Google News US) ----------------------------------------

def parse_feed(content: bytes) -> ET.Element:
    """XML d'un flux. Refuse un flux trop gros ou avec DTD (pas d'expansion d'entités)."""
    if len(content) > config.TRENDS_RSS_MAX_BYTES:
        raise ValueError(f"flux de {len(content)} octets, plus de {config.TRENDS_RSS_MAX_BYTES}")
    if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
        raise ValueError("flux avec DTD refusé")
    return ET.fromstring(content)


def _fetch_feed(label: str, url: str, params: Optional[Dict[str, Any]] = None) -> Optional[ET.Element]:
    """Flux parsé, ou None avec un avertissement (HTTP, réseau, XML invalide)."""
    try:
        response = _get(url, params)
        if response.status_code != 200:
            print(f"  ⚠️ {label}: HTTP {response.status_code}, flux ignoré pour ce passage")
            return None
        return parse_feed(response.content)
    except Exception as e:
        print(f"  ⚠️ {label}: erreur {scrapers._error_text(e)}, flux ignoré pour ce passage")
        return None


def _text(node: Optional[ET.Element]) -> str:
    return (node.text or "").strip() if node is not None else ""


def normalize_product_hunt_entry(entry: ET.Element) -> Optional[Dict[str, Any]]:
    """Entrée Atom Product Hunt -> tendance. L'auteur (<author>) n'est jamais lu."""
    match = re.search(r"Post/(\d+)$", _text(entry.find(f"{ATOM}id")))
    title = _text(entry.find(f"{ATOM}title"))
    link = next((l.get("href") for l in entry.findall(f"{ATOM}link") if l.get("rel", "alternate") == "alternate"), "")
    try:
        created = datetime.fromisoformat(_text(entry.find(f"{ATOM}published")))
    except ValueError:
        return None
    if not match or not title or created.tzinfo is None:
        return None
    lines = scrapers.html_to_text(_text(entry.find(f"{ATOM}content"))).splitlines()
    tagline = "\n".join(line for line in lines if line.strip() not in PH_FOOTER)  # liens du flux retirés
    return {
        "id": f"ph:{match.group(1)}", "source": PRODUCT_HUNT, "community": "Lancements", "kind": "saas",
        "url": link if str(link).startswith("https://") else "", "title": title,
        "text": scrapers.truncate_text(tagline, MAX_LLM_CHARS), "points": 0, "comments": 0,
        "created": created.astimezone(timezone.utc),
    }


def collect_product_hunt() -> List[Dict[str, Any]]:
    root = _fetch_feed("Product Hunt (RSS)", config.TRENDS_PRODUCT_HUNT_FEED)
    if root is None:
        return []
    posts = [p for p in (normalize_product_hunt_entry(e) for e in root.findall(f"{ATOM}entry")) if p]
    print(f"  🐱 Product Hunt (RSS): {len(posts)} lancement(s)")
    return posts


def normalize_gnews_item(item: ET.Element, query: str) -> Optional[Dict[str, Any]]:
    """Article Google News -> tendance. Titre « Titre - Média »: le média est gardé à part."""
    guid, raw_title, link = _text(item.find("guid")), _text(item.find("title")), _text(item.find("link"))
    try:
        created = parsedate_to_datetime(_text(item.find("pubDate")))
    except (TypeError, ValueError):
        return None
    if not guid or not raw_title or created is None or created.tzinfo is None:
        return None
    title, _, outlet = raw_title.rpartition(" - ")
    title, outlet = (title, outlet) if title else (raw_title, "")
    return {
        "id": "gnews:" + hashlib.sha256(guid.encode("utf-8")).hexdigest()[:16], "source": GOOGLE_NEWS,
        "community": "US", "kind": "produit", "url": link if link.startswith("https://") else "",
        "title": title, "text": f"Média: {outlet or '?'}\nRecherche Google News: {query}",
        "points": 0, "comments": 0, "created": created.astimezone(timezone.utc),
    }


def collect_google_news() -> List[Dict[str, Any]]:
    """Une recherche Google News US par requête, limitée aux derniers jours. Première
    erreur: les requêtes suivantes sont abandonnées pour ce passage (articles lus gardés)."""
    days = max(1, math.ceil(config.TRENDS_MAX_AGE_HOURS / 24))
    posts: List[Dict[str, Any]] = []
    for index, query in enumerate(config.TRENDS_GNEWS_QUERIES):
        if index:
            _pause()
        root = _fetch_feed(f"Google News US (RSS, « {query} »)", config.TRENDS_GNEWS_URL,
                           {"q": f"{query} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
        if root is None:
            print("  ⚠️ Google News US: requêtes suivantes abandonnées pour ce passage")
            break
        posts += [p for p in (normalize_gnews_item(i, query) for i in root.iter("item")) if p]
    print(f"  📰 Google News US (RSS): {len(posts)} article(s)")
    return posts


def parse_traffic(text: str) -> int:
    """« 2000+ » -> 2000, « 1,000+ » -> 1000, « 20K+ » -> 20000; 0 si illisible."""
    match = re.match(r"\s*(\d[\d,]*(?:\.\d+)?)\s*([KkMm]?)", text or "")
    if not match:
        return 0
    value = float(match.group(1).replace(",", ""))
    return int(value * {"k": 1_000, "m": 1_000_000}.get(match.group(2).lower(), 1))


def normalize_gtrends_item(item: ET.Element, geo: str) -> Optional[Dict[str, Any]]:
    """Sujet Google Trends -> tendance. Id stable par pays et par sujet: un sujet qui reste
    en tête plusieurs jours n'est analysé qu'une fois. Seuls les titres d'actualité et le
    nom des médias sont lus (pas les images)."""
    title = " ".join(_text(item.find("title")).split())
    try:
        created = parsedate_to_datetime(_text(item.find("pubDate")))
    except (TypeError, ValueError):
        return None
    if not title or created is None or created.tzinfo is None:
        return None
    geo = geo.upper()
    traffic = parse_traffic(_text(item.find(f"{HT}approx_traffic")))
    news = []
    for node in item.findall(f"{HT}news_item")[:config.TRENDS_GTRENDS_NEWS]:
        headline = _text(node.find(f"{HT}news_item_title"))
        if headline:
            news.append(f"- {headline} ({_text(node.find(f'{HT}news_item_source')) or '?'})")
    text = (f"Sujet en forte hausse sur Google {geo}: environ {traffic}+ recherches\n"
            "Actualités liées:\n" + ("\n".join(news) or "(aucune)"))
    return {
        "id": f"gtrends:{geo.lower()}:" + hashlib.sha256(title.lower().encode("utf-8")).hexdigest()[:16],
        "source": GOOGLE_TRENDS, "community": geo, "kind": KIND_EVENT,
        "url": "https://trends.google.com/trends/explore?" + urllib.parse.urlencode({"geo": geo, "q": title}),
        "title": title, "text": scrapers.truncate_text(text, MAX_LLM_CHARS),
        "points": traffic, "comments": 0, "created": created.astimezone(timezone.utc),
    }


def collect_google_trends() -> List[Dict[str, Any]]:
    """Un flux par pays; un pays en erreur est ignoré, les autres continuent."""
    posts: List[Dict[str, Any]] = []
    for index, geo in enumerate(config.TRENDS_GTRENDS_GEOS):
        if index:
            _pause()
        root = _fetch_feed(f"Google Trends {geo} (RSS)", config.TRENDS_GTRENDS_URL, {"geo": geo})
        if root is not None:
            posts += [p for p in (normalize_gtrends_item(i, geo) for i in root.iter("item")) if p]
    print(f"  📊 Google Trends (RSS, {', '.join(config.TRENDS_GTRENDS_GEOS)}): {len(posts)} sujet(s) en hausse")
    return posts


def collect_all() -> List[Dict[str, Any]]:
    """Toutes les sources: chacune gère ses erreurs, aucune n'arrête les autres."""
    paused = [name for name, on in (("Hacker News", config.TRENDS_HACKER_NEWS),
                                    ("Product Hunt", config.TRENDS_PRODUCT_HUNT)) if not on]
    if paused:
        print(f"  ⏸️ Sources en pause: {', '.join(paused)} (TRENDS_HACKER_NEWS / TRENDS_PRODUCT_HUNT=true pour réactiver)")
    return (collect_reddit() + (collect_hn() if config.TRENDS_HACKER_NEWS else [])
            + (collect_product_hunt() if config.TRENDS_PRODUCT_HUNT else []) + collect_google_news()
            + collect_google_trends() + (collect_x_apify() if config.TRENDS_X_VIA_APIFY else []))


# --- Pré-filtre --------------------------------------------------------------------

def engaging(post: Dict[str, Any]) -> bool:
    if post["source"] == X_SOURCE:
        return post["points"] >= x_min_likes(post["kind"]) or post["comments"] >= config.TRENDS_X_MIN_REPLIES
    if post["source"] == "Reddit":
        return post["points"] >= config.TRENDS_REDDIT_MIN_SCORE or post["comments"] >= config.TRENDS_REDDIT_MIN_COMMENTS
    return post["points"] >= config.TRENDS_HN_MIN_SCORE


# Sujets Google Trends sans produit physique, écartés AVANT le LLM (gratuit). Constaté le
# 2026-11-30: 20 sujets CH/US sur 20 = météo, décès, politique, finance, sport, personnes.
# Mots entiers (FR, DE, EN, ES, IT), comparés sans accents ni casse.
GTRENDS_NOISE = {
    "météo": r"weather|wetter|meteo|clima|forecast|pronostico|temperature|unwetter|tempete|storm|sturm|neige|snow"
             r"|regen|rain|hurricane|ouragan|tornado|earthquake|erdbeben|seisme",
    "décès ou accident": r"deces|mort|morte|stirbt|gestorben|tot|tod|died|dies|death|dead|killed|obituary|avis de deces"
                         r"|unfall|accident|crash|incendie|brand|fire|shooting|fusillade|vermisst|disparu|missing",
    "politique ou justice": r"trump|biden|election|elections|wahl|wahlen|vote|abstimmung|votation|parlement|parlament"
                            r"|senat|senate|congress|conseiller national|nationalrat|bundesrat|minister|ministre"
                            r"|krieg|war|guerre|ukraine|gaza|israel|russia|russie|russland|impeach\w*|summit|sommet"
                            r"|irs|tax|impots|steuer|pension\w*|retraite|rente|pensione|pensionamento|court|tribunal"
                            r"|gericht|judge|juge|coupable|schuldig|verurteilt|police|polizei|prince|prinz|king|roi|konig",
    "finance": r"crypto|bitcoin|ethereum|stock|stocks|shares|aktie|aktien|bourse|borse|nifty|nasdaq|dow jones|s p 500"
               r"|smi|dax|cac 40|inflation|zins|zinsen|taux|fed|bce|snb|markets|marches",
    "sport": r"football|fussball|soccer|nfl|nba|nhl|mlb|playoff\w*|bowl|match|spiel|game day|vs|contre|gegen|league"
             r"|liga|ligue|champions|cup|coupe|grand prix|ski weltcup|super g|abfahrt|slalom|tennis|atp|wta|ufc",
}
_GTRENDS_NOISE_RE = {label: re.compile(rf"\b(?:{pattern})\b") for label, pattern in GTRENDS_NOISE.items()}
# Signal commercial (titre ou titres d'actualité): le sujet passe malgré un mot de bruit
# (« stanley cup tumbler deal », « fire tv stick price »). Pas de « free », « gratis » ni
# « test »: trop fréquents hors commerce (« free agent », « drug test »).
_COMMERCE_RE = re.compile(r"\b(?:deal|deals|sale|sales|soldes|promo\w*|rabatt|aktion|prix|preis|price|prices|kaufen"
                          r"|acheter|buy|achat|discount|black friday|cyber monday|offre|angebot|review|reviews"
                          r"|unboxing|bestseller|sold out|rupture|ausverkauft)\b")


def gtrends_noise(post: Dict[str, Any]) -> Optional[str]:
    """Raison d'écarter un sujet Google Trends avant le LLM, ou None (sujet gardé).
    Signal commercial (titre ou actualités) ou sortie produit (titre seulement: « press
    release » ou « prisoner release » dans l'actualité ne disent rien): toujours gardé.
    Sinon écarté si le titre, puis les titres d'actualité, tombent dans une catégorie de
    bruit. Dans le doute (aucun mot connu): gardé, le LLM tranche. Les noms de personnes ne
    sont pas écartés ici (« air fryer » en a la forme): guardrails.check_person_topic après."""
    title = guardrails._normalize(post["title"])
    news = guardrails._normalize(post.get("text") or "")
    if _COMMERCE_RE.search(title + news) or guardrails.release_signal(post["title"]):
        return None
    for text in (title, news):
        for label, pattern in _GTRENDS_NOISE_RE.items():
            if pattern.search(text):
                return label
    return None


def prefilter(posts: List[Dict[str, Any]], now: Optional[datetime] = None,
              info: Optional[Dict[str, int]] = None) -> List[Dict[str, Any]]:
    """Récents (< TRENDS_MAX_AGE_HOURS), jamais vus, assez engageants; les plus
    engageants d'abord, au plus TRENDS_MAX_ANALYSES. Aucun appel IA. info, si fourni,
    reçoit kept: le nombre de posts retenus avant les plafonds d'analyse."""
    now = now or datetime.now(timezone.utc)
    oldest = now - timedelta(hours=config.TRENDS_MAX_AGE_HOURS)
    kept, counts, ids = [], {"vu": 0, "ancien": 0, "faible": 0}, set()
    noise: Dict[str, int] = {}                  # sujets Google Trends sans produit, par raison
    rss: Dict[Any, List[Dict[str, Any]]] = {}  # un seau par flux: (source, pays ou rubrique)
    for post in posts:
        if post["id"] in ids or database.is_seen(SEEN_PREFIX + post["id"]) or database.trend_exists(post["id"]):
            counts["vu"] += 1
            continue
        ids.add(post["id"])
        if post["created"] < oldest:
            counts["ancien"] += 1
            continue
        if post["source"] == GOOGLE_TRENDS:
            reason = gtrends_noise(post)
            if reason:
                noise[reason] = noise.get(reason, 0) + 1
                continue
        if post["source"] in RSS_SOURCES:
            rss.setdefault((post["source"], post["community"]), []).append(post)  # sans votes: pas de seuil
            continue
        if not engaging(post):
            counts["faible"] += 1
            continue
        kept.append(post)
    kept.sort(key=lambda p: (p["points"] + 3 * p["comments"]), reverse=True)
    selected = kept[:config.TRENDS_MAX_ANALYSES]
    for items in rss.values():
        # Google Trends: les plus recherchés d'abord; sinon (points à 0) les plus récents
        items.sort(key=lambda p: (p["points"], p["created"]), reverse=True)
        selected += items[:config.TRENDS_RSS_MAX_PER_SOURCE]
    rss_kept = sum(len(items) for items in rss.values())
    kept_total = len(kept) + rss_kept
    if info is not None:
        info["kept"] = kept_total
    print(f"  🧹 Pré-filtre: {kept_total} retenu(s) sur {len(posts)} — déjà vus: {counts['vu']}, "
          f"plus de {config.TRENDS_MAX_AGE_HOURS} h: {counts['ancien']}, "
          f"engagement faible: {counts['faible']} (Reddit: score < {config.TRENDS_REDDIT_MIN_SCORE} et "
          f"< {config.TRENDS_REDDIT_MIN_COMMENTS} commentaires; HN: score < {config.TRENDS_HN_MIN_SCORE}); "
          f"{len(selected)} analysé(s) au plus (TRENDS_MAX_ANALYSES, plus "
          f"{config.TRENDS_RSS_MAX_PER_SOURCE} par flux RSS sur {rss_kept} article(s) RSS récent(s))")
    if noise:
        detail = ", ".join(f"{label}: {count}" for label, count in sorted(noise.items(), key=lambda x: -x[1]))
        print(f"  🚫 Google Trends sans produit, écartés avant le LLM: {sum(noise.values())} ({detail})")
    return selected


def engagement_text(post: Dict[str, Any]) -> str:
    if post["source"] == GOOGLE_TRENDS:
        return f"environ {post['points']}+ recherches"
    if post["source"] in RSS_SOURCES:
        return "flux RSS, sans votes"
    if post["source"] == X_SOURCE:
        return f"{post['points']} likes, {post['comments']} réponses"
    return f"{post['points']} points, {post['comments']} commentaires"


def llm_text(post: Dict[str, Any]) -> str:
    body = post["text"] or "(pas de texte)"
    return scrapers.truncate_text(
        f"SOURCE: {post['source']} {post['community']} ({engagement_text(post)})\n"
        f"TITRE: {post['title'] or '(sans titre)'}\n\nTEXTE:\n{body}", MAX_LLM_CHARS)


# --- Indice d'arbitrage géographique (Google Suggest) ------------------------------

class SuggestUnavailable(Exception):
    pass


def suggestions(keyword: str, gl: str, hl: str) -> List[str]:
    """Suggestions Google pour un marché. SuggestUnavailable si refus ou réponse illisible."""
    try:
        response = _get(SUGGEST_URL, {"client": "firefox", "q": keyword, "gl": gl, "hl": hl,
                                      "ie": "utf-8", "oe": "utf-8"})
    except Exception as e:
        raise SuggestUnavailable(scrapers._error_text(e))
    if response.status_code != 200:
        raise SuggestUnavailable(f"HTTP {response.status_code}")
    try:
        data = json.loads(response.content.decode("utf-8", errors="replace"))
        values = data[1]
    except (ValueError, IndexError, KeyError, TypeError):
        raise SuggestUnavailable("réponse illisible")
    if not isinstance(values, list):
        raise SuggestUnavailable("réponse illisible")
    return [str(v) for v in values if isinstance(v, str)]


def classify_arbitrage(counts: Dict[str, int]) -> str:
    """Nombre de suggestions par marché -> indice. US = référence, CH/FR = le meilleur des deux."""
    us = counts.get("us", 0)
    local = max(counts.get("ch", 0), counts.get("fr", 0))
    if us == 0:
        return ARBITRAGE_NO_US
    if local == 0:
        return ARBITRAGE_VIRGIN
    if local * 2 < us:
        return ARBITRAGE_EMERGING
    return ARBITRAGE_PRESENT


class ArbitrageProbe:
    """Indice US vs CH/FR pour un passage; désactivé au premier refus (pas d'insistance)."""

    def __init__(self, dry_run: bool = False):
        self.dry_run, self.available = dry_run, not dry_run

    def check(self, keyword: str, keyword_fr: str) -> Dict[str, Any]:
        """keyword (anglais) pour hl=en, keyword_fr pour les autres langues."""
        keywords = {"en": " ".join(str(keyword or "").split()).lower(),
                    "fr": " ".join(str(keyword_fr or "").split()).lower()}
        if not all(keywords.values()) or not self.available:
            return {"label": ARBITRAGE_UNKNOWN, "counts": {}}
        counts = {}
        for gl, hl in config.TRENDS_SUGGEST_MARKETS:
            try:
                counts[gl] = len(suggestions(keywords["en" if hl == "en" else "fr"], gl, hl))
            except SuggestUnavailable as e:
                print(f"  ⚠️ Google Suggest: {e}, indice d'arbitrage indisponible pour le reste du passage")
                self.available = False
                return {"label": ARBITRAGE_UNKNOWN, "counts": {}}
            _pause()
        return {"label": classify_arbitrage(counts), "counts": counts}


# --- Fiche Telegram ------------------------------------------------------------------

def trend_affiliate(trend: Dict[str, Any], affiliates: Optional[Dict[str, Any]] = None):
    """Lien affilié (affiliate_matcher) d'après le nom et les mots-clés de la tendance."""
    return affiliate_matcher.match_affiliate(
        {"product_name": trend.get("name"), "category": trend.get("opportunity_type"),
         "search_keywords": [trend.get("keyword") or "", trend.get("keyword_fr") or ""]}, affiliates)


def format_trend_message(trend: Dict[str, Any], affiliate: Optional[Dict[str, Any]] = None) -> str:
    """Fiche tendance courte (mobile): une ligne Risques, pack vidéo prêt à copier,
    liens de vérification, de publication et du kit. Textes échappés."""
    e = lambda key: html.escape(" ".join(str(trend.get(key) or "").split()))
    counts = trend.get("suggest_counts") or {}
    detail = (" (suggestions Google " + " · ".join(f"{k.upper()} {v}" for k, v in counts.items())
              + ", pas un volume de recherche)") if counts else ""
    lines = [
        f"📈 <b>{html.escape(ecommerce_telegram.display_name(trend))}</b> — {trend['score']}/10",
        f"🏷️ {e('opportunity_type')} · {e('source')} {e('community')} ({html.escape(engagement_text(trend))})"
        f" · 🗺️ {e('arbitrage')}{html.escape(detail)}",
    ]
    if e("availability_detail"):
        lines.append(f"🛒 <b>Disponibilité EU/CH :</b> {e('availability_detail')}")
    if e("unit_economics"):
        lines.append(f"💰 <b>Gain estimé :</b> {e('unit_economics')}")
    lines.append(html.escape(guardrails.risk_line(trend, TREND_BRAND_FIELDS)))
    lines.append(f"🔥 <b>Pourquoi maintenant :</b> {e('demand_signal')}")
    lines += ["", ecommerce_telegram.pack_section(trend, affiliate), ""]
    if str(trend.get("url") or "").startswith("http"):
        lines.append(f"📰 <b>Source :</b> {ecommerce_telegram._link(trend['url'], 'Voir la discussion')}")
    check = ecommerce_telegram.verification_section(trend.get("score"), trend.get("keyword_fr") or trend.get("keyword"),
                                                    trend.get("keyword"))
    lines += [line for line in (check, ecommerce_telegram.publish_line()) if line]
    files = launchpad.kit_section(launchpad.decode_paths(trend.get("launch_kit")))
    if files:
        lines.append(files)
    return "\n".join(lines)


def notify_trends(dry_run: bool = False) -> int:
    trends = database.trends_to_notify(config.TRENDS_ALERT_SCORE)
    if not trends:
        print(f"  ℹ️ Aucune tendance à envoyer (score < {config.TRENDS_ALERT_SCORE}/10 ou déjà notifiée)")
        return 0
    if dry_run:
        print(f"  🧪 Dry-run: {len(trends)} fiche(s) tendance simulée(s), rien envoyé")
        return 0
    sent = 0
    affiliates = affiliate_matcher.load_affiliates()
    for trend in trends:
        if ecommerce_telegram.send_message(format_trend_message(trend, trend_affiliate(trend, affiliates))):
            database.mark_trend_notified(trend["id"])
            sent += 1
            ecommerce_telegram.send_voice_over(trend, ecommerce_telegram.display_name(trend))
    print(f"  📨 {sent}/{len(trends)} fiche(s) tendance envoyée(s) sur Telegram")
    return sent


# --- Passage --------------------------------------------------------------------------

def demo_posts(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Posts de démonstration pour --trends --dry-run (aucun appel réseau)."""
    now = now or datetime.now(timezone.utc)
    return [
        {"id": "reddit:demo001", "source": "Reddit", "community": "r/BuyItForLife", "kind": "produit",
         "url": "https://www.reddit.com/r/BuyItForLife/comments/demo001/", "title": "This cast iron pan outlived me",
         "text": "Bought it 20 years ago, still perfect. Where can I find another one?", "points": 820,
         "comments": 140, "created": now - timedelta(hours=10)},
        {"id": "hn:1", "source": "Hacker News", "community": "Ask HN", "kind": "saas",
         "url": "https://news.ycombinator.com/item?id=1", "title": "Ask HN: tool to chase unpaid invoices?",
         "text": "", "points": 12, "comments": 3, "created": now - timedelta(hours=5)},
    ]


def demo_analysis(post: Dict[str, Any]) -> Dict[str, Any]:
    return {"score": 8, "opportunity_type": "Affiliation Rapide", "name": "Poêle en fonte durable",
            "keyword": "cast iron skillet", "keyword_fr": "poêle en fonte", "demand_signal": "Beaucoup demandent où en acheter une.",
            "risks": "aucun", "unit_economics": "Commission 8-10 % sur 120 $, soit 10-12 $ par vente (démo)",
            "availability_eu": "Achetable EU/CH", "availability_detail": "Amazon FR/DE, environ 110 CHF (démo)",
            "competition_fr_ch_be": "Faible", "lifespan": "Evergreen",
            "arbitrage_ch_fr": "Produit connu en Suisse, peu de contenu francophone (hypothèse)",
            "monetization_action_plan": "Ajouter la poêle à la vitrine Beacons et publier la vidéo du script",
            "script_hook": "Cette poêle a 20 ans et elle est comme neuve",
            "script_demo": "Œuf qui glisse sans huile, puis la poêle passe au four",
            "script_cta": "Le lien affilié est dans ma bio #pub"}


def run_trends(dry_run: bool = False) -> Dict[str, int]:
    """Un passage --trends. Dry-run: posts de démo, aucun appel (ni Reddit, ni HN, ni
    Google, ni LLM, ni Telegram) et base temporaire: leads.db n'est pas touché."""
    if not dry_run:
        return _run_trends(dry_run=False)
    real_db_path, real_launches = config.DB_PATH, config.LAUNCHES_DIR
    with tempfile.TemporaryDirectory(prefix="trends-dry-run-") as tmpdir:
        config.DB_PATH = os.path.join(tmpdir, "dry_run_leads.db")
        config.LAUNCHES_DIR = os.path.join(tmpdir, "launches")  # kits de démo jetés à la fin
        try:
            return _run_trends(dry_run=True)
        finally:
            database.close_connection()
            config.DB_PATH, config.LAUNCHES_DIR = real_db_path, real_launches


def _run_trends(dry_run: bool) -> Dict[str, int]:
    print("📈 PIPELINE TENDANCES (Reddit OAuth, Hacker News, Product Hunt, Google News US, Google Trends, "
          "indice Google Suggest — gratuit)"
          + (" — DRY-RUN: démo, aucun appel, base temporaire" if dry_run else ""))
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
        return _trends_pass(client, stats, dry_run)
    finally:
        if not dry_run:
            budget.record_run("trends", client.total_cost, stats["analysed"], stats["notified"])


def _trends_pass(client, stats: Dict[str, int], dry_run: bool) -> Dict[str, int]:
    posts = demo_posts() if dry_run else collect_all()
    info: Dict[str, int] = {}
    candidates = prefilter(posts, info=info)
    stats.update(collected=len(posts), candidates=len(candidates))
    probe = ArbitrageProbe(dry_run)
    affiliates = affiliate_matcher.load_affiliates()
    last_call = None
    llm_spent = (lambda: 0.0) if dry_run else (lambda: client.total_cost)
    current, mark = None, llm_spent()
    for post in candidates:
        if current:  # coût LLM (analyse et kit) du post précédent, attribué à sa source
            budget.add_source_llm(current, llm_spent() - mark)
        current, mark = post["source"], llm_spent()
        if not dry_run and last_call is not None:
            pause = config.ECOMMERCE_LLM_MIN_INTERVAL_SECS - (time.monotonic() - last_call)
            if pause > 0:
                time.sleep(pause)
        if not dry_run:
            last_call = time.monotonic()
        if dry_run:
            analysis = demo_analysis(post)
        else:
            # Prix réels constatés: seulement pour un produit physique (pas un outil logiciel),
            # jamais pour Google News (un titre d'article ne nomme pas un produit précis)
            context = (price_probe.prices_context(price_probe.lookup(post["title"]))
                       if post["kind"] == "produit" and post["source"] != GOOGLE_NEWS else "")
            analysis = client.qualify_trend(llm_text(post) + (f"\n\n{context}" if context else ""), post["kind"])
        if analysis is None:
            continue  # échec (fail closed): pas marqué vu, réessayé au prochain passage
        stats["analysed"] += 1
        arbitrage = probe.check(analysis["keyword"], analysis["keyword_fr"])
        # Note publiée calculée en code pour une fiche produit (scoring.py), puis garde-fous
        scoring.apply(analysis, {**post, "arbitrage": arbitrage["label"]}, post["id"])
        guardrails.check_brand(analysis, TREND_BRAND_FIELDS)
        guardrails.check_low_gain(analysis)
        guardrails.check_availability(analysis)
        if post["source"] == GOOGLE_TRENDS:
            guardrails.check_person_topic(analysis, post["title"], post["text"])
        trend = {**analysis, "external_id": post["id"], "source": post["source"], "community": post["community"],
                 "kind": post["kind"], "url": post["url"], "title": post["title"][:300], "points": post["points"],
                 "comments": post["comments"], "arbitrage": arbitrage["label"],
                 "suggest_counts": arbitrage["counts"]}
        if database.insert_trend(trend):
            stats["stored"] += 1
            paths = launchpad.create_kit(trend, client, trend_affiliate(trend, affiliates), dry_run)
            if paths:
                database.set_launch_kit("trends", post["id"], paths)
        database.mark_seen(SEEN_PREFIX + post["id"], "trends_analysed", f"score {analysis['score']}/10")
    if current:
        budget.add_source_llm(current, llm_spent() - mark)
    stats["notified"] = notify_trends(dry_run=dry_run)
    cost = 0.0 if dry_run else client.total_cost
    print(f"📊 Tendances: {stats['collected']} post(s) collecté(s), {info['kept']} retenu(s) par le pré-filtre, "
          f"{stats['candidates']} sélectionné(s) pour analyse (plafonds), "
          f"{stats['analysed']} analysé(s), {stats['stored']} stocké(s), {stats['notified']} fiche(s) "
          f"Telegram envoyée(s), coût LLM ${cost:.6f}")
    return stats
