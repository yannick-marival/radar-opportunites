"""ddgs: un appel par moteur valide, dans l'ordre configuré; passage vide rejoué;
un moteur ou une requête en échec ne fait pas tomber la collecte; Wikipédia exclu."""
import pytest
from ddgs.exceptions import DDGSException

import config
import database
import radar
import scrapers

TWEET = {"href": "https://x.com/a/status/1861234567890123456", "body": "best tool for invoices?"}
TWEET2 = {"href": "https://x.com/b/status/1861234567890123999", "body": "need a website built"}
ENGINES = ["yahoo", "duckduckgo", "brave", "startpage", "mojeek"]
NONE = DDGSException("No results found.")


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
        action = self.actions.pop(0) if self.actions else NONE
        if isinstance(action, Exception):
            raise action
        return list(action)


def _install(monkeypatch, actions):
    calls = []
    monkeypatch.setattr(scrapers, "DDGS", lambda: ScriptedDDGS(actions, calls))
    return calls


def test_defaults(monkeypatch):
    import importlib.util
    for var in ("DDG_BACKENDS", "DDG_EMPTY_RETRIES", "DDG_RETRY_PAUSE"):
        monkeypatch.delenv(var, raising=False)
    spec = importlib.util.spec_from_file_location("config_fresh", config.__file__)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)     # .env n'est pas relu (load_dotenv neutralisé)
    assert fresh.DDG_BACKENDS.split(",") == ENGINES
    assert (fresh.DDG_EMPTY_RETRIES, fresh.DDG_RETRY_PAUSE) == (2, 5)
    assert set(ENGINES) <= scrapers.DDG_VALID_ENGINES


def test_one_valid_engine_per_call_in_configured_order(monkeypatch):
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    assert [c["backend"] for c in calls] == ENGINES


def test_unknown_engine_names_are_skipped_never_auto(monkeypatch, capsys):
    """google, bing, yandex n'existent pas en ddgs 9.16: ddgs les sautait en
    silence, et sans nom valide passait en « auto » (Wikipédia d'abord)."""
    monkeypatch.setattr(config, "DDG_BACKENDS", "google,yahoo,bing,wikipedia,yandex")
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("q")
    assert [c["backend"] for c in calls] == ["yahoo"]
    assert "ignoré(s): google, bing, wikipedia, yandex" in capsys.readouterr().out


def test_no_valid_engine_falls_back_to_yahoo(monkeypatch):
    monkeypatch.setattr(config, "DDG_BACKENDS", "google,auto")
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("q")
    assert [c["backend"] for c in calls] == ["yahoo"]


def test_fast_failing_engine_does_not_lose_the_others(monkeypatch, capsys):
    """Ancien bug: ddgs rendait la main au premier moteur en erreur et perdait
    les résultats des autres -> 0 résultat intermittent."""
    _install(monkeypatch, [DDGSException("DNSError"), [TWEET]])
    posts = scrapers.scrape_x_duckduckgo("best tool for")
    assert [p["id"] for p in posts] == ["x:1861234567890123456"]
    assert "moteur en échec (ignoré): yahoo: DDGSException: DNSError" in capsys.readouterr().out


def test_results_of_all_engines_are_merged_and_deduplicated(monkeypatch):
    _install(monkeypatch, [[TWEET], [TWEET, TWEET2], [], [TWEET2]])
    posts = scrapers.scrape_x_duckduckgo("need a website built")
    assert [p["id"] for p in posts] == ["x:1861234567890123456", "x:1861234567890123999"]


def test_stops_once_thirty_results_collected(monkeypatch):
    many = [{"href": f"https://x.com/u/status/{1861234567890000000 + i}", "body": "b"} for i in range(30)]
    calls = _install(monkeypatch, [many, [TWEET2]])
    assert len(scrapers.scrape_x_duckduckgo("q")) == 30
    assert len(calls) == 1


def test_empty_pass_is_retried_after_a_pause(monkeypatch, capsys):
    """Yahoo répond environ 1 fois sur 3: un passage vide est rejoué."""
    monkeypatch.setattr(config, "DDG_RETRY_PAUSE", 5)
    pauses = []
    monkeypatch.setattr(scrapers.time, "sleep", pauses.append)
    calls = _install(monkeypatch, [NONE] * 5 + [[TWEET]])
    posts = scrapers.scrape_x_duckduckgo("too expensive")
    assert len(posts) == 1
    assert len(calls) == 10            # 2 passages complets de 5 moteurs
    assert pauses == [5]
    out = capsys.readouterr().out
    assert "0 résultat, nouvel essai 1/2 dans 5 s" in out
    assert "1 résultat(s) au nouvel essai 1/2" in out


def test_all_engines_in_error_is_retried(monkeypatch, capsys):
    calls = _install(monkeypatch, [DDGSException("boom")] * 5 + [[TWEET]])
    assert len(scrapers.scrape_x_duckduckgo("best tool for")) == 1
    assert len(calls) == 10
    assert "tous les moteurs en échec, nouvel essai 1/2" in capsys.readouterr().out


def test_empty_three_times_is_abandoned_with_clear_log(monkeypatch, capsys):
    calls = _install(monkeypatch, [NONE] * 15 + [[TWEET]])
    assert scrapers.scrape_x_duckduckgo("need a website built") == []
    assert len(calls) == 15            # 1 passage + 2 nouveaux essais
    out = capsys.readouterr().out
    assert "0 résultat après 2 nouvel(s) essai(s), requête abandonnée" in out
    assert "moteur en échec" not in out


def test_one_failing_query_does_not_stop_the_others(monkeypatch):
    _install(monkeypatch, [DDGSException("x")] * 15 + [[TWEET]])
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
    """Un index 40 enregistré avec une ancienne liste plus longue (ex. 45 requêtes)."""
    import ai_qualifier
    database.init_database()
    database.set_state("rotation_index", "40")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    played = []
    monkeypatch.setattr(radar, "collect_queries", lambda qs: played.extend(q["keyword"] for q in qs) or [])
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    radar.run_radar(dry_run=False)
    keywords = [q["keyword"] for q in radar.build_query_list()]
    assert len(keywords) == 33
    assert "2 requêtes sur 33 (index: 7)" in capsys.readouterr().out
    assert played == keywords[7:9]
    assert database.get_state("rotation_index") == "9"


def test_thirty_results_over_seven_days(monkeypatch):
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    assert calls[0]["max_results"] == 30
    assert calls[0]["timelimit"] == "w"
