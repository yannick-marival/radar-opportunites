"""
Pipeline gratuit --trends (radar.py --trends): tendances produits et idées de Micro-SaaS.

1. Collecte gratuite, sans clé ni Apify:
   - Reddit, API officielle OAuth (jeton « application only », REDDIT_CLIENT_ID et
     REDDIT_CLIENT_SECRET, User-Agent dédié): listes /hot et /new de deux familles de
     subreddits, produits physiques (config.TRENDS_PRODUCT_SUBS) et frustrations / idées
     d'outils (config.TRENDS_SAAS_SUBS). Le JSON public sans compte est refusé (HTTP 403,
     constaté le 2026-11-25). Identifiants absents, jeton refusé ou première erreur sur une
     liste: avertissement, Reddit ignoré pour ce passage, Hacker News et l'indice Google
     Suggest continuent.
   - Hacker News, API officielle Firebase (hacker-news.firebaseio.com/v0): listes
     showstories (nouveaux outils) et askstories (demandes), puis un appel par item.
2. Pré-filtre Python, AVANT tout appel IA: moins de 72 h, jamais vu par --trends,
   Reddit: score >= 40 ou >= 12 commentaires; Hacker News: score >= 30. Les plus
   engageants d'abord, au plus config.TRENDS_MAX_ANALYSES analyses par passage.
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
import html
import json
import os
import tempfile
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests

import budget
import affiliate_matcher
import config
import database
import ecommerce_telegram
import launchpad
import scrapers
from llm_client import LLMClient, UnpricedModelError

REDDIT_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_LISTING_URL = "https://oauth.reddit.com/r/{sub}/{listing}"
HN_API = "https://hacker-news.firebaseio.com/v0"
SUGGEST_URL = "https://suggestqueries.google.com/complete/search"
MAX_LLM_CHARS = 2500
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
    déjà lus sont gardés), sans plantage."""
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


# --- Pré-filtre --------------------------------------------------------------------

def engaging(post: Dict[str, Any]) -> bool:
    if post["source"] == "Reddit":
        return post["points"] >= config.TRENDS_REDDIT_MIN_SCORE or post["comments"] >= config.TRENDS_REDDIT_MIN_COMMENTS
    return post["points"] >= config.TRENDS_HN_MIN_SCORE


def prefilter(posts: List[Dict[str, Any]], now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Récents (< TRENDS_MAX_AGE_HOURS), jamais vus, assez engageants; les plus
    engageants d'abord, au plus TRENDS_MAX_ANALYSES. Aucun appel IA."""
    now = now or datetime.now(timezone.utc)
    oldest = now - timedelta(hours=config.TRENDS_MAX_AGE_HOURS)
    kept, counts, ids = [], {"vu": 0, "ancien": 0, "faible": 0}, set()
    for post in posts:
        if post["id"] in ids or database.is_seen(SEEN_PREFIX + post["id"]) or database.trend_exists(post["id"]):
            counts["vu"] += 1
            continue
        ids.add(post["id"])
        if post["created"] < oldest:
            counts["ancien"] += 1
            continue
        if not engaging(post):
            counts["faible"] += 1
            continue
        kept.append(post)
    kept.sort(key=lambda p: (p["points"] + 3 * p["comments"]), reverse=True)
    selected = kept[:config.TRENDS_MAX_ANALYSES]
    print(f"  🧹 Pré-filtre: {len(kept)} retenu(s) sur {len(posts)} — déjà vus: {counts['vu']}, "
          f"plus de {config.TRENDS_MAX_AGE_HOURS} h: {counts['ancien']}, "
          f"engagement faible: {counts['faible']} (Reddit: score < {config.TRENDS_REDDIT_MIN_SCORE} et "
          f"< {config.TRENDS_REDDIT_MIN_COMMENTS} commentaires; HN: score < {config.TRENDS_HN_MIN_SCORE}); "
          f"{len(selected)} analysé(s) au plus (TRENDS_MAX_ANALYSES)")
    return selected


def llm_text(post: Dict[str, Any]) -> str:
    body = post["text"] or "(pas de texte)"
    return scrapers.truncate_text(
        f"SOURCE: {post['source']} {post['community']} ({post['points']} points, {post['comments']} commentaires)\n"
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
    e = html.escape
    counts = trend.get("suggest_counts") or {}
    detail = (" (suggestions " + ", ".join(f"{k.upper()} {v}" for k, v in counts.items()) + ")") if counts else ""
    lines = [
        f"📈 <b>{e(trend['name'])}</b> — {trend['score']}/10",
        f"🏷️ {e(trend['opportunity_type'])} · {e(trend['source'])} {e(trend['community'])} "
        f"({trend['points']} points, {trend['comments']} commentaires)",
        f"🗺️ {e(trend['arbitrage'])}{e(detail)}",
        f"🔥 {e(trend['demand_signal'])}",
        f"🔑 <code>{e(trend['keyword'])}</code> · <code>{e(trend['keyword_fr'])}</code>",
        f"⚠️ {e(trend['risks'])}",
    ]
    kit = ecommerce_telegram.monetization_section(trend, with_type=False)
    if kit:
        lines += ["", kit]
    files = launchpad.kit_section(launchpad.decode_paths(trend.get("launch_kit")))
    if files:
        lines += ["", files]
    if affiliate:
        lines += ["", ecommerce_telegram.affiliate_section(affiliate)]
    if str(trend.get("url") or "").startswith("http"):
        lines += ["", ecommerce_telegram._link(trend["url"], "Voir la discussion")]
    lines.append("<i>Indice Google Suggest: présence de suggestions, pas un volume de recherche.</i>")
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
            "risks": "aucun", "unit_economics": "Commission 3-5 % sur 40 $, soit 1,2-2 $ par vente (démo)",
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
    print("📈 PIPELINE TENDANCES (Reddit OAuth, Hacker News, indice Google Suggest — gratuit)"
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
    posts = demo_posts() if dry_run else collect_reddit() + collect_hn()
    candidates = prefilter(posts)
    stats.update(collected=len(posts), candidates=len(candidates))
    probe = ArbitrageProbe(dry_run)
    affiliates = affiliate_matcher.load_affiliates()
    last_call = None
    for post in candidates:
        if not dry_run and last_call is not None:
            pause = config.ECOMMERCE_LLM_MIN_INTERVAL_SECS - (time.monotonic() - last_call)
            if pause > 0:
                time.sleep(pause)
        if not dry_run:
            last_call = time.monotonic()
        analysis = demo_analysis(post) if dry_run else client.qualify_trend(llm_text(post), post["kind"])
        if analysis is None:
            continue  # échec (fail closed): pas marqué vu, réessayé au prochain passage
        stats["analysed"] += 1
        arbitrage = probe.check(analysis["keyword"], analysis["keyword_fr"])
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
    stats["notified"] = notify_trends(dry_run=dry_run)
    cost = 0.0 if dry_run else client.total_cost
    print(f"📊 Tendances: {stats['collected']} post(s) collecté(s), {stats['candidates']} après pré-filtre, "
          f"{stats['analysed']} analysé(s), {stats['stored']} stocké(s), {stats['notified']} fiche(s) "
          f"Telegram envoyée(s), coût LLM ${cost:.6f}")
    return stats
