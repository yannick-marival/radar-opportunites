"""Table des posts déjà vus, y compris les rejetés."""
import sqlite3

import ai_qualifier
import database
from llm_client import LLMClient

QUALIFIED = {
    "is_opportunity": True, "score": 6, "niche": "n", "monetization_type": "Recommandation d'outil",
    "estimated_value": "?", "summary": "s", "suggested_reply": "r", "dm_closing_script": "d",
}
TEXT = "Any good alternative to Notion for a small team?"


def _counting_client(monkeypatch, filter_answer, qualify_answer=None):
    calls = {"filter": 0, "qualify": 0}

    def fake_filter(self, text):
        calls["filter"] += 1
        return filter_answer

    def fake_qualify(self, text, platform, niche):
        calls["qualify"] += 1
        return dict(qualify_answer) if qualify_answer else None

    monkeypatch.setattr(LLMClient, "filter", fake_filter)
    monkeypatch.setattr(LLMClient, "qualify", fake_qualify)
    return calls


def test_seen_posts_table_exists(isolated):
    database.init_database()
    with sqlite3.connect(isolated) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(seen_posts)")]
    assert cols == ["external_id", "verdict", "first_seen", "reason"]


def test_rejected_post_is_not_requalified(monkeypatch):
    database.init_database()
    calls = _counting_client(monkeypatch, filter_answer=False)
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:1") is None
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:1") is None
    assert calls["filter"] == 1
    assert database.is_seen("x:1")


def test_low_score_post_is_marked_seen(monkeypatch):
    database.init_database()
    calls = _counting_client(monkeypatch, True, {**QUALIFIED, "score": 3})
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:2")
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:2")
    assert calls["qualify"] == 1


def test_qualified_post_is_marked_seen(monkeypatch):
    database.init_database()
    _counting_client(monkeypatch, True, QUALIFIED)
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:3")
    assert database.is_seen("x:3")


def test_api_error_is_not_marked_seen_and_is_retried(monkeypatch):
    database.init_database()
    calls = _counting_client(monkeypatch, filter_answer=None)  # None = erreur (fail closed)
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:4")
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:4")
    assert calls["filter"] == 2
    assert not database.is_seen("x:4")
