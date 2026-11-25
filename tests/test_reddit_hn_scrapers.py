"""Sources Reddit (Actor Apify) et Hacker News (API Algolia): input économique,
normalisation, identifiants, filtrage par mots-clés, NLPD (pas de pseudo),
fail-safe, dry-run, intégration."""
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
import requests

import budget
import config
import dashboard
import database
import radar
import scrapers

KEYWORDS = ["scraper", "integration"]
SUBS = ["forhire", "SaaS"]

REDDIT_ITEMS = [
    {"id": "1qw5kwf", "type": "post", "title": "Need a scraper for 500 product pages",
     "selfText": "I need a scraper that exports prices to a CSV.\n\nBudget $200, this week.",
     "author": "jane_doe", "subreddit": "forhire", "numComments": 4,
     "createdAt": "2026-11-23T09:30:00.000Z",
     "permalink": "/r/forhire/comments/1qw5kwf/need_a_scraper_for_500_product_pages/",
     "url": "https://www.reddit.com/r/forhire/comments/1qw5kwf/need_a_scraper_for_500_product_pages/"},
    {"id": "t3_2ab3cd4", "type": "post", "title": "Stripe webhooks failing",
     "selfText": "[removed]", "author": "bob", "createdAt": "2026-11-23T10:00:00Z",
     "permalink": "https://www.reddit.com/r/SaaS/comments/2ab3cd4/stripe/?utm_source=share",
     "numComments": 0},
    # Ne contient aucun mot-clé: écarté localement (jamais envoyé au FILTER)
    {"id": "3zz9yy8", "type": "post", "title": "Show off your SaaS", "selfText": "weekly thread",
     "author": "mod", "permalink": "/r/SaaS/comments/3zz9yy8/show/", "createdAt": "2026-11-23T11:00:00Z"},
    # Commentaire: ignoré
    {"id": "m3abc12", "type": "comment", "postId": "1qw5kwf", "body": "need a scraper too", "author": "x",
     "permalink": "/r/forhire/comments/1qw5kwf/x/m3abc12/"},
    # Doublon du premier post: ignoré
    {"id": "1qw5kwf", "type": "post", "title": "Need a scraper for 500 product pages", "selfText": "",
     "permalink": "/r/forhire/comments/1qw5kwf/x/"},
]
REDDIT_ITEMS[1]["title"] = "Stripe integration help: webhooks failing"


class FakeApify:
    """Faux ApifyClient: enregistre l'appel, renvoie un run et un dataset nommé « posts »."""

    def __init__(self, items=None, run=None, error=None):
        self.items = REDDIT_ITEMS if items is None else items
        self.run = {"status": "SUCCEEDED", "defaultDatasetId": "default-ds",
                    "namedDatasetIds": {"posts": "posts-ds"}} if run is None else run
        self.error = error
        self.calls = []
        self.tokens = []

    def __call__(self, token):
        self.tokens.append(token)
        return self

    def actor(self, actor_id):
        fake = self

        class Actor:
            def call(self, **kwargs):
                fake.calls.append({"actor": actor_id, **kwargs})
                if fake.error:
                    raise fake.error
                return fake.run
        return Actor()

    def dataset(self, dataset_id):
        fake = self

        class Dataset:
            def list_items(self, limit=None):
                fake.calls.append({"dataset": dataset_id, "limit": limit})
                return SimpleNamespace(items=list(fake.items))
        return Dataset()


@pytest.fixture
def apify(monkeypatch):
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")

    def install(**kwargs):
        fake = FakeApify(**kwargs)
        monkeypatch.setattr(scrapers, "ApifyClient", fake)
        return fake
    return install


# --- Reddit via Apify ----------------------------------------------------------

def test_reddit_actor_is_called_once_with_an_economical_input(apify):
    fake = apify()
    scrapers.scrape_reddit_apify(KEYWORDS, SUBS)

    run_call = fake.calls[0]
    assert fake.tokens == ["apify-test-token"]
    assert run_call["actor"] == "prodiger/reddit-scraper" == config.APIFY_REDDIT_ACTOR_ID
    assert run_call["run_input"] == {
        "urls": [{"url": "https://www.reddit.com/r/forhire/new/"}, {"url": "https://www.reddit.com/r/SaaS/new/"}],
        "sort": "new",
        "maxPostsPerSource": 20,
        "includeComments": False,
        "filterKeywords": KEYWORDS,
    }
    assert run_call["max_items"] == 40  # 2 subreddits x 20
    assert run_call["max_total_charge_usd"] == Decimal("0.25")
    assert run_call["timeout_secs"] == 180
    assert sum("actor" in c for c in fake.calls) == 1  # un seul run
    assert fake.calls[1] == {"dataset": "posts-ds", "limit": 40}


def test_reddit_items_are_normalized_like_x_and_hn(apify):
    apify()
    posts = scrapers.scrape_reddit_apify(KEYWORDS, SUBS)

    assert [p["id"] for p in posts] == ["reddit:1qw5kwf", "reddit:2ab3cd4"]
    first, second = posts
    assert first == {
        "id": "reddit:1qw5kwf",
        "platform": "Reddit",
        "text": ("Need a scraper for 500 product pages\n\n"
                 "I need a scraper that exports prices to a CSV.\nBudget $200, this week."),
        "author": "unknown",
        "url": "https://www.reddit.com/r/forhire/comments/1qw5kwf/need_a_scraper_for_500_product_pages/",
        "created_at": "2026-11-23T09:30:00.000Z",
        "comments": 4,
        "query": "scraper",
    }
    assert second["text"] == "Stripe integration help: webhooks failing"  # [removed] retiré
    assert second["url"] == "https://www.reddit.com/r/SaaS/comments/2ab3cd4/stripe/"
    assert second["query"] == "integration"
    assert scrapers.RUN_STATS["reddit_posts"] == 2


def test_reddit_author_handle_never_kept(apify):
    apify()
    for post in scrapers.scrape_reddit_apify(KEYWORDS, SUBS):
        assert post["author"] == "unknown"
        assert "jane_doe" not in repr(post) and "bob" not in repr(post)


def test_reddit_local_keyword_filter_drops_posts_without_keyword(apify, capsys):
    apify()
    posts = scrapers.scrape_reddit_apify(KEYWORDS, SUBS)
    assert "reddit:3zz9yy8" not in {p["id"] for p in posts}
    assert "1 sans mot-clé écarté(s)" in capsys.readouterr().out


def test_keyword_match_is_case_insensitive_and_returns_the_keyword():
    assert scrapers.keyword_match("NEED A SCRAPER asap", KEYWORDS) == "scraper"
    assert scrapers.keyword_match("Our Stripe Integration broke", KEYWORDS) == "integration"
    assert scrapers.keyword_match("I’d like help", ["i'd like"]) == "i'd like"
    assert scrapers.keyword_match("nothing here", KEYWORDS) is None


def test_reddit_default_dataset_used_when_no_named_posts_dataset(apify):
    fake = apify(run={"status": "SUCCEEDED", "defaultDatasetId": "default-ds"})
    assert scrapers.scrape_reddit_apify(KEYWORDS, SUBS)
    assert fake.calls[1]["dataset"] == "default-ds"


@pytest.mark.parametrize("token", ["", None])
def test_missing_token_warns_and_returns_nothing(monkeypatch, capsys, token):
    monkeypatch.setattr(config, "APIFY_TOKEN", token or "")
    fake = FakeApify()
    monkeypatch.setattr(scrapers, "ApifyClient", fake)
    assert scrapers.scrape_reddit_apify(KEYWORDS, SUBS) == []
    assert fake.tokens == []  # aucun client créé
    assert "APIFY_API_TOKEN absent, Reddit ignoré" in capsys.readouterr().out


@pytest.mark.parametrize("error", [
    RuntimeError("Monthly usage hard limit exceeded"),
    TimeoutError("timed out"),
    ConnectionError("network down (https://api.apify.com/v2/acts)"),
])
def test_apify_error_is_logged_and_returns_nothing(apify, capsys, error):
    apify(error=error)
    assert scrapers.scrape_reddit_apify(KEYWORDS, SUBS) == []
    out = capsys.readouterr().out
    assert "Reddit (Apify): erreur" in out and "Reddit ignoré" in out
    assert "https://" not in out.split("Reddit (Apify): erreur")[1]


@pytest.mark.parametrize("status", ["FAILED", "TIMED-OUT", "ABORTED"])
def test_unsuccessful_run_returns_nothing(apify, capsys, status):
    fake = apify(run={"status": status, "defaultDatasetId": "d"})
    assert scrapers.scrape_reddit_apify(KEYWORDS, SUBS) == []
    assert f"statut {status}" in capsys.readouterr().out
    assert not any("dataset" in c for c in fake.calls)


def test_filter_keywords_are_sent_lowercase(apify):
    fake = apify()
    scrapers.scrape_reddit_apify(["Cold Email", "CRM"], SUBS)
    assert fake.calls[0]["run_input"]["filterKeywords"] == ["cold email", "crm"]


def test_no_keywords_means_no_run(apify):
    fake = apify()
    assert scrapers.scrape_reddit_apify([], SUBS) == []
    assert fake.calls == []


def test_reddit_ids():
    assert scrapers.reddit_external_id("1QW5KWF") == "reddit:1qw5kwf"
    assert scrapers.reddit_external_id("t3_abc123") == "reddit:abc123"
    assert scrapers.reddit_external_id(None, "https://www.reddit.com/r/x/comments/zz11/y/") == "reddit:zz11"
    assert scrapers.reddit_external_id("not an id!", "https://www.reddit.com/r/x/") is None


# --- Hacker News -------------------------------------------------------------

HN_JSON = {"hits": [
    {"objectID": "42424242", "title": "Ask HN: Need a Zapier automation for invoices?",
     "story_text": "<p>We use Stripe &amp; Notion.</p><p>Who can help?</p>", "author": "pg_fan",
     "created_at": "2026-11-23T08:00:00Z", "num_comments": 3},
    {"objectID": "42424243", "title": None, "author": "someone",
     "comment_text": "I&#x27;d pay for a <i>scraper</i> &gt; 1000 pages <a href=\"https://example.com\">here</a>",
     "created_at": "2026-11-23T09:00:00Z"},
    {"objectID": "pas-un-id", "title": "ignoré"},
    {"objectID": "42424244", "title": None, "comment_text": ""},
]}


def _response(status=200, text="", data=None):
    return SimpleNamespace(status_code=status, text=text, json=lambda: data)


@pytest.fixture
def http(monkeypatch):
    calls = []

    def install(response):
        def fake_get(url, params=None, timeout=None, headers=None):
            calls.append({"url": url, "params": params or {}, "timeout": timeout, "headers": headers or {}})
            if isinstance(response, Exception):
                raise response
            return response
        monkeypatch.setattr(requests, "get", fake_get)
        return calls
    return install


def test_hn_hits_are_parsed_cleaned_and_identified(http):
    http(_response(data=HN_JSON))
    posts = scrapers.scrape_hackernews("need a scraper")

    assert [p["id"] for p in posts] == ["hn:42424242", "hn:42424243"]
    ask, comment = posts
    assert ask["platform"] == comment["platform"] == "HN"
    assert ask["url"] == "https://news.ycombinator.com/item?id=42424242"
    assert ask["text"] == "Ask HN: Need a Zapier automation for invoices?\n\nWe use Stripe & Notion.\nWho can help?"
    assert comment["text"] == "I'd pay for a scraper > 1000 pages here"
    assert "<" not in ask["text"] + comment["text"]
    assert ask["author"] == "unknown" and "pg_fan" not in repr(ask)
    assert ask["created_at"] == "2026-11-23T08:00:00Z"
    assert scrapers.RUN_STATS["hn_posts"] == 2


def test_hn_request_ask_hn_and_comments_of_the_last_7_days(http):
    calls = http(_response(data={"hits": []}))
    now = datetime(2026, 11, 24, 12, 0, tzinfo=timezone.utc)
    scrapers.scrape_hackernews("need a scraper", now=now)

    call = calls[0]
    assert call["url"] == "https://hn.algolia.com/api/v1/search_by_date"
    since = int(datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc).timestamp())
    assert call["params"] == {"query": "need a scraper", "tags": "(ask_hn,comment)",
                              "numericFilters": f"created_at_i>{since}", "hitsPerPage": "30"}
    assert call["timeout"] == 15
    assert call["headers"]["User-Agent"] == config.HTTP_USER_AGENT
    assert "radar-opportunites" in config.HTTP_USER_AGENT and "@" not in config.HTTP_USER_AGENT


@pytest.mark.parametrize("failure", [
    _response(status=500, data=None),
    requests.Timeout("timeout (https://hn.algolia.com/api/v1/search_by_date)"),
    _response(data=None),  # JSON vide
])
def test_hn_failure_is_logged_and_returns_nothing(http, capsys, failure):
    http(failure)
    assert scrapers.scrape_hackernews("need a scraper") == []
    out = capsys.readouterr().out
    assert "Hacker News" in out and "requête ignorée" in out
    assert "https://" not in out.split("Hacker News (Algolia)")[1]  # aucune URL dans le log d'erreur


def test_hn_http_429_is_named_in_the_log(http, capsys):
    http(_response(status=429, data={"hits": []}))
    assert scrapers.scrape_hackernews("q") == []
    assert "Hacker News: HTTP 429, requête ignorée" in capsys.readouterr().out


# --- Texte -------------------------------------------------------------------

def test_long_text_is_truncated_at_1500_on_a_word_boundary():
    text = scrapers.post_text("Titre", "mot " * 1000)
    assert len(text) <= 1500
    assert text.endswith("mot…")
    assert config.MAX_POST_CHARS == 1500
    assert scrapers.truncate_text("court") == "court"


def test_long_reddit_body_is_truncated(apify):
    apify(items=[{**REDDIT_ITEMS[0], "selfText": "need a scraper " * 500}])
    post = scrapers.scrape_reddit_apify(KEYWORDS, SUBS)[0]
    assert len(post["text"]) <= 1500


def test_post_datetime_for_x_reddit_and_hn():
    x = scrapers.post_datetime({"id": "x:1861234567890123401"})
    reddit = scrapers.post_datetime({"id": "reddit:a", "created_at": "2026-11-23T09:30:00.000Z"})
    hn = scrapers.post_datetime({"id": "hn:1", "created_at": "2026-11-23T08:00:00Z"})
    assert x.year == 2024
    assert reddit == datetime(2026, 11, 23, 9, 30, tzinfo=timezone.utc)
    assert hn == datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)
    assert scrapers.post_datetime({"id": "hn:2", "created_at": "pas une date"}) is None


# --- Intégration --------------------------------------------------------------

def _spy_sources(monkeypatch):
    calls = []

    def fake_x(keyword):
        calls.append(("x", keyword))
        return []

    def fake_hn(keyword):
        calls.append(("hn", keyword))
        return [{"id": f"hn:{len(calls)}", "platform": "HN", "text": "t", "url": "u"}]

    def fake_reddit(keywords, subreddits):
        calls.append(("reddit", tuple(keywords), tuple(subreddits)))
        return [{"id": f"reddit:{subreddits[0].lower()}", "platform": "Reddit", "text": "t", "url": "u",
                 "query": keywords[-1]}]

    monkeypatch.setattr(scrapers, "scrape_x_duckduckgo", fake_x)
    monkeypatch.setattr(scrapers, "scrape_hackernews", fake_hn)
    monkeypatch.setattr(scrapers, "scrape_reddit_apify", fake_reddit)
    return calls


def _q(keyword, niche):
    return {"type": "keyword", "keyword": keyword, "niche_name": niche, "niche_config": config.NICHES[niche]}


AUTO, GROWTH = config.NICHES["automation_ai"], config.NICHES["b2b_growth"]


def test_one_reddit_run_per_niche_with_its_subreddits_and_all_its_keywords(monkeypatch):
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "reddit", "hn"})
    calls = _spy_sources(monkeypatch)
    radar.QUERY_STATS.clear()
    queries = [_q("scraper", "automation_ai"), _q("webhook", "automation_ai"), _q("cold email", "b2b_growth")]

    posts = radar.collect_queries(queries)

    assert calls == [("x", "scraper"), ("hn", "scraper"), ("x", "webhook"), ("hn", "webhook"),
                     ("x", "cold email"), ("hn", "cold email"),
                     ("reddit", tuple(AUTO["keywords"]), tuple(AUTO["subreddits"])),
                     ("reddit", tuple(GROWTH["keywords"]), tuple(GROWTH["subreddits"]))]
    assert sum(c[0] == "reddit" for c in calls) == 2  # un run par niche, pas par requête
    assert radar.QUERY_STATS["looking for"]["reddit"] == 1   # dernier mot-clé de automation_ai
    assert radar.QUERY_STATS["pay for"]["reddit"] == 1       # dernier mot-clé de b2b_growth
    assert radar.QUERY_STATS["scraper"]["hn"] == 1
    assert {p["id"] for p in posts} >= {"reddit:n8n", "reddit:saas"}


def test_reddit_and_hn_are_skipped_when_disabled(monkeypatch):
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x"})
    calls = _spy_sources(monkeypatch)
    radar.collect_queries([_q("scraper", "automation_ai")])
    assert calls == [("x", "scraper")]


def test_missing_apify_token_does_not_stop_x_and_hn(monkeypatch, capsys):
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "reddit", "hn"})
    monkeypatch.setattr(config, "APIFY_TOKEN", "")
    real_reddit = scrapers.scrape_reddit_apify
    calls = _spy_sources(monkeypatch)
    monkeypatch.setattr(scrapers, "scrape_reddit_apify", real_reddit)
    posts = radar.collect_queries([_q("scraper", "automation_ai")])
    assert [c[0] for c in calls] == ["x", "hn"]
    assert [p["id"] for p in posts] == ["hn:2"]
    assert "APIFY_API_TOKEN absent" in capsys.readouterr().out


def test_a_failing_source_does_not_stop_the_others(monkeypatch):
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "reddit", "hn"})
    calls = _spy_sources(monkeypatch)

    def broken(keywords, subreddits):
        raise RuntimeError("panne")
    monkeypatch.setattr(scrapers, "scrape_reddit_apify", broken)
    posts = radar.collect_queries([_q("scraper", "automation_ai")])
    assert [p["id"] for p in posts] == ["hn:2"]


def test_dry_run_never_calls_apify_even_with_token_and_reddit_enabled(monkeypatch, capsys, isolated):
    import os
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "reddit", "hn"})
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    fake = FakeApify()
    monkeypatch.setattr(scrapers, "ApifyClient", fake)

    def no_network(*a, **k):
        raise AssertionError("appel réseau en dry-run")
    monkeypatch.setattr(requests, "get", no_network)
    monkeypatch.setattr(requests, "post", no_network)

    radar.run_radar(dry_run=True)

    assert fake.tokens == [] and fake.calls == []
    assert not os.path.exists(isolated)  # la base configurée (le vrai leads.db) n'est pas touchée
    assert "Nouvelles opportunités: 3" in capsys.readouterr().out


def test_reddit_and_hn_opportunities_are_stored_and_shown_in_dashboard():
    database.init_database()
    for external_id, platform, url in (("reddit:1qw5kwf", "Reddit", "https://www.reddit.com/r/forhire/comments/1qw5kwf/x/"),
                                       ("hn:42424242", "HN", "https://news.ycombinator.com/item?id=42424242")):
        assert database.insert_opportunity(
            external_id=external_id, platform=platform, niche=config.AUTOMATION_NICHE, score=8,
            monetization_type="Prestation", estimated_value="50-300$", original_text="texte",
            summary="résumé", suggested_reply="r", dm_closing_script="d", url=url)
    # Déduplication: le même post n'est jamais stocké deux fois
    assert database.insert_opportunity(
        external_id="reddit:1qw5kwf", platform="Reddit", niche="n", score=9, monetization_type="Prestation",
        estimated_value="?", original_text="t", summary="s", suggested_reply="r", dm_closing_script="d",
        url="u") is None
    client = dashboard.app.test_client()

    page = client.get("/").get_data(as_text=True)
    assert '<option value="Reddit">Reddit</option>' in page
    assert '<option value="HN">Hacker News</option>' in page
    assert "bg-orange-900 text-orange-200" in page and "bg-amber-900 text-amber-200" in page
    assert 'href="https://news.ycombinator.com/item?id=42424242"' in page

    only_reddit = client.get("/?platform=Reddit").get_data(as_text=True)
    assert "reddit.com/r/forhire/comments/1qw5kwf" in only_reddit
    assert "news.ycombinator.com" not in only_reddit.split("</select>")[-1]


def test_explain_shows_platform_and_age_of_reddit_posts(monkeypatch, capsys):
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"reddit"})
    monkeypatch.setattr(radar, "build_query_list", lambda: [_q("scraper", "automation_ai")])
    monkeypatch.setattr(scrapers, "scrape_reddit_apify", lambda keywords, subreddits: [
        {"id": "reddit:a", "platform": "Reddit", "url": "u", "created_at": "2026-11-23T09:30:00+00:00",
         "text": "Need a scraper for 500 pages, budget 200$", "query": "q"}])
    monkeypatch.setattr(radar.llm_client.LLMClient, "filter", lambda self, text: True)
    monkeypatch.setattr(radar.llm_client.LLMClient, "explain_filter", lambda self, text, v: "demande claire")
    radar.run_explain()
    out = capsys.readouterr().out
    assert "Reddit · il y a" in out and "(2026-11-23 09:30 UTC)" in out


def test_apify_is_blocked_by_default_in_tests():
    with pytest.raises(AssertionError, match="Appel réseau interdit"):
        scrapers.ApifyClient("token")


def test_comment_items_are_dropped_even_with_a_title_and_text():
    # Certains éléments « comment » de l'Actor reprennent le titre du post parent:
    # seul le champ type les distingue d'un vrai post.
    comment = {"id": "m3abc99", "type": "comment", "title": "Need a scraper for 500 product pages",
               "selfText": "me too", "permalink": "/r/forhire/comments/1qw5kwf/x/m3abc99/"}
    assert scrapers.normalize_reddit_item(comment) is None
    assert scrapers.normalize_reddit_item({**comment, "type": "post"}) is not None


# --- Gouvernance financière (lot 1): coût réel et coupe-circuit Apify -------------

def test_reddit_run_cost_is_added_to_the_pass(apify):
    apify(run={"status": "SUCCEEDED", "defaultDatasetId": "default-ds", "usageTotalUsd": 0.07})
    scrapers.scrape_reddit_apify(KEYWORDS, SUBS)
    assert budget.SESSION["apify_usd"] == 0.07


def test_reddit_run_without_cost_counts_its_cap_even_when_unsuccessful(apify):
    apify(run={"status": "FAILED", "defaultDatasetId": "default-ds"})
    assert scrapers.scrape_reddit_apify(KEYWORDS, SUBS) == []
    assert budget.SESSION["apify_usd"] == config.APIFY_REDDIT_MAX_CHARGE_USD == 0.25


def test_breaker_skips_the_paid_reddit_run_but_not_hacker_news(apify, capsys):
    database.init_database()
    database.record_run_cost("ecommerce", 1.8, 0.0, 0, 0)
    fake = apify()
    assert scrapers.scrape_reddit_apify(KEYWORDS, SUBS) == []
    assert fake.calls == []
    assert "🛑 Reddit (Apify): coupe-circuit budgétaire, 1.80 $ dépensés sur 7 jours + 0.25 $" in \
        capsys.readouterr().out


class FakeXApify:
    def __init__(self, run):
        self.run, self.calls = run, []

    def __call__(self, token):
        return self

    def actor(self, actor_id):
        fake = self

        class Actor:
            def call(self, **kwargs):
                fake.calls.append(actor_id)
                return fake.run
        return Actor()

    def dataset(self, dataset_id):
        return SimpleNamespace(iterate_items=lambda: iter([]))


@pytest.mark.parametrize("scrape, arg, label", [
    ("scrape_x_apify", "crm", "X (Apify)"),
    ("scrape_tiktok", "crm", "TikTok (Apify)"),
    ("scrape_instagram", ["crm"], "Instagram (Apify)"),
])
def test_uncapped_apify_runs_add_their_cost_and_stop_once_the_budget_is_reached(monkeypatch, capsys,
                                                                               scrape, arg, label):
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    fake = FakeXApify({"defaultDatasetId": "x-ds", "usageTotalUsd": 0.3})
    monkeypatch.setattr(scrapers, "ApifyClient", fake)
    getattr(scrapers, scrape)(arg)
    assert budget.SESSION["apify_usd"] == 0.3 and len(fake.calls) == 1
    database.init_database()
    database.record_run_cost("radar", 1.7, 0.0, 0, 0)               # 1,7 + 0,3 du passage = 2,0 atteint
    assert getattr(scrapers, scrape)(arg) == []
    assert len(fake.calls) == 1
    assert f"🛑 {label}: coupe-circuit budgétaire" in capsys.readouterr().out
