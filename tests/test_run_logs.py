"""Logs de chaque passage: nombre de résultats DuckDuckGo et âge du tweet le plus récent."""
from datetime import datetime, timedelta, timezone

import ai_qualifier
import config
import radar
import scrapers

EPOCH_MS = 1288834974657


def snowflake_for(when: datetime) -> int:
    return (int(when.timestamp() * 1000) - EPOCH_MS) << 22


def test_tweet_datetime_decodes_snowflake():
    when = datetime(2026, 11, 22, 21, 30, tzinfo=timezone.utc)
    assert scrapers.tweet_datetime(f"x:{snowflake_for(when)}") == when
    assert scrapers.tweet_datetime("x:123") is None
    assert scrapers.tweet_datetime("tiktok:1") is None


def test_format_age():
    now = datetime(2026, 11, 23, 6, 0, tzinfo=timezone.utc)
    assert scrapers.format_age(now - timedelta(hours=3, minutes=5), now) == \
        "il y a 3 h 05 min (2026-11-23 02:55 UTC)"
    assert scrapers.format_age(now - timedelta(days=2, hours=1), now).startswith("il y a 2 j 1 h")
    assert scrapers.format_age(None) == "aucun tweet"


class FakeDDGS:
    def __init__(self, results):
        self.results = results

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return list(self.results)


def test_run_report_logs_ddg_count_and_newest_tweet_age(monkeypatch, capsys):
    now = datetime.now(timezone.utc)
    newest = now - timedelta(hours=2, minutes=10)
    older = now - timedelta(hours=20)
    results = [
        {"href": f"https://x.com/a/status/{snowflake_for(older)}", "body": "alternative to Notion?"},
        {"href": f"https://x.com/b/status/{snowflake_for(newest)}", "body": "best tool for invoices?"},
        {"href": "https://x.com/c", "body": "profil"},
    ]
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS(results))
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])

    radar.run_radar(dry_run=False)

    out = capsys.readouterr().out
    assert "Résultats DuckDuckGo: 6 (sur 2 requête(s))" in out
    assert f"Tweet le plus récent: il y a 2 h 10 min ({newest.strftime('%Y-%m-%d %H:%M')} UTC)" in out
    # et par requête
    assert out.count("X (DuckDuckGo): 3 résultats, 2 tweets retenus") == 2
