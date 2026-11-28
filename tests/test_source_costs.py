"""Décompte par source du bilan du dimanche: coût par source (table source_costs) et
fiches de --trends et --ecommerce. Base temporaire (conftest), aucun appel réseau réel."""
import pytest

import budget
import config
import database
import ecommerce
import scrapers
import trends
import weekly_report
from test_reddit_hn_scrapers import FakeApify


def _source_rows():
    with database.get_db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT mode, source, apify_cost_usd, llm_cost_usd FROM source_costs ORDER BY source").fetchall()]


def _trend(external_id, source, score, age="-1 days", notified=False):
    with database.get_db() as conn:
        conn.execute("""INSERT INTO trends (external_id, created_at, source, community, kind, url, title, points,
                        comments, score, opportunity_type, name, keyword, keyword_fr, demand_signal, risks,
                        arbitrage, suggest_counts, notified_at)
                        VALUES (?, datetime('now', ?), ?, 'c', 'produit', 'https://x', 't', 1, 1, ?, 'Affiliation Rapide',
                        'n', 'k', 'k', 'd', 'r', 'a', '{}', ?)""",
                     (external_id, age, source, score, "2026-11-28 08:00:00" if notified else None))
        conn.commit()


def _ecom(external_id, score, notified=False):
    with database.get_db() as conn:
        conn.execute("""INSERT INTO ecommerce_products (external_id, created_at, platform, url, caption, buy_signals,
                        score, product_name, demand_proof, margin_potential, marketing_angle, search_keywords,
                        video_hook, risks, notified_at) VALUES (?, datetime('now', '-1 days'), 'TikTok', 'https://t',
                        'c', 1, ?, 'p', 'd', 'm', 'a', '[]', 'h', 'r', ?)""",
                     (external_id, score, "2026-11-28 08:00:00" if notified else None))
        conn.commit()


def _cost(source, apify=0.0, llm=0.0, age="-1 days"):
    with database.get_db() as conn:
        database._ensure_source_costs(conn)
        conn.execute("INSERT INTO source_costs (timestamp, mode, source, apify_cost_usd, llm_cost_usd) "
                     "VALUES (datetime('now', ?), 'trends', ?, ?, ?)", (age, source, apify, llm))
        conn.commit()


# --- Comptabilité par source ---------------------------------------------------------

def test_record_run_splits_the_pass_cost_by_source():
    database.init_database()
    budget.add_apify_cost({"usageTotalUsd": 0.12}, 0.15, "Reddit (Apify)", source="Reddit")
    budget.add_apify_cost({"usageTotalUsd": 0.02}, 0.03, "X (Apify)", source="X")
    budget.add_apify_cost({"usageTotalUsd": 0.01}, None, "autre")          # sans source
    budget.add_source_llm("Reddit", 0.004)
    budget.add_source_llm("Hacker News", 0.002)
    budget.add_source_llm("X", 0.0)                                        # rien: pas de ligne
    budget.record_run("trends", 0.007, 5, 1)
    assert _source_rows() == [
        {"mode": "trends", "source": "Hacker News", "apify_cost_usd": 0.0, "llm_cost_usd": 0.002},
        {"mode": "trends", "source": "Reddit", "apify_cost_usd": 0.12, "llm_cost_usd": 0.004},
        {"mode": "trends", "source": "X", "apify_cost_usd": 0.02, "llm_cost_usd": 0.0},
        {"mode": "trends", "source": "non attribué", "apify_cost_usd": pytest.approx(0.01),
         "llm_cost_usd": pytest.approx(0.001)}]
    assert budget.SESSION_SOURCES == {} and budget.SESSION["apify_usd"] == 0.0


def test_ecommerce_cost_goes_to_tiktok():
    database.init_database()
    budget.add_apify_cost({"usageTotalUsd": 0.3}, 0.5, "TikTok (Apify)")
    budget.record_run("ecommerce", 0.02, 3, 1, default_source="TikTok")
    assert _source_rows() == [{"mode": "ecommerce", "source": "TikTok", "apify_cost_usd": 0.3, "llm_cost_usd": 0.02}]


def test_trends_pass_attributes_llm_cost_to_each_post_source(monkeypatch):
    database.init_database()
    posts = [{"id": "reddit:a", "source": "Reddit"}, {"id": "hn:1", "source": "Hacker News"},
             {"id": "reddit:b", "source": "Reddit"}]
    spent = {"reddit:a": 0.003, "hn:1": 0.001, "reddit:b": 0.002}

    class Client:
        total_cost = 0.0

        def qualify_trend(self, text, kind):
            return None                          # échec: coût compté quand même

    client = Client()
    monkeypatch.setattr(trends, "collect_all", lambda: posts)
    monkeypatch.setattr(trends, "prefilter", lambda p, info=None: (info.update(kept=len(p)), p)[1])
    monkeypatch.setattr(trends, "llm_text", lambda post: post["id"])
    monkeypatch.setattr(trends, "notify_trends", lambda dry_run=False: 0)
    monkeypatch.setattr(trends.time, "sleep", lambda s: None)
    monkeypatch.setattr(trends.price_probe, "lookup", lambda title: [])

    def qualify(text, kind):
        client.total_cost += spent[text]
        return None
    client.qualify_trend = qualify
    for post in posts:
        post.update(kind="saas", title="t")
    trends._trends_pass(client, {"collected": 0, "candidates": 0, "analysed": 0, "stored": 0, "notified": 0}, False)
    assert budget.SESSION_SOURCES == {"Reddit": {"apify": 0.0, "llm": pytest.approx(0.005)},
                                      "Hacker News": {"apify": 0.0, "llm": pytest.approx(0.001)}}


def test_reddit_and_x_apify_runs_are_attributed_to_their_source(monkeypatch):
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 5.0)
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["BuyItForLife"])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", [])
    monkeypatch.setattr(config, "TRENDS_X_PRODUCT_QUERIES", ["where can I buy"])
    monkeypatch.setattr(config, "TRENDS_X_SAAS_QUERIES", [])
    monkeypatch.setattr(scrapers, "ApifyClient", FakeApify(items=[], run={"status": "SUCCEEDED",
                                                                         "defaultDatasetId": "ds", "usageTotalUsd": 0.07}))
    trends.collect_reddit_apify()
    trends.collect_x_apify()
    assert budget.SESSION_SOURCES == {"Reddit": {"apify": 0.07, "llm": 0.0}, "X": {"apify": 0.07, "llm": 0.0}}


def test_ecommerce_pass_records_its_cost_under_tiktok(monkeypatch):
    class Client:
        total_cost = 0.03

    monkeypatch.setattr(ecommerce, "LLMClient", Client)
    monkeypatch.setattr(ecommerce, "_ecommerce_pass", lambda client, stats, dry_run: stats)
    ecommerce.run_ecommerce()
    assert _source_rows() == [{"mode": "ecommerce", "source": "TikTok", "apify_cost_usd": 0.0, "llm_cost_usd": 0.03}]


# --- Bilan du dimanche -------------------------------------------------------------------

def test_weekly_report_counts_and_costs_by_source(monkeypatch):
    monkeypatch.setattr(config, "WEEKLY_REPORT_MIN_SCORE", 7)
    database.init_database()
    _trend("reddit:1", "Reddit", 8, notified=True)
    _trend("reddit:2", "Reddit", 2)
    _trend("reddit:3", "Reddit", 9, age="-9 days")                         # hors période
    _trend("x:1", "X", 3)
    _trend("hn:1", "Hacker News", 7, notified=True)
    _ecom("t1", 8, notified=True)
    _ecom("t2", 7)
    _cost("Reddit", apify=0.5, llm=0.01)
    _cost("Reddit", apify=9.0, age="-9 days")                              # hors période
    _cost("X", apify=0.05)
    _cost("TikTok", apify=0.4, llm=0.02)
    with database.get_db() as conn:
        data = weekly_report.collect(conn)
    assert data["sources"] == [
        {"source": "Reddit", "stored": 2, "hits": 1, "sent": 1, "cost": pytest.approx(0.51),
         "cost_per_hit": pytest.approx(0.51)},
        {"source": "TikTok", "stored": 2, "hits": 2, "sent": 1, "cost": pytest.approx(0.42),
         "cost_per_hit": pytest.approx(0.21)},
        {"source": "X", "stored": 1, "hits": 0, "sent": 0, "cost": pytest.approx(0.05), "cost_per_hit": None},
        {"source": "Hacker News", "stored": 1, "hits": 1, "sent": 1, "cost": 0.0, "cost_per_hit": 0.0}]
    text = weekly_report.format_report(data)
    assert "🔎 <b>Par source</b> (stockés, ≥ 7/10, fiches envoyées, coût)" in text
    assert "• Reddit: 2 stocké(s), 1 ≥ 7/10, 1 fiche(s), 0.5100 $, 0.5100 $ par ≥ 7/10" in text
    assert "• X: 1 stocké(s), 0 ≥ 7/10, 0 fiche(s), 0.0500 $, rien ≥ 7/10 pour ce coût" in text
    assert "• Hacker News: 1 stocké(s), 1 ≥ 7/10, 1 fiche(s), 0.0000 $, 0.0000 $ par ≥ 7/10" in text
    assert text.index("Par source") < text.index("Top 3")


def test_weekly_report_without_source_costs_table(monkeypatch):
    database.init_database()
    with database.get_db() as conn:
        conn.execute("DROP TABLE IF EXISTS source_costs")
        conn.commit()
        _ecom("t1", 8)
        data = weekly_report.collect(conn)
    assert data["sources"] == [{"source": "TikTok", "stored": 1, "hits": 1, "sent": 0, "cost": 0.0,
                                "cost_per_hit": 0.0}]
    assert "Par source" not in weekly_report.format_report({**data, "sources": []})
