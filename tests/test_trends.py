"""Pipeline gratuit --trends (lot 2): Reddit JSON public, API officielle Hacker News,
indice Google Suggest, qualification courte, stockage, fiche Telegram.
Base temporaire (conftest), réseau simulé: aucun appel réel."""
import io
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from html import escape as html_escape
from types import SimpleNamespace

import pytest

import config
import database
import llm_client
import radar
import trends
import weekly_report
from llm_client import LLMClient, parse_trend

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)
ANALYSIS = {"score": 8, "opportunity_type": "Affiliation Rapide", "name": "Poêle en fonte",
            "keyword": "cast iron skillet", "keyword_fr": "poêle en fonte", "demand_signal": "Beaucoup demandent où l'acheter.", "risks": "aucun",
            # Gain >= 4 CHF et panier >= 100: la note calculée (scoring.py) dépasse le seuil d'envoi de 7
            "unit_economics": "Commission 8-10 % sur 120 $, soit 10-12 $ par vente",
            "arbitrage_ch_fr": "Produit connu en Suisse, peu de contenu francophone (hypothèse)",
            "monetization_action_plan": "Ajouter la poêle à la vitrine Beacons et publier la vidéo du script",
            "competition_fr_ch_be": "Faible", "lifespan": "Evergreen"}  # avis LLM pour la note calculée
SCRIPT = {"hook": "Cette poêle a 20 ans et elle est comme neuve", "demonstration": "Un œuf glisse sans huile",
          "cta": "Le lien affilié est dans ma bio #pub"}
PACK = {"exact_name": "Lodge cast iron skillet 26 cm", "availability_eu": "Achetable EU/CH",
        "availability_detail": "Amazon FR/DE, environ 110 CHF (estimation)", "screen_text": "Cette poêle a 20 ans",
        "voice_over": "Cette poêle a vingt ans et elle est comme neuve. L'œuf glisse sans huile, puis elle passe "
                      "au four. Elle durera plus longtemps que toi. Le lien affilié est dans ma bio.",
        "post_caption": "La poêle qui ne meurt jamais #cuisine #astuce #pub"}
ANALYSIS = {**ANALYSIS, **PACK}
ANALYSIS_RAW = {**ANALYSIS, "ready_to_post_script": SCRIPT}
ANALYSIS = {**ANALYSIS, "script_hook": SCRIPT["hook"], "script_demo": SCRIPT["demonstration"],
            "script_cta": SCRIPT["cta"]}


def _reddit(post_id="abc123", sub="BuyItForLife", score=120, comments=30, hours_old=5, **extra):
    return {"kind": "t3", "data": {"name": f"t3_{post_id}", "id": post_id, "subreddit": sub, "title": "Great pan",
                                   "selftext": "Where to buy?", "author": "secret_handle", "score": score,
                                   "num_comments": comments,
                                   "created_utc": (datetime.now(timezone.utc) - timedelta(hours=hours_old)).timestamp(),
                                   "permalink": f"/r/{sub}/comments/{post_id}/great_pan/", **extra}}


def _hn(item_id, score=50, hours_old=5, **extra):
    return {"id": item_id, "type": "story", "by": "secret_handle", "title": f"Show HN: tool {item_id}",
            "text": "<p>Built a <i>thing</i></p>", "score": score, "descendants": 4,
            "time": int((datetime.now(timezone.utc) - timedelta(hours=hours_old)).timestamp()), **extra}


def _ph_entry(post_id=1329988, title="GibHub", tagline="Retrieve and compare Git versions", hours_old=5,
              published=None):
    published = published or (datetime.now(timezone.utc) - timedelta(hours=hours_old)).astimezone(
        timezone(timedelta(hours=-8))).isoformat(timespec="seconds")
    content = html_escape(f"<p>{tagline}</p><p><a href='https://www.producthunt.com/products/x'>Discussion</a>\n|\n"
                          f"<a href='https://www.producthunt.com/r/p/{post_id}'>Link</a></p>")
    return (f"<entry><id>tag:www.producthunt.com,2005:Post/{post_id}</id><published>{published}</published>"
            f"<link rel='alternate' type='text/html' href='https://www.producthunt.com/products/p{post_id}'/>"
            f"<title>{title}</title><content type='html'>{content}</content>"
            f"<author><name>secret_handle</name></author></entry>")


def _ph_feed(*entries):
    return ("<?xml version='1.0' encoding='UTF-8'?><feed xml:lang='en-US' xmlns='http://www.w3.org/2005/Atom'>"
            "<title>Product Hunt</title>" + "".join(entries) + "</feed>")


def _gnews_item(guid="CBMiabc", title="Viral heated lunch box sells out - Good Housekeeping", hours_old=5,
                link="https://news.google.com/rss/articles/CBMiabc?oc=5"):
    pub = format_datetime(datetime.now(timezone.utc) - timedelta(hours=hours_old), usegmt=True)
    return (f"<item><title>{html_escape(title)}</title><link>{link}</link><guid isPermaLink='false'>{guid}</guid>"
            f"<pubDate>{pub}</pubDate><description>&lt;a href=\"{link}\"&gt;x&lt;/a&gt;</description></item>")


def _gnews_feed(*items):
    return ("<?xml version='1.0' encoding='UTF-8' standalone='yes'?><rss version='2.0'><channel>"
            "<title>Google News</title>" + "".join(items) + "</channel></rss>")


class FakeWeb:
    """Faux requests.get: routes par URL, enregistre chaque appel."""

    def __init__(self, reddit=None, hn_lists=None, hn_items=None, suggest=None, status=None, token=None,
                 product_hunt=None, gnews=None, gtrends=None):
        self.product_hunt = product_hunt if product_hunt is not None else _ph_feed()
        self.gtrends = gtrends or {}          # pays (CH, US) -> flux XML, code HTTP ou exception
        self.gnews = gnews or {}              # requête (sans « when: ») -> flux XML
        self.token = token if token is not None else (200, {"access_token": "tok-123", "expires_in": 86400})
        self.token_calls = []
        self.reddit = reddit or {}            # (sub, listing) -> children
        self.hn_lists = hn_lists or {}        # "showstories" -> [ids]
        self.hn_items = hn_items or {}        # id -> item
        self.suggest = suggest or {}          # gl -> [suggestions] ou status int
        self.status = status or {}            # url contenant ... -> code HTTP
        self.calls = []

    def post(self, url, data=None, auth=None, headers=None, timeout=None):
        self.token_calls.append({"url": url, "data": data, "auth": auth, "headers": headers or {}})
        if isinstance(self.token, Exception):
            raise self.token
        status, payload = self.token
        return self._response(payload, status)

    def __call__(self, url, params=None, timeout=None, headers=None):
        self.calls.append({"url": url, "params": params or {}, "headers": headers or {}})
        for fragment, code in self.status.items():
            if fragment in url:
                if isinstance(code, Exception):
                    raise code
                return self._response(None, code)
        if url.startswith("https://oauth.reddit.com/r/"):
            assert (headers or {}).get("Authorization") == "bearer tok-123"
            parts = url.split("/r/")[1].split("/")
            sub, listing = parts[0], parts[1]
            return self._response({"data": {"children": self.reddit.get((sub, listing), [])}})
        if url.endswith("stories.json"):
            return self._response(self.hn_lists.get(url.rsplit("/", 1)[1].removesuffix(".json"), []))
        if "/item/" in url:
            item_id = int(url.rsplit("/", 1)[1].removesuffix(".json"))
            return self._response(self.hn_items.get(item_id))
        if url == "https://www.producthunt.com/feed":
            return self._raw(self.product_hunt)
        if url == "https://trends.google.com/trending/rss":
            feed = self.gtrends.get(params["geo"], _gnews_feed())
            if isinstance(feed, Exception):
                raise feed
            return self._raw("", feed) if isinstance(feed, int) else self._raw(feed)
        if url == "https://news.google.com/rss/search":
            return self._raw(self.gnews.get(params["q"].rsplit(" when:", 1)[0], _gnews_feed()))
        if "suggestqueries" in url:
            value = self.suggest.get(params["gl"], [])
            if isinstance(value, int):
                return self._response(None, value)
            return self._response([params["q"], value])
        raise AssertionError(f"URL inattendue {url}")

    @staticmethod
    def _raw(content, status=200):
        content = content.encode("utf-8") if isinstance(content, str) else content
        return SimpleNamespace(status_code=status, content=content, json=lambda: json.loads(content))

    @staticmethod
    def _response(payload, status=200):
        content = json.dumps(payload).encode("utf-8")
        return SimpleNamespace(status_code=status, content=content, json=lambda: json.loads(content))


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(config, "REDDIT_CLIENT_ID", "test-id")
    monkeypatch.setattr(config, "REDDIT_CLIENT_SECRET", "test-secret-xyz")

    def install(**kwargs):
        fake = FakeWeb(**kwargs)
        monkeypatch.setattr(trends.requests, "get", fake)
        monkeypatch.setattr(trends.requests, "post", fake.post)
        return fake
    return install


def _post(post_id="reddit:a1", source="Reddit", points=100, comments=20, hours_old=5, kind="produit"):
    return {"id": post_id, "source": source, "community": "r/x", "kind": kind, "url": "https://x", "title": "t",
            "text": "", "points": points, "comments": comments, "created": NOW - timedelta(hours=hours_old)}


# --- Réglages -------------------------------------------------------------------------

def test_trends_defaults():
    assert config.TRENDS_PRODUCT_SUBS == ["BuyItForLife", "ShutUpAndTakeMyMoney", "GoodValue", "amazonfinds"]
    assert config.TRENDS_SAAS_SUBS == ["SomebodyMakeThis", "microsaas", "SaaS", "Entrepreneur"]
    assert config.TRENDS_REDDIT_LISTINGS == ["hot", "new"]
    assert (config.TRENDS_MAX_AGE_HOURS, config.TRENDS_REDDIT_MIN_SCORE, config.TRENDS_REDDIT_MIN_COMMENTS,
            config.TRENDS_HN_MIN_SCORE) == (72, 40, 12, 30)
    assert config.TRENDS_ALERT_SCORE == 7 and config.TRENDS_MAX_ANALYSES == 10
    assert config.TRENDS_SUGGEST_MARKETS == [("us", "en"), ("ch", "fr"), ("fr", "fr")]
    assert "radar-opportunites" in config.TRENDS_USER_AGENT


def test_trends_env_overrides():
    import subprocess
    clean = {k: v for k, v in os.environ.items() if not k.startswith("TRENDS_")}
    code = ("import dotenv; dotenv.load_dotenv = lambda *a, **k: False; import config; "
            "print(config.TRENDS_PRODUCT_SUBS, config.TRENDS_SAAS_SUBS, config.TRENDS_ALERT_SCORE, "
            "config.TRENDS_MAX_ANALYSES)")
    out = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.dirname(__file__)),
                         env={**clean, "TRENDS_PRODUCT_SUBS": " gadgets , ,BIFL ", "TRENDS_SAAS_SUBS": "SaaS",
                              "TRENDS_ALERT_SCORE": "8", "TRENDS_MAX_ANALYSES": "3"},
                         capture_output=True, text=True, check=True).stdout.strip()
    assert out == "['gadgets', 'BIFL'] ['SaaS'] 8 3"


# --- Reddit (API officielle OAuth) ---------------------------------------------------------

def test_reddit_post_is_normalized_without_the_author():
    post = trends.normalize_reddit_post(_reddit()["data"], "produit")
    assert post["id"] == "reddit:abc123" and post["source"] == "Reddit" and post["community"] == "r/BuyItForLife"
    assert post["url"] == "https://www.reddit.com/r/BuyItForLife/comments/abc123/great_pan/"
    assert (post["points"], post["comments"], post["kind"]) == (120, 30, "produit")
    assert "secret_handle" not in json.dumps(post, default=str)


@pytest.mark.parametrize("extra", [{"stickied": True}, {"over_18": True}, {"created_utc": None},
                                   {"name": "", "id": ""}])
def test_pinned_nsfw_or_broken_reddit_posts_are_skipped(extra):
    assert trends.normalize_reddit_post(_reddit(**extra)["data"], "produit") is None


def test_reddit_reads_hot_and_new_of_both_families_with_a_dedicated_user_agent(web, monkeypatch):
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["BuyItForLife"])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", ["SaaS"])
    fake = web(reddit={("BuyItForLife", "hot"): [_reddit("1pan01")], ("SaaS", "new"): [_reddit("1saas1", sub="SaaS")]})
    posts = trends.collect_reddit()
    assert fake.token_calls == [{"url": "https://www.reddit.com/api/v1/access_token",
                                 "data": {"grant_type": "client_credentials"}, "auth": ("test-id", "test-secret-xyz"),
                                 "headers": {"User-Agent": config.TRENDS_USER_AGENT}}]
    assert [c["url"] for c in fake.calls] == [
        "https://oauth.reddit.com/r/BuyItForLife/hot", "https://oauth.reddit.com/r/BuyItForLife/new",
        "https://oauth.reddit.com/r/SaaS/hot", "https://oauth.reddit.com/r/SaaS/new"]
    assert all(c["headers"]["Authorization"] == "bearer tok-123" for c in fake.calls)
    assert all(c["params"] == {"limit": 25, "raw_json": 1} for c in fake.calls)
    assert all(c["headers"]["User-Agent"] == config.TRENDS_USER_AGENT for c in fake.calls)
    assert [(p["id"], p["kind"]) for p in posts] == [("reddit:1pan01", "produit"), ("reddit:1saas1", "saas")]


@pytest.mark.parametrize("client_id, secret", [("", "s"), ("id", ""), ("", "")])
def test_missing_reddit_credentials_skip_reddit_without_any_call(web, monkeypatch, capsys, client_id, secret):
    fake = web()
    monkeypatch.setattr(config, "REDDIT_CLIENT_ID", client_id)
    monkeypatch.setattr(config, "REDDIT_CLIENT_SECRET", secret)
    assert trends.collect_reddit() == []
    assert fake.token_calls == [] and fake.calls == []
    assert "REDDIT_CLIENT_ID ou REDDIT_CLIENT_SECRET absent, Reddit ignoré" in capsys.readouterr().out


@pytest.mark.parametrize("token, message", [
    ((401, {"error": "invalid_grant"}), "jeton OAuth refusé (HTTP 401)"),
    ((503, {"message": "max clients have been reached"}), "jeton OAuth refusé (HTTP 503)"),
    ((200, {"error": "unsupported_grant_type"}), "réponse OAuth sans jeton"),
    ((200, None), "réponse OAuth sans jeton"),
    (ConnectionError("https://test-id:test-secret-xyz@www.reddit.com refused"), "à la demande du jeton OAuth"),
    # secret hors d'une URL: seul le masquage de trends._redact le retire
    (ConnectionError("auth test-id / test-secret-xyz refused"), "à la demande du jeton OAuth"),
])
def test_refused_token_skips_reddit_and_never_shows_the_secret(web, capsys, token, message):
    fake = web(token=token)
    assert trends.collect_reddit() == []
    assert fake.calls == []                                    # aucune liste sans jeton
    out = capsys.readouterr().out
    assert message in out and "Reddit ignoré pour ce passage" in out
    assert "test-secret-xyz" not in out and "test-id" not in out


def test_reddit_credentials_are_read_from_env_and_cleaned():
    import subprocess
    clean = {k: v for k, v in os.environ.items() if not k.startswith("REDDIT_")}
    code = ("import dotenv; dotenv.load_dotenv = lambda *a, **k: False; import config; "
            "print(repr(config.REDDIT_CLIENT_ID), repr(config.REDDIT_CLIENT_SECRET))")
    run = lambda env: subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.dirname(__file__)),
                                     env={**clean, **env}, capture_output=True, text=True, check=True).stdout.strip()
    assert run({}) == "'' ''"
    assert run({"REDDIT_CLIENT_ID": ' "abc" ', "REDDIT_CLIENT_SECRET": " 'def' "}) == "'abc' 'def'"


@pytest.mark.parametrize("failure", [429, 403, 503, ConnectionError("down")])
def test_first_reddit_refusal_stops_reddit_for_the_pass(web, monkeypatch, capsys, failure):
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["BuyItForLife", "GoodValue"])
    fake = web(reddit={("BuyItForLife", "hot"): [_reddit("1pan01")]}, status={"/r/BuyItForLife/new": failure})
    posts = trends.collect_reddit()
    assert [p["id"] for p in posts] == ["reddit:1pan01"]          # déjà lus: gardés
    assert len(fake.calls) == 2                                # aucune insistance après le refus
    assert "Reddit abandonné pour ce passage (Hacker News et Google Suggest continuent)" in capsys.readouterr().out


def test_reddit_requests_are_spaced(web, monkeypatch):
    pauses = []
    monkeypatch.setattr(trends.time, "sleep", pauses.append)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["A"])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", [])
    web()
    trends.collect_reddit()
    assert pauses == [config.TRENDS_REQUEST_PAUSE_SECS] and config.TRENDS_REQUEST_PAUSE_SECS == 1


# --- Hacker News (API officielle) -----------------------------------------------------------

def test_hn_item_is_normalized_without_the_author():
    post = trends.normalize_hn_item(_hn(42), "Show HN")
    assert post["id"] == "hn:42" and post["url"] == "https://news.ycombinator.com/item?id=42"
    assert post["text"] == "Built a thing" and post["kind"] == "saas" and post["community"] == "Show HN"
    assert "secret_handle" not in json.dumps(post, default=str)


@pytest.mark.parametrize("extra", [{"dead": True}, {"deleted": True}, {"type": "comment"}, {"time": None},
                                   {"id": "42"}])
def test_dead_deleted_or_non_story_hn_items_are_skipped(extra):
    assert trends.normalize_hn_item(_hn(42, **extra), "Show HN") is None


def test_hn_reads_show_and_ask_lists_from_the_official_api(web, monkeypatch):
    monkeypatch.setattr(config, "TRENDS_HN_MAX_ITEMS", 2)
    fake = web(hn_lists={"showstories": [1, 2, 3], "askstories": [4]},
               hn_items={1: _hn(1), 2: _hn(2), 3: _hn(3), 4: _hn(4)})
    posts = trends.collect_hn()
    assert [p["id"] for p in posts] == ["hn:1", "hn:2", "hn:4"]                  # 2 items max par liste
    assert [p["community"] for p in posts] == ["Show HN", "Show HN", "Ask HN"]
    assert fake.calls[0]["url"] == "https://hacker-news.firebaseio.com/v0/showstories.json"
    assert "https://hacker-news.firebaseio.com/v0/item/1.json" in [c["url"] for c in fake.calls]


def test_hn_list_or_item_errors_are_skipped(web, capsys):
    web(hn_lists={"askstories": [7, 8]}, hn_items={8: _hn(8)}, status={"showstories": 503, "item/7.json": 500})
    assert [p["id"] for p in trends.collect_hn()] == ["hn:8"]
    assert "HTTP 503 sur showstories, liste ignorée" in capsys.readouterr().out


# --- Flux RSS: Product Hunt et Google News US ---------------------------------------------

def test_rss_defaults():
    assert config.TRENDS_PRODUCT_HUNT_FEED == "https://www.producthunt.com/feed"
    assert config.TRENDS_GNEWS_URL == "https://news.google.com/rss/search"
    assert config.TRENDS_GNEWS_QUERIES == ['"sold out" gadget OR "viral on TikTok" product OR "everyone is buying"']
    assert config.TRENDS_RSS_MAX_PER_SOURCE == 5


def test_product_hunt_entry_is_normalized_without_the_author(web):
    web(product_hunt=_ph_feed(_ph_entry(1329988, hours_old=5)))
    [post] = trends.collect_product_hunt()
    assert post["id"] == "ph:1329988" and post["source"] == "Product Hunt" and post["kind"] == "saas"
    assert post["url"] == "https://www.producthunt.com/products/p1329988" and post["title"] == "GibHub"
    assert post["text"] == "Retrieve and compare Git versions"          # liens Discussion | Link retirés
    assert (post["points"], post["comments"]) == (0, 0)
    assert abs(post["created"] - (datetime.now(timezone.utc) - timedelta(hours=5))) < timedelta(minutes=1)
    assert post["created"].tzinfo == timezone.utc
    assert "secret_handle" not in json.dumps(post, default=str)


@pytest.mark.parametrize("entry", [
    _ph_entry(published="pas une date"),
    _ph_entry(published="2026-11-24T20:38:27"),                          # sans fuseau
    _ph_entry(title=""),
    _ph_entry().replace("Post/1329988", "Comment/1"),
])
def test_invalid_product_hunt_entries_are_skipped(web, entry):
    web(product_hunt=_ph_feed(entry, _ph_entry(7)))
    assert [p["id"] for p in trends.collect_product_hunt()] == ["ph:7"]


def test_google_news_item_is_normalized():
    import xml.etree.ElementTree as ET
    item = ET.fromstring(_gnews_item("CBMiabc", "Viral heated lunch box sells out - Good Housekeeping"))
    post = trends.normalize_gnews_item(item, "viral product")
    assert post["id"].startswith("gnews:") and len(post["id"]) == len("gnews:") + 16
    assert post["id"] == trends.normalize_gnews_item(item, "autre requête")["id"]   # id stable
    assert post["title"] == "Viral heated lunch box sells out" and post["kind"] == "produit"
    assert post["text"] == "Média: Good Housekeeping\nRecherche Google News: viral product"
    assert post["source"] == "Google News" and post["community"] == "US"
    assert post["url"] == "https://news.google.com/rss/articles/CBMiabc?oc=5"
    other = trends.normalize_gnews_item(ET.fromstring(_gnews_item(title="No outlet", link="javascript:x")), "q")
    assert other["title"] == "No outlet" and other["url"] == ""


def test_google_news_queries_target_the_us_and_recent_days(web, monkeypatch):
    monkeypatch.setattr(config, "TRENDS_GNEWS_QUERIES", ["viral product", "trending gadget"])
    pauses = []
    monkeypatch.setattr(trends, "_pause", lambda: pauses.append(1))
    fake = web(gnews={"viral product": _gnews_feed(_gnews_item("a")), "trending gadget": _gnews_feed(_gnews_item("b"))})
    assert len(trends.collect_google_news()) == 2
    calls = [c for c in fake.calls if "news.google.com" in c["url"]]
    assert [c["params"] for c in calls] == [
        {"q": "viral product when:3d", "hl": "en-US", "gl": "US", "ceid": "US:en"},
        {"q": "trending gadget when:3d", "hl": "en-US", "gl": "US", "ceid": "US:en"}]
    assert "radar-opportunites" in calls[0]["headers"]["User-Agent"]
    assert pauses == [1]


def test_google_news_error_abandons_the_next_queries(web, monkeypatch, capsys):
    monkeypatch.setattr(config, "TRENDS_GNEWS_QUERIES", ["q1", "q2", "q3"])
    monkeypatch.setattr(trends, "_pause", lambda: None)
    fake = web(gnews={"q1": _gnews_feed(_gnews_item("a")), "q2": "<rss><channel><item>"})  # XML coupé
    assert [p["text"].rsplit(": ", 1)[1] for p in trends.collect_google_news()] == ["q1"]
    assert len([c for c in fake.calls if "news.google.com" in c["url"]]) == 2           # q3 jamais demandée
    out = capsys.readouterr().out
    assert "flux ignoré pour ce passage" in out and "requêtes suivantes abandonnées" in out


@pytest.mark.parametrize("status, label", [({"producthunt.com/feed": 503}, "HTTP 503"),
                                           ({"producthunt.com/feed": OSError("réseau coupé")}, "erreur")])
def test_product_hunt_outage_is_a_warning(web, capsys, status, label):
    web(status=status)
    assert trends.collect_product_hunt() == []
    out = capsys.readouterr().out
    assert "Product Hunt (RSS)" in out and label in out and "flux ignoré pour ce passage" in out


def test_feed_with_dtd_or_too_big_is_refused(monkeypatch):
    with pytest.raises(ValueError, match="DTD"):
        trends.parse_feed(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>')
    monkeypatch.setattr(config, "TRENDS_RSS_MAX_BYTES", 100)
    with pytest.raises(ValueError, match="octets"):
        trends.parse_feed(_gnews_feed(_gnews_item()).encode("utf-8"))


def test_collect_all_survives_every_rss_failure(web, monkeypatch):
    monkeypatch.setattr(config, "TRENDS_HACKER_NEWS", True)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_HUNT", True)
    monkeypatch.setattr(config, "TRENDS_HN_LISTS", [("showstories", "Show HN")])
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", [])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", [])
    web(hn_lists={"showstories": [5]}, hn_items={5: _hn(5)},
        status={"producthunt.com/feed": 500, "news.google.com": OSError("coupé")})
    assert [p["id"] for p in trends.collect_all()] == ["hn:5"]


def test_hacker_news_and_product_hunt_are_paused_by_default(monkeypatch):
    for value, on in ((None, False), ("", False), ("false", False), ("0", False),
                      ("true", True), (" TRUE ", True), ("1", True), ("oui", True)):
        if value is None:
            monkeypatch.delenv("TRENDS_X_TEST_SWITCH", raising=False)
        else:
            monkeypatch.setenv("TRENDS_X_TEST_SWITCH", value)
        assert config._switch("TRENDS_X_TEST_SWITCH") is on, value
    if "TRENDS_HACKER_NEWS" not in os.environ and "TRENDS_PRODUCT_HUNT" not in os.environ:
        assert config.TRENDS_HACKER_NEWS is False and config.TRENDS_PRODUCT_HUNT is False


@pytest.mark.parametrize("hn, ph", [(False, False), (True, False), (False, True)])
def test_paused_sources_are_never_called(web, monkeypatch, capsys, hn, ph):
    monkeypatch.setattr(config, "TRENDS_HACKER_NEWS", hn)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_HUNT", ph)
    monkeypatch.setattr(config, "TRENDS_HN_LISTS", [("showstories", "Show HN")])
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", [])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", [])
    fake = web(hn_lists={"showstories": [5]}, hn_items={5: _hn(5)}, product_hunt=_ph_feed(_ph_entry(11)))
    ids = [p["id"] for p in trends.collect_all()]
    urls = " ".join(c["url"] for c in fake.calls)
    assert ("hn:5" in ids) is hn and ("hacker-news.firebaseio.com" in urls) is hn
    assert any(i.startswith("ph:") for i in ids) is ph and ("producthunt.com" in urls) is ph
    paused = ", ".join(name for name, on in (("Hacker News", hn), ("Product Hunt", ph)) if not on)
    assert f"⏸️ Sources en pause: {paused} (TRENDS_HACKER_NEWS" in capsys.readouterr().out


def test_no_pause_line_when_both_sources_are_on(web, monkeypatch, capsys):
    monkeypatch.setattr(config, "TRENDS_HACKER_NEWS", True)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_HUNT", True)
    web()
    trends.collect_all()
    assert "Sources en pause" not in capsys.readouterr().out


# --- Pré-filtre -----------------------------------------------------------------------------

@pytest.mark.parametrize("post, kept", [
    (_post(points=40, comments=0), True),
    (_post(points=39, comments=11), False),
    (_post(points=0, comments=12), True),
    (_post("hn:1", "Hacker News", points=30, comments=0), True),
    (_post("hn:1", "Hacker News", points=29, comments=99), False),     # HN: seul le score compte
    (_post(hours_old=71), True),
    (_post(hours_old=73), False),
])
def test_prefilter_thresholds(post, kept):
    database.init_database()
    assert (trends.prefilter([post], now=NOW) != []) is kept


def test_prefilter_drops_seen_stored_and_duplicates_then_ranks_and_caps(monkeypatch, capsys):
    database.init_database()
    monkeypatch.setattr(config, "TRENDS_MAX_ANALYSES", 2)
    database.mark_seen("trends:reddit:seen", "trends_analysed")
    database.insert_trend({**ANALYSIS, "external_id": "reddit:stored", "source": "Reddit", "community": "r/x",
                           "kind": "produit", "url": "https://x", "title": "t", "points": 1, "comments": 1,
                           "arbitrage": trends.ARBITRAGE_UNKNOWN, "suggest_counts": {}})
    posts = [_post("reddit:low", points=50, comments=0), _post("reddit:top", points=500, comments=50),
             _post("reddit:mid", points=100, comments=20), _post("reddit:mid", points=100, comments=20),
             _post("reddit:seen"), _post("reddit:stored")]
    kept = trends.prefilter(posts, now=NOW)
    assert [p["id"] for p in kept] == ["reddit:top", "reddit:mid"]
    out = capsys.readouterr().out
    assert "3 retenu(s) sur 6 — déjà vus: 3" in out and "2 analysé(s) au plus" in out


def test_prefilter_keeps_recent_rss_items_without_votes_capped_per_feed(monkeypatch):
    database.init_database()
    monkeypatch.setattr(config, "TRENDS_MAX_ANALYSES", 1)
    monkeypatch.setattr(config, "TRENDS_RSS_MAX_PER_SOURCE", 2)
    database.mark_seen("trends:ph:seen", "trends_analysed")
    posts = [_post("reddit:top", points=500), _post("reddit:two", points=400),
             _post("ph:old", "Product Hunt", 0, 0, hours_old=80), _post("ph:seen", "Product Hunt", 0, 0),
             _post("ph:a", "Product Hunt", 0, 0, hours_old=10), _post("ph:b", "Product Hunt", 0, 0, hours_old=2),
             _post("ph:c", "Product Hunt", 0, 0, hours_old=5),
             _post("gnews:x", "Google News", 0, 0, hours_old=1)]
    info = {}
    kept = [p["id"] for p in trends.prefilter(posts, now=NOW, info=info)]
    assert kept == ["reddit:top", "ph:b", "ph:c", "gnews:x"]     # Reddit plafonné, RSS: 2 plus récents par flux
    assert info == {"kept": 6}                                   # retenus avant plafonds: 2 Reddit + 4 RSS


def test_rss_items_show_no_fake_votes():
    post = {**_post("ph:1", "Product Hunt", 0, 0), "community": "Lancements", "title": "Tool"}
    assert trends.llm_text(post).startswith("SOURCE: Product Hunt Lancements (flux RSS, sans votes)\n")
    card = trends.format_trend_message({**ANALYSIS, **post, "arbitrage": trends.ARBITRAGE_UNKNOWN,
                                        "suggest_counts": {}})
    assert "Product Hunt Lancements (flux RSS, sans votes)" in card and "0 points" not in card


def test_trends_seen_keys_do_not_collide_with_the_main_radar():
    database.init_database()
    database.mark_seen("reddit:a1", "rejected")                # vu par le radar principal
    assert trends.prefilter([_post("reddit:a1")], now=NOW) != []


def test_llm_text_has_no_author_and_is_capped():
    post = {**_post(), "title": "Need a tool", "text": "x" * 5000}
    text = trends.llm_text(post)
    assert text.startswith("SOURCE: Reddit r/x (100 points, 20 commentaires)\nTITRE: Need a tool")
    assert len(text) <= trends.MAX_LLM_CHARS + 20


# --- Indice d'arbitrage (Google Suggest) -----------------------------------------------------

@pytest.mark.parametrize("counts, label", [
    ({"us": 8, "ch": 0, "fr": 0}, trends.ARBITRAGE_VIRGIN),
    ({"us": 8, "ch": 3, "fr": 1}, trends.ARBITRAGE_EMERGING),
    ({"us": 8, "ch": 0, "fr": 4}, trends.ARBITRAGE_PRESENT),       # 4 * 2 = 8: pas moins de la moitié
    ({"us": 8, "ch": 8, "fr": 8}, trends.ARBITRAGE_PRESENT),
    ({"us": 0, "ch": 5, "fr": 5}, trends.ARBITRAGE_NO_US),
])
def test_classify_arbitrage(counts, label):
    assert trends.classify_arbitrage(counts) == label


def test_probe_queries_us_in_english_and_ch_fr_in_french(web):
    fake = web(suggest={"us": ["cast iron skillet", "cast iron skillet care"], "ch": [], "fr": ["poêle en fonte"]})
    result = trends.ArbitrageProbe().check("  Cast Iron   Skillet ", "Poêle en  fonte")
    assert result == {"label": trends.ARBITRAGE_PRESENT, "counts": {"us": 2, "ch": 0, "fr": 1}}
    assert [(c["params"]["gl"], c["params"]["hl"], c["params"]["q"]) for c in fake.calls] == [
        ("us", "en", "cast iron skillet"), ("ch", "fr", "poêle en fonte"), ("fr", "fr", "poêle en fonte")]
    assert all(c["url"] == trends.SUGGEST_URL and c["params"]["oe"] == "utf-8" for c in fake.calls)


def test_probe_stops_for_the_pass_after_the_first_refusal(web, capsys):
    fake = web(suggest={"us": ["a"], "ch": 429})
    probe = trends.ArbitrageProbe()
    assert probe.check("gadget", "gadget") == {"label": trends.ARBITRAGE_UNKNOWN, "counts": {}}
    assert probe.check("other", "autre") == {"label": trends.ARBITRAGE_UNKNOWN, "counts": {}}
    assert len(fake.calls) == 2                                # us puis ch refusé, plus rien ensuite
    assert "Google Suggest: HTTP 429" in capsys.readouterr().out


@pytest.mark.parametrize("content", [b"<html>captcha</html>", b'{"a": 1}', b'["q", "pas une liste"]'])
def test_unreadable_suggest_answer_is_unavailable(monkeypatch, content):
    monkeypatch.setattr(trends.requests, "get",
                        lambda *a, **k: SimpleNamespace(status_code=200, content=content))
    with pytest.raises(trends.SuggestUnavailable):
        trends.suggestions("x", "us", "en")


def test_probe_never_calls_in_dry_run_or_without_keyword(web):
    fake = web()
    assert trends.ArbitrageProbe(dry_run=True).check("x", "x")["label"] == trends.ARBITRAGE_UNKNOWN
    assert trends.ArbitrageProbe().check("  ", "x")["label"] == trends.ARBITRAGE_UNKNOWN
    assert trends.ArbitrageProbe().check("x", " ")["label"] == trends.ARBITRAGE_UNKNOWN
    assert fake.calls == []


# --- Qualification courte (LLM) ----------------------------------------------------------------

def test_parse_trend_accepts_the_strict_schema():
    assert parse_trend(json.dumps(ANALYSIS_RAW)) == ANALYSIS


@pytest.mark.parametrize("change", [
    {"score": 11}, {"score": "8"}, {"opportunity_type": "Dropshipping"}, {"name": ""}, {"keyword": " "},
    {"keyword": "one two three four five six"}, {"keyword_fr": ""}, {"keyword_fr": "un deux trois quatre cinq six"}, {"demand_signal": "**fort**"}, {"risks": "```code```"},
])
def test_parse_trend_rejects_invalid_answers(change, capsys):
    assert parse_trend(json.dumps({**ANALYSIS_RAW, **change})) is None
    assert parse_trend(None) is None and parse_trend("pas du json") is None


@pytest.mark.parametrize("kind, hint", [("produit", "produits physiques"), ("saas", "outils logiciels")])
def test_qualify_trend_sends_the_post_and_its_family(monkeypatch, kind, hint):
    sent = []

    def fake_call(self, provider, messages, response_format=None):
        sent.append(messages)
        return llm_client.LLMResponse(json.dumps(ANALYSIS_RAW), provider.model, provider.name, 10, 0.0001)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_call)
    client = LLMClient()
    assert client.qualify_trend("TITRE: x", kind) == ANALYSIS
    system, user = sent[0][0]["content"], sent[0][1]["content"]
    assert "E-commerce Physique" in system and "Micro-SaaS / Outil IA" in system and "Affiliation Rapide" in system
    assert "TITRE: x" in user and hint in user


def test_qualify_trend_retries_once_then_gives_up(monkeypatch):
    calls = []

    def fake_call(self, provider, messages, response_format=None):
        calls.append(provider.model)
        return llm_client.LLMResponse("pas du json", provider.model, provider.name, 10, 0.0)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_call)
    assert LLMClient().qualify_trend("x", "saas") is None
    # un seul nouvel essai par modèle, puis le modèle de secours
    assert calls == ["openai/gpt-oss-120b"] * 2 + ["openai/gpt-oss-20b"] * 2


def test_qualify_trend_respects_the_cost_cap(monkeypatch):
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", lambda *a, **k: pytest.fail("aucun appel"))
    client = LLMClient()
    client.total_cost = client.max_cost_per_run
    assert client.qualify_trend("x", "saas") is None


# --- Fiche Telegram ------------------------------------------------------------------------------

def _trend(**extra):
    return {**ANALYSIS, "id": 1, "source": "Reddit", "community": "r/BuyItForLife", "points": 120, "comments": 30,
            "url": "https://www.reddit.com/r/x/comments/abc/", "arbitrage": trends.ARBITRAGE_VIRGIN,
            "suggest_counts": {"us": 8, "ch": 0, "fr": 0}, **extra}


def test_trend_message_is_escaped_and_states_the_indicator_limit():
    text = trends.format_trend_message(_trend(name="Pan <script>", exact_name="", risks="a & b"))
    assert "📈 <b>Pan &lt;script&gt;</b> — 8/10" in text and "⚠️ Risques : a &amp; b" in text
    assert ("🗺️ Vierge en CH/FR (indice) (suggestions Google US 8 · CH 0 · FR 0, pas un volume de recherche)"
            in text)
    assert '<a href="https://www.reddit.com/r/x/comments/abc/">Voir la discussion</a>' in text
    assert "SearchText=cast+iron+skillet" in text and "q=po%C3%AAle+en+fonte" in text
    assert "📈 <b>Lodge cast iron skillet 26 cm</b>" in trends.format_trend_message(_trend())
    assert "suggestions" not in trends.format_trend_message(_trend(suggest_counts={}))
    unsafe = trends.format_trend_message(_trend(url="javascript:alert(1)"))
    assert "javascript" not in unsafe and "Voir la discussion" not in unsafe


# --- Passage complet ------------------------------------------------------------------------------

class FakeTelegram:
    def __init__(self):
        self.texts = []

    def __call__(self, request, timeout=None):
        self.texts.append(json.loads(request.data)["text"])
        return io.BytesIO(json.dumps({"ok": True, "result": {}}).encode())


def _real_pass_setup(monkeypatch, web, analysis=ANALYSIS):
    # Passage complet avec toutes les sources gratuites, Hacker News et Product Hunt réactivés
    monkeypatch.setattr(config, "TRENDS_HACKER_NEWS", True)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_HUNT", True)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["BuyItForLife"])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", [])
    monkeypatch.setattr(config, "TRENDS_HN_LISTS", [("showstories", "Show HN")])
    fake = web(reddit={("BuyItForLife", "hot"): [_reddit("1pan01")]}, hn_lists={"showstories": [5]},
               hn_items={5: _hn(5, score=10)}, suggest={"us": ["a", "b"], "ch": [], "fr": []})
    texts = []

    def fake_qualify(self, text, kind):
        texts.append((text, kind))
        return dict(analysis) if analysis else None
    monkeypatch.setattr(LLMClient, "qualify_trend", fake_qualify)
    telegram = FakeTelegram()
    monkeypatch.setattr(urllib.request, "urlopen", telegram)
    return fake, texts, telegram


def _run_cost_rows():
    with database.get_db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT mode, apify_cost_usd, llm_cost_usd, items_analyzed, alerts_sent FROM run_costs")]


def test_full_trends_pass_then_second_pass_does_nothing(monkeypatch, web):
    fake, texts, telegram = _real_pass_setup(monkeypatch, web)
    first = trends.run_trends()
    assert first == {"collected": 2, "candidates": 1, "analysed": 1, "stored": 1, "notified": 1}
    assert texts[0][1] == "produit" and "secret_handle" not in texts[0][0]
    assert len(telegram.texts) == 1 and "Vierge en CH/FR (indice)" in telegram.texts[0]
    with database.get_db() as conn:
        row = dict(conn.execute("SELECT * FROM trends").fetchone())
    assert row["external_id"] == "reddit:1pan01" and row["arbitrage"] == trends.ARBITRAGE_VIRGIN
    assert json.loads(row["suggest_counts"]) == {"us": 2, "ch": 0, "fr": 0}
    assert "secret_handle" not in json.dumps(row, default=str)
    assert _run_cost_rows() == [{"mode": "trends", "apify_cost_usd": 0.0, "llm_cost_usd": 0.0,
                                 "items_analyzed": 1, "alerts_sent": 1}]

    second = trends.run_trends()
    assert second == {"collected": 2, "candidates": 0, "analysed": 0, "stored": 0, "notified": 0}
    assert len(texts) == 1 and len(telegram.texts) == 1


@pytest.mark.parametrize("token", [(503, {"message": "max clients have been reached"}), None])
def test_reddit_outage_or_missing_credentials_keep_hn_and_suggest_running(monkeypatch, web, token):
    fake, texts, telegram = _real_pass_setup(monkeypatch, web)
    fake.hn_items[5] = _hn(5, score=80)
    if token:
        fake.token = token
    else:
        monkeypatch.setattr(config, "REDDIT_CLIENT_ID", "")
    stats = trends.run_trends()
    assert stats["collected"] == 1 and stats["analysed"] == 1          # le post Hacker News seul
    assert texts[0][1] == "saas" and len(telegram.texts) == 1
    assert [c["params"]["gl"] for c in fake.calls if "suggestqueries" in c["url"]] == ["us", "ch", "fr"]


def test_full_pass_analyses_product_hunt_and_google_news(monkeypatch, web):
    fake, texts, telegram = _real_pass_setup(monkeypatch, web)
    monkeypatch.setattr(config, "TRENDS_GNEWS_QUERIES", ["viral product"])
    fake.product_hunt = _ph_feed(_ph_entry(11))
    fake.gnews = {"viral product": _gnews_feed(_gnews_item("g1"))}
    stats = trends.run_trends()
    assert stats["collected"] == 4 and stats["analysed"] == 3                # Reddit, Product Hunt, Google News
    assert sorted(kind for _, kind in texts) == ["produit", "produit", "saas"]
    assert any(t.startswith("SOURCE: Google News US (flux RSS, sans votes)") for t, _ in texts)
    with database.get_db() as conn:
        sources = sorted(r[0] for r in conn.execute("SELECT source FROM trends"))
    assert sources == ["Google News", "Product Hunt", "Reddit"]
    # l'indice Suggest CH/FR est calculé pour chaque article (3 marchés x 3 analyses)
    assert len([c for c in fake.calls if "suggestqueries" in c["url"]]) == 9


def test_failed_analysis_is_not_marked_seen(monkeypatch, web):
    _real_pass_setup(monkeypatch, web, analysis=None)
    assert trends.run_trends()["analysed"] == 0
    assert not database.is_seen("trends:reddit:1pan01")


def test_low_score_is_stored_but_not_sent(monkeypatch, web):
    # La note publiée est calculée (scoring.py): un 9/10 du LLM ne suffit pas avec 1,2-2 $ par vente
    low_gain = {**ANALYSIS, "score": 9, "unit_economics": "Commission 3-5 % sur 40 $, soit 1,2-2 $ par vente"}
    _, _, telegram = _real_pass_setup(monkeypatch, web, analysis=low_gain)
    assert trends.run_trends()["stored"] == 1
    with database.get_db() as conn:
        assert conn.execute("SELECT score FROM trends").fetchone()[0] <= 5
    assert telegram.texts == []


def test_trends_pass_never_calls_apify(monkeypatch, web):
    import scrapers
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    monkeypatch.setattr(scrapers, "ApifyClient", lambda *a, **k: pytest.fail("Apify interdit dans --trends"))
    _real_pass_setup(monkeypatch, web)
    trends.run_trends()


def test_trends_dry_run_calls_nothing_and_never_touches_the_database(monkeypatch, isolated, capsys):
    def forbidden(*a, **k):
        raise AssertionError("aucun appel en dry-run")
    monkeypatch.setattr(trends.requests, "get", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(LLMClient, "qualify_trend", forbidden)
    stats = trends.run_trends(dry_run=True)
    assert stats == {"collected": 2, "candidates": 1, "analysed": 1, "stored": 1, "notified": 0}
    assert not os.path.exists(isolated) and config.DB_PATH == isolated
    out = capsys.readouterr().out
    assert "1 fiche(s) tendance simulée(s), rien envoyé" in out
    assert "2 post(s) collecté(s), 1 retenu(s) par le pré-filtre, 1 sélectionné(s) pour analyse (plafonds), " \
        "1 analysé(s)" in out


def test_trends_are_purged_after_90_days():
    database.init_database()
    with database.get_db() as conn:
        conn.execute("""INSERT INTO trends (external_id, created_at, source, community, kind, url, title, points,
                        comments, score, opportunity_type, name, keyword, keyword_fr, demand_signal, risks, arbitrage,
                        suggest_counts) VALUES ('reddit:old', datetime('now', '-91 days'), 'Reddit', 'r/x', 'produit',
                        'https://x', 't', 1, 1, 8, 'Affiliation Rapide', 'n', 'k', 'kf', 'd', 'r', 'a', '{}')""")
        conn.commit()
    database.init_database()
    assert not database.trend_exists("reddit:old")


def test_weekly_report_includes_trends(monkeypatch, web):
    _real_pass_setup(monkeypatch, web, analysis={**ANALYSIS, "score": 9, "name": "Poêle tendance"})
    trends.run_trends()
    with database.get_db() as conn:
        data = weekly_report.collect(conn)
    assert data["count"] == 1 and data["top"][0]["name"] == "Poêle tendance"
    assert data["top"][0]["source"] == "Tendance Reddit"


# --- CLI ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("argv", [["--trends"], ["--trends", "--dry-run"]])
def test_cli_routes_trends(monkeypatch, argv):
    calls = []
    monkeypatch.setattr(trends, "run_trends", lambda dry_run=False: calls.append(dry_run) or {})
    monkeypatch.setattr(sys, "argv", ["radar.py", *argv])
    radar.main()
    assert calls == ["--dry-run" in argv]


@pytest.mark.parametrize("other", ["--ecommerce", "--explain", "--test-telegram", "--weekly-report"])
def test_cli_trends_does_not_combine(monkeypatch, other):
    monkeypatch.setattr(sys, "argv", ["radar.py", "--trends", other])
    with pytest.raises(SystemExit) as exit_info:
        radar.main()
    assert exit_info.value.code == 2
