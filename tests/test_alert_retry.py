"""Renvoi des alertes ratées: au plus 3 renvois sur les passages suivants, puis abandon dans les logs."""
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import radar

OPP = {
    "score": 9, "monetization_type": "Recommandation d'outil", "estimated_value": "?",
    "summary": "s", "suggested_reply": "r", "dm_closing_script": "d",
    "is_opportunity": True, "niche": "n", "audit_score": 9, "confidence": "high",
}
POST = {"id": "x:1", "platform": "X", "text": "alternative to Notion?", "author": "a",
        "url": "https://x.com/a/status/1"}


class Telegram:
    """Faux Telegram: répond selon la liste `answers` (True = ok), compte les envois."""
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def post(self, *args, **kwargs):
        self.calls += 1
        ok = self.answers.pop(0) if self.answers else False
        body = {"ok": True} if ok else {"ok": False, "description": "Bad Gateway"}
        return SimpleNamespace(status_code=200 if ok else 502, json=lambda: body)


@pytest.fixture
def runs(monkeypatch):
    """Premier passage: un post nouveau. Passages suivants: rien de nouveau."""
    state = {"run": 0}
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)

    def collect(queries):
        state["run"] += 1
        return [dict(POST)] if state["run"] == 1 else []

    monkeypatch.setattr(radar, "collect_queries", collect)
    monkeypatch.setattr(ai_qualifier, "process_posts_batch",
                        lambda posts, niche_name, dry_run=False: [{**p, **OPP} for p in posts])

    def run_once():
        radar.run_radar(dry_run=False)
    return run_once


def _row(db):
    with sqlite3.connect(db) as conn:
        return conn.execute("SELECT notified, notify_attempts FROM opportunities").fetchone()


def test_failed_alert_is_retried_3_times_then_abandoned(monkeypatch, runs, isolated, capsys):
    telegram = Telegram([False] * 10)
    monkeypatch.setattr(requests, "post", telegram.post)

    runs()                        # envoi initial en échec
    assert telegram.calls == 1 and _row(isolated) == (0, 1)
    for expected in (2, 3, 4):    # renvois 1/3, 2/3, 3/3
        runs()
        assert telegram.calls == expected
    assert _row(isolated) == (-1, 4)
    assert "Alerte #1 abandonnée: 4 tentatives en échec (envoi initial + 3 renvois)" in capsys.readouterr().out

    runs()                        # plus aucun renvoi
    runs()
    assert telegram.calls == 4


def test_retry_success_marks_sent_and_stops(monkeypatch, runs, isolated, capsys):
    telegram = Telegram([False, False, True])
    monkeypatch.setattr(requests, "post", telegram.post)

    runs()
    runs()
    runs()                        # renvoi 2/3 accepté
    assert _row(isolated) == (1, 3)
    assert "Alerte #1 envoyée au renvoi 2/3" in capsys.readouterr().out
    runs()
    assert telegram.calls == 3


def test_first_send_ok_is_never_retried(monkeypatch, runs, isolated):
    telegram = Telegram([True])
    monkeypatch.setattr(requests, "post", telegram.post)
    runs()
    runs()
    assert telegram.calls == 1
    assert _row(isolated) == (1, 1)


def test_no_attempt_counted_when_telegram_not_configured(monkeypatch, runs, isolated):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    telegram = Telegram([])
    monkeypatch.setattr(requests, "post", telegram.post)
    runs()
    runs()
    assert telegram.calls == 0
    assert _row(isolated) == (0, 0)


def test_retry_query_respects_the_limit_even_without_abandon_flag(isolated):
    """Garde-fou SQL: une alerte à 4 tentatives (1 + 3 renvois) n'est plus
    proposée, même si elle n'a pas été marquée abandonnée (arrêt du programme
    entre la tentative et l'abandon, ou MAX_ALERT_RETRIES abaissé)."""
    import database
    database.init_database()
    ids = []
    for i in range(1, 6):
        ids.append(database.insert_opportunity(
            external_id=f"x:{i}", platform="X", niche="n", score=9,
            monetization_type="m", estimated_value="?", original_text="t",
            summary="s", suggested_reply="r", dm_closing_script="d",
            url=f"https://x.com/a/status/{i}"))
    with sqlite3.connect(isolated) as conn:
        for opp_id, attempts in zip(ids, (0, 1, 3, 4, 5)):
            conn.execute("UPDATE opportunities SET notify_attempts = ? WHERE id = ?", (attempts, opp_id))
    got = [row["notify_attempts"] for row in database.get_alerts_to_retry(min_score=7, max_retries=3)]
    assert got == [1, 3]
