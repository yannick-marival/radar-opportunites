"""Source payante --trends: X via l'Actor Apify (opt-in TRENDS_X_VIA_APIFY)."""
from datetime import datetime, timezone

import pytest

import budget
import config
import database
import scrapers
import trends
from test_reddit_hn_scrapers import FakeApify

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
TWEETS = [
    {"type": "tweet", "id": "1860000000000000001", "url": "https://x.com/jane/status/1860000000000000001?s=20",
     "text": "TikTok made me buy it:\n  this  magnetic cable clip", "likeCount": 420, "replyCount": 12,
     "createdAt": "Sat Nov 28 08:00:00 +0000 2026", "author": {"userName": "jane_doe"}},
    {"type": "tweet", "id": "2", "twitterUrl": "https://twitter.com/bob/status/1860000000000000002",
     "text": "Someone should build this", "likeCount": 3, "replyCount": 15, "createdAt": "2026-11-28T09:00:00Z"},
    {"type": "tweet", "url": "https://x.com/a/status/1860000000000000003", "text": "reply", "isReply": True,
     "likeCount": 900, "createdAt": "Sat Nov 28 08:00:00 +0000 2026"},
    {"type": "tweet", "url": "https://x.com/a/status/1860000000000000004", "text": "rt", "isRetweet": True,
     "likeCount": 900, "createdAt": "Sat Nov 28 08:00:00 +0000 2026"},
    {"type": "tweet", "url": "https://x.com/a/profile", "text": "no status", "likeCount": 900,
     "createdAt": "Sat Nov 28 08:00:00 +0000 2026"},
    {"type": "tweet", "url": "https://x.com/a/status/1860000000000000005", "text": "no date", "likeCount": 900},
    {"type": "tweet", "url": "https://x.com/a/status/1860000000000000006", "text": "low", "likeCount": 5,
     "replyCount": 1, "createdAt": "Sat Nov 28 08:00:00 +0000 2026"},
]


@pytest.fixture
def apify(monkeypatch):
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    monkeypatch.setattr(config, "TRENDS_X_VIA_APIFY", True)
    monkeypatch.setattr(config, "TRENDS_X_PRODUCT_QUERIES", ["tiktok made me buy it"])
    monkeypatch.setattr(config, "TRENDS_X_SAAS_QUERIES", ['someone "should" build', "is there an app that"])
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 5.0)
    budget.reset_session()

    def install(**kwargs):
        kwargs.setdefault("run", {"status": "SUCCEEDED", "defaultDatasetId": "ds", "usageTotalUsd": 0.004})
        fake = FakeApify(items=TWEETS, **kwargs)
        monkeypatch.setattr(scrapers, "ApifyClient", fake)
        return fake
    return install


def test_one_capped_run_per_family_and_normalised_tweets(apify, capsys):
    fake = apify()
    posts = trends.collect_x_apify(now=NOW)
    runs = [c for c in fake.calls if "actor" in c]
    assert [r["actor"] for r in runs] == [config.APIFY_ACTORS["x_twitter"]] * 2
    assert runs[0]["run_input"] == {"searchTerms": ['"tiktok made me buy it" lang:en -filter:replies '
                                                    "-filter:nativeretweets min_faves:20 since:2026-11-25"],
                                    "maxItems": 20, "queryType": "Latest"}
    assert runs[1]["run_input"]["searchTerms"][0].startswith('"someone should build" lang:en')
    assert [r["max_items"] for r in runs] == [20, 40]
    assert [float(r["max_total_charge_usd"]) for r in runs] == [0.03, 0.03]
    # mêmes tweets renvoyés aux deux runs: dédoublonnés, la première famille garde le tweet
    assert [(p["id"], p["kind"]) for p in posts] == [("x:1860000000000000001", "produit"),
                                                     ("x:1860000000000000002", "produit"),
                                                     ("x:1860000000000000006", "produit")]
    first = posts[0]
    assert first == {"id": "x:1860000000000000001", "source": "X", "community": "produits viraux", "kind": "produit",
                     "url": "https://x.com/jane/status/1860000000000000001",
                     "title": "TikTok made me buy it: this magnetic cable clip",
                     "text": "TikTok made me buy it: this magnetic cable clip", "points": 420, "comments": 12,
                     "created": datetime(2026, 11, 28, 8, 0, tzinfo=timezone.utc)}
    assert posts[1]["created"] == datetime(2026, 11, 28, 9, 0, tzinfo=timezone.utc)
    assert "jane_doe" not in repr(posts)
    assert budget.SESSION["apify_usd"] == pytest.approx(0.008)
    assert trends.engagement_text(first) == "420 likes, 12 réponses"


def test_x_engagement_threshold_in_prefilter(apify):
    database.init_database()
    apify()
    kept = trends.prefilter(trends.collect_x_apify(now=NOW), now=NOW)
    assert [p["id"] for p in kept] == ["x:1860000000000000001", "x:1860000000000000002"]  # 20 likes ou 10 réponses


def test_off_by_default(apify, monkeypatch):
    fake = apify()
    monkeypatch.setattr(config, "TRENDS_X_VIA_APIFY", False)
    for name in ("collect_reddit", "collect_hn", "collect_product_hunt", "collect_google_news",
                 "collect_google_trends"):
        monkeypatch.setattr(trends, name, lambda: [])
    assert trends.collect_all() == [] and fake.calls == []
    monkeypatch.setattr(config, "TRENDS_X_VIA_APIFY", True)
    assert len(trends.collect_all()) == 3


def test_no_token_budget_or_failure_skips_x(apify, monkeypatch, capsys):
    fake = apify()
    monkeypatch.setattr(config, "APIFY_TOKEN", "")
    assert trends.collect_x_apify(now=NOW) == [] and fake.calls == []
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 0.01)
    assert trends.collect_x_apify(now=NOW) == [] and fake.calls == []
    assert "coupe-circuit budgétaire" in capsys.readouterr().out
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 5.0)
    apify(error=RuntimeError("quota"))
    assert trends.collect_x_apify(now=NOW) == []
    failed = apify(run={"status": "FAILED", "usageTotalUsd": 0.001})
    assert trends.collect_x_apify(now=NOW) == [] and len([c for c in failed.calls if "actor" in c]) == 2
    assert "statut FAILED" in capsys.readouterr().out


def test_tool_ideas_use_a_lower_like_threshold(apify):
    fake = apify()
    trends.collect_x_apify(now=NOW)
    runs = [c for c in fake.calls if "actor" in c]
    assert config.TRENDS_X_MIN_LIKES == 20
    assert "min_faves:20 " in runs[0]["run_input"]["searchTerms"][0]           # produits viraux
    assert all("min_faves:10 " in t for t in runs[1]["run_input"]["searchTerms"])  # idées d'outils
    tweet = {"id": "x:9", "source": "X", "points": 12, "comments": 0}
    assert trends.engaging({**tweet, "kind": "saas"}) and not trends.engaging({**tweet, "kind": "produit"})
    assert trends.engaging({**tweet, "points": 20, "kind": "produit"})
    assert not trends.engaging({**tweet, "points": 19, "kind": "produit"})


def test_x_items_of_an_aborted_run_are_kept(apify):
    apify(run={"status": "ABORTED", "defaultDatasetId": "ds", "usageTotalUsd": 0.03})
    assert [p["id"] for p in trends.collect_x_apify(now=NOW)][:1] == ["x:1860000000000000001"]
