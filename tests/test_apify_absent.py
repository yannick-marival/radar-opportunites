"""Sans token Apify: les sources Apify sont sautées, c'est écrit dans les logs, rien ne plante."""
import ai_qualifier
import config
import radar
import scrapers


def _spies(monkeypatch):
    calls = []
    for name in ("scrape_tiktok", "scrape_instagram", "scrape_x_apify", "scrape_x_duckduckgo"):
        def fake(*args, _name=name, **kwargs):
            calls.append(_name)
            return []
        monkeypatch.setattr(scrapers, name, fake)
    return calls


def test_no_apify_token_skips_apify_sources_and_says_so(monkeypatch, capsys):
    assert config.APIFY_TOKEN == ""  # conftest
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "tiktok", "instagram"})
    monkeypatch.setattr(config, "USE_APIFY_X", True)
    # toutes les requêtes de la rotation, y compris celles des hashtags Instagram
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", len(radar.build_query_list()))
    assert any(q["type"] == "instagram_hashtags" for q in radar.build_query_list())
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    calls = _spies(monkeypatch)

    radar.run_radar(dry_run=False)  # ne doit pas lever

    out = capsys.readouterr().out
    assert set(calls) == {"scrape_x_duckduckgo"}
    assert "Apify: aucun token" in out
    assert "tiktok, instagram, x (Apify, remplacé par DuckDuckGo)" in out
    assert "RAPPORT FINAL" in out


def test_default_x_only_run_without_apify(monkeypatch, capsys):
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    calls = _spies(monkeypatch)
    radar.run_radar(dry_run=False)
    out = capsys.readouterr().out
    assert set(calls) == {"scrape_x_duckduckgo"}
    assert "Apify: aucun token" in out


def test_apify_api_token_name_is_accepted(monkeypatch):
    import importlib
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.setenv("APIFY_API_TOKEN", "from-alias")
    reloaded = importlib.reload(config)
    try:
        assert reloaded.APIFY_TOKEN == "from-alias"
    finally:
        monkeypatch.delenv("APIFY_API_TOKEN")
        importlib.reload(config)
