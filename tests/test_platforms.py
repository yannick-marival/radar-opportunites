"""Plateformes: X, Reddit et Hacker News par défaut; TikTok et Instagram désactivés, code conservé."""
import config
import radar
import scrapers


def _spy(monkeypatch, name, calls):
    def fake(*args, **kwargs):
        calls.append(name)
        return []
    monkeypatch.setattr(scrapers, name, fake)


def _install_spies(monkeypatch):
    calls = []
    for name in ("scrape_tiktok", "scrape_instagram", "scrape_x_duckduckgo", "scrape_x_apify"):
        _spy(monkeypatch, name, calls)
    return calls


def test_default_platforms_are_x_reddit_hn():
    assert config.parse_platforms(None) == {"x", "reddit", "hn"}
    assert config.parse_platforms("") == {"x", "reddit", "hn"}
    assert config.parse_platforms(" X, Reddit ") == {"x", "reddit"}
    assert not {"tiktok", "instagram"} & config.parse_platforms(None)


def test_x_only_never_calls_tiktok_or_instagram(monkeypatch):
    calls = _install_spies(monkeypatch)
    queries = radar.build_query_list()
    assert queries and all(q["type"] == "keyword" for q in queries)
    radar.collect_queries(queries)
    scrapers.collect_all_platforms("niche", {"keywords": ["a", "b"], "instagram_hashtags": ["h"]})
    assert "scrape_tiktok" not in calls
    assert "scrape_instagram" not in calls
    assert "scrape_x_duckduckgo" in calls


def test_reenabling_platforms_uses_kept_code(monkeypatch):
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "tiktok", "instagram"})
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    calls = _install_spies(monkeypatch)
    radar.collect_queries(radar.build_query_list())
    assert {"scrape_tiktok", "scrape_instagram", "scrape_x_duckduckgo"} <= set(calls)
