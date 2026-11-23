"""ddgs: un appel par moteur, dans l'ordre configuré; un moteur ou une requête en échec
ne fait pas tomber la collecte; Wikipédia exclu."""
import pytest
from ddgs.exceptions import DDGSException

import config
import database
import radar
import scrapers

TWEET = {"href": "https://x.com/a/status/1861234567890123456", "body": "best tool for invoices?"}
TWEET2 = {"href": "https://x.com/b/status/1861234567890123999", "body": "need a website built"}
ENGINES = ["google", "yahoo", "yandex", "bing"]


class ScriptedDDGS:
    """Chaque appel à text() consomme une action: une liste de résultats ou une exception.
    Actions épuisées = aucun résultat."""
    def __init__(self, actions, calls):
        self.actions, self.calls = actions, calls

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        self.calls.append(kwargs)
        action = self.actions.pop(0) if self.actions else DDGSException("No results found.")
        if isinstance(action, Exception):
            raise action
        return list(action)


def _install(monkeypatch, actions):
    calls = []
    monkeypatch.setattr(scrapers, "DDGS", lambda: ScriptedDDGS(actions, calls))
    return calls


def test_one_engine_per_call_in_configured_order_without_wikipedia(monkeypatch):
    assert config.DDG_BACKENDS.split(",") == ENGINES
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    assert [c["backend"] for c in calls] == ENGINES
    assert "wikipedia" not in config.DDG_BACKENDS and "auto" not in config.DDG_BACKENDS


def test_fast_failing_engine_does_not_lose_the_others(monkeypatch, capsys):
    """Ancien bug: ddgs rendait la main au premier moteur en erreur et perdait
    les résultats de Google/Yahoo -> 0 résultat intermittent."""
    _install(monkeypatch, [DDGSException("DNSError"), [TWEET]])
    posts = scrapers.scrape_x_duckduckgo("best tool for")
    assert [p["id"] for p in posts] == ["x:1861234567890123456"]
    assert "moteur en échec (ignoré): google: DDGSException: DNSError" in capsys.readouterr().out


def test_results_of_all_engines_are_merged_and_deduplicated(monkeypatch):
    _install(monkeypatch, [[TWEET], [TWEET, TWEET2], [], [TWEET2]])
    posts = scrapers.scrape_x_duckduckgo("need a website built")
    assert [p["id"] for p in posts] == ["x:1861234567890123456", "x:1861234567890123999"]


def test_stops_once_thirty_results_collected(monkeypatch):
    many = [{"href": f"https://x.com/u/status/{1861234567890000000 + i}", "body": "b"} for i in range(30)]
    calls = _install(monkeypatch, [many, [TWEET2]])
    assert len(scrapers.scrape_x_duckduckgo("q")) == 30
    assert len(calls) == 1


def test_all_engines_in_error_gets_one_retry_then_succeeds(monkeypatch, capsys):
    calls = _install(monkeypatch, [DDGSException("boom")] * 4 + [[TWEET]])
    posts = scrapers.scrape_x_duckduckgo("best tool for")
    assert len(posts) == 1
    assert len(calls) == 8
    assert "nouvel essai unique" in capsys.readouterr().out


def test_all_engines_in_error_twice_is_abandoned_with_clear_log(monkeypatch, capsys):
    calls = _install(monkeypatch, [DDGSException("boom")] * 8 + [[TWEET]])
    assert scrapers.scrape_x_duckduckgo("best tool for") == []
    assert len(calls) == 8
    assert "requête abandonnée après un nouvel essai" in capsys.readouterr().out


def test_no_results_is_not_retried(monkeypatch, capsys):
    calls = _install(monkeypatch, [DDGSException("No results found.")] * 4 + [[TWEET]])
    assert scrapers.scrape_x_duckduckgo("best tool for") == []
    assert len(calls) == 4
    assert "moteur en échec" not in capsys.readouterr().out


def test_one_failing_query_does_not_stop_the_others(monkeypatch):
    _install(monkeypatch, [DDGSException("x")] * 8 + [[TWEET]])
    queries = radar.build_query_list()[:2]
    posts = radar.collect_queries(queries)
    assert [p["id"] for p in posts] == ["x:1861234567890123456"]


@pytest.mark.parametrize("keyword", ["too expensive", "looking for a video editor", "need a website built"])
def test_query_is_site_x_without_quotes(monkeypatch, keyword):
    seen = []
    monkeypatch.setattr(scrapers, "_ddg_text", lambda q: seen.append(q) or [])
    scrapers.scrape_x_duckduckgo(keyword)
    assert seen == [f"site:x.com {keyword}"]


def test_rotation_index_from_older_longer_list_is_normalised(monkeypatch, capsys):
    """Un index 30 enregistré avec une ancienne liste plus longue (ex. 35 requêtes)."""
    import ai_qualifier
    database.init_database()
    database.set_state("rotation_index", "30")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    played = []
    monkeypatch.setattr(radar, "collect_queries", lambda qs: played.extend(q["keyword"] for q in qs) or [])
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    radar.run_radar(dry_run=False)
    keywords = [q["keyword"] for q in radar.build_query_list()]
    assert len(keywords) == 26
    assert "2 requêtes sur 26 (index: 4)" in capsys.readouterr().out
    assert played == keywords[4:6]
    assert database.get_state("rotation_index") == "6"


def test_thirty_results_over_seven_days(monkeypatch):
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    assert calls[0]["max_results"] == 30
    assert calls[0]["timelimit"] == "w"
