"""Repli payant --trends: Reddit via l'Actor Apify quand les identifiants OAuth manquent."""
from datetime import datetime, timezone

import pytest

import budget
import config
import database
import scrapers
import trends
from test_reddit_hn_scrapers import FakeApify

ITEMS = [
    {"type": "post", "id": "1abc23", "subreddit": "BuyItForLife", "title": "Skillet that lasts",
     "selfText": "Twenty years later", "score": 812, "numComments": 40, "author": "jane_doe",
     "createdAt": "2026-11-28T06:00:00.000Z", "permalink": "/r/BuyItForLife/comments/1abc23/skillet/?utm=x"},
    {"type": "post", "id": "t3_2def45", "subreddit": "SomebodyMakeThis", "title": "App idea",
     "selfText": "[removed]", "score": 55, "numComments": 3, "createdAt": "2026-11-28T07:00:00Z",
     "url": "https://www.reddit.com/r/SomebodyMakeThis/comments/2def45/app/"},
    {"type": "post", "id": "3pin00", "subreddit": "BuyItForLife", "isStickied": True, "score": 5,
     "createdAt": "2026-11-28T07:00:00Z"},
    {"type": "post", "id": "4nsfw0", "subreddit": "BuyItForLife", "isNSFW": True, "score": 5,
     "createdAt": "2026-11-28T07:00:00Z"},
    {"type": "comment", "id": "5com00", "subreddit": "BuyItForLife", "createdAt": "2026-11-28T07:00:00Z"},
    {"type": "post", "id": "6other", "subreddit": "pics", "score": 9000, "createdAt": "2026-11-28T07:00:00Z"},
    {"type": "post", "id": "7nodat", "subreddit": "BuyItForLife", "score": 9},
    {"type": "post", "id": "1abc23", "subreddit": "BuyItForLife", "score": 812,
     "createdAt": "2026-11-28T06:00:00Z"},
]


@pytest.fixture
def apify(monkeypatch):
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    monkeypatch.setattr(config, "TRENDS_REDDIT_VIA_APIFY", True)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["BuyItForLife"])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", ["SomebodyMakeThis", "buyitforlife"])
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 5.0)
    budget.reset_session()

    def install(**kwargs):
        kwargs.setdefault("run", {"status": "SUCCEEDED", "defaultDatasetId": "ds", "usageTotalUsd": 0.09})
        fake = FakeApify(items=ITEMS, **kwargs)
        monkeypatch.setattr(scrapers, "ApifyClient", fake)
        return fake
    return install


def test_one_capped_hot_run_and_normalised_posts(apify, capsys):
    fake = apify()
    posts = trends.collect_reddit()
    call = fake.calls[0]
    assert len([c for c in fake.calls if "actor" in c]) == 1 and call["actor"] == config.APIFY_REDDIT_ACTOR_ID
    assert call["run_input"] == {"urls": [{"url": "https://www.reddit.com/r/BuyItForLife/"},
                                          {"url": "https://www.reddit.com/r/SomebodyMakeThis/"}],
                                 "sort": "hot", "maxPostsPerSource": 15, "includeComments": False}
    assert call["max_items"] == 30 and float(call["max_total_charge_usd"]) == 0.15
    assert fake.tokens == ["apify-test-token"]
    assert [p["id"] for p in posts] == ["reddit:1abc23", "reddit:2def45"]
    first, second = posts
    assert first == {"id": "reddit:1abc23", "source": "Reddit", "community": "r/BuyItForLife", "kind": "produit",
                     "url": "https://www.reddit.com/r/BuyItForLife/comments/1abc23/skillet/",
                     "title": "Skillet that lasts", "text": "Twenty years later", "points": 812, "comments": 40,
                     "created": datetime(2026, 11, 28, 6, 0, tzinfo=timezone.utc)}
    assert second["kind"] == "saas" and second["text"] == "" and second["points"] == 55
    assert "jane_doe" not in repr(posts)
    assert budget.SESSION["apify_usd"] == 0.09
    assert "2 post(s) sur 8 élément(s), coût 0.0900 $" in capsys.readouterr().out


def test_off_by_default_or_with_oauth_credentials(apify, monkeypatch):
    fake = apify()
    monkeypatch.setattr(config, "TRENDS_REDDIT_VIA_APIFY", False)
    assert trends.collect_reddit() == [] and fake.calls == []
    monkeypatch.setattr(config, "TRENDS_REDDIT_VIA_APIFY", True)
    monkeypatch.setattr(config, "REDDIT_CLIENT_ID", "id")
    monkeypatch.setattr(config, "REDDIT_CLIENT_SECRET", "secret")
    monkeypatch.setattr(trends, "reddit_token", lambda: None)   # OAuth prioritaire
    assert trends.collect_reddit() == [] and fake.calls == []


def test_no_token_budget_or_failure_skips_reddit(apify, monkeypatch, capsys):
    fake = apify()
    monkeypatch.setattr(config, "APIFY_TOKEN", "")
    assert trends.collect_reddit() == [] and fake.calls == []
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 0.1)
    assert trends.collect_reddit() == [] and fake.calls == []
    assert "coupe-circuit budgétaire" in capsys.readouterr().out
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 5.0)
    assert apify(error=RuntimeError("quota")).calls == [] and trends.collect_reddit() == []
    failed = apify(run={"status": "FAILED", "usageTotalUsd": 0.02})
    assert trends.collect_reddit() == [] and budget.SESSION["apify_usd"] == 0.02   # coût compté quand même
    assert "statut FAILED" in capsys.readouterr().out and len(failed.calls) == 1


def test_apify_posts_go_through_the_reddit_prefilter(apify):
    database.init_database()
    apify()
    posts = trends.collect_reddit()
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    kept = trends.prefilter(posts, now=now)
    assert [p["id"] for p in kept] == ["reddit:1abc23", "reddit:2def45"]   # score >= 40


@pytest.mark.parametrize("status", ["ABORTED", "TIMED-OUT"])
def test_items_of_a_run_stopped_by_the_charge_cap_are_kept(apify, capsys, status):
    apify(run={"status": status, "defaultDatasetId": "ds", "usageTotalUsd": 0.15})
    posts = trends.collect_reddit()
    assert [p["id"] for p in posts] == ["reddit:1abc23", "reddit:2def45"]   # déjà facturés: gardés
    assert budget.SESSION["apify_usd"] == 0.15
    assert f"run arrêté ({status}, plafond de facturation ou délai)" in capsys.readouterr().out
