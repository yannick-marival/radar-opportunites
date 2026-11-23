"""ddgs: Wikipédia exclu, un moteur ou une requête en échec ne fait pas tomber la collecte."""
import logging

import config
import database
import radar
import scrapers

TWEET = {"href": "https://x.com/a/status/1861234567890123456", "body": "best tool for invoices?"}


class ScriptedDDGS:
    """Chaque appel à text() consomme une action: une liste de résultats ou une exception."""
    def __init__(self, actions, calls):
        self.actions, self.calls = actions, calls

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        self.calls.append(kwargs)
        action = self.actions.pop(0)
        if isinstance(action, Exception):
            raise action
        if action == "engine_error_then_results":
            logging.getLogger("ddgs.ddgs").info(
                "Error in engine %s: %r", "wikipedia", Exception("DNSError wt.wikipedia.org"))
            return [TWEET]
        return list(action)


def _install(monkeypatch, actions):
    calls = []
    monkeypatch.setattr(scrapers, "DDGS", lambda: ScriptedDDGS(actions, calls))
    return calls


def test_wikipedia_excluded_from_backends(monkeypatch):
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    backends = calls[0]["backend"].split(",")
    assert "wikipedia" not in backends
    assert "auto" not in backends and "all" not in backends
    assert {"duckduckgo", "bing"} <= set(backends)


def test_failed_engine_is_logged_and_query_keeps_results(monkeypatch, capsys):
    _install(monkeypatch, ["engine_error_then_results"])
    posts = scrapers.scrape_x_duckduckgo("best tool for")
    assert [p["id"] for p in posts] == ["x:1861234567890123456"]
    assert "moteur en échec (ignoré)" in capsys.readouterr().out


def test_query_error_gets_one_retry_then_succeeds(monkeypatch, capsys):
    from ddgs.exceptions import DDGSException
    calls = _install(monkeypatch, [DDGSException("DNSError wt.wikipedia.org"), [TWEET]])
    posts = scrapers.scrape_x_duckduckgo("best tool for")
    assert len(calls) == 2
    assert len(posts) == 1
    assert "nouvel essai unique" in capsys.readouterr().out


def test_query_error_twice_is_abandoned_with_clear_log(monkeypatch, capsys):
    from ddgs.exceptions import DDGSException
    calls = _install(monkeypatch, [DDGSException("boom"), DDGSException("boom"), [TWEET]])
    assert scrapers.scrape_x_duckduckgo("best tool for") == []
    assert len(calls) == 2
    assert "requête abandonnée après un nouvel essai" in capsys.readouterr().out


def test_no_results_is_not_retried(monkeypatch):
    from ddgs.exceptions import DDGSException
    calls = _install(monkeypatch, [DDGSException("No results found."), [TWEET]])
    assert scrapers.scrape_x_duckduckgo("best tool for") == []
    assert len(calls) == 1


def test_one_failing_query_does_not_stop_the_others(monkeypatch):
    from ddgs.exceptions import DDGSException
    _install(monkeypatch, [DDGSException("x"), DDGSException("x"), [TWEET]])
    queries = radar.build_query_list()[:2]
    posts = radar.collect_queries(queries)
    assert [p["id"] for p in posts] == ["x:1861234567890123456"]


def test_rotation_index_from_older_longer_list_is_normalised(monkeypatch, capsys):
    """Un index 25 enregistré avec une ancienne liste plus longue (ex. 35 requêtes)."""
    import ai_qualifier
    database.init_database()
    database.set_state("rotation_index", "25")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    played = []
    monkeypatch.setattr(radar, "collect_queries", lambda qs: played.extend(q["keyword"] for q in qs) or [])
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    radar.run_radar(dry_run=False)
    keywords = [q["keyword"] for q in radar.build_query_list()]
    assert len(keywords) == 20
    assert "2 requêtes sur 20 (index: 5)" in capsys.readouterr().out
    assert played == keywords[5:7]
    assert database.get_state("rotation_index") == "7"


def test_thirty_results_over_seven_days(monkeypatch):
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    assert calls[0]["max_results"] == 30
    assert calls[0]["timelimit"] == "w"
