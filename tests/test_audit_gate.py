"""Garde-fou de l'AUDITOR: pas d'alerte si audit < 5, écart >= 4 points ou audit absent;
l'opportunité est stockée « À vérifier » et visible dans le tableau de bord."""
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import dashboard
import database
import radar

BASE = {
    "monetization_type": "Prestation", "estimated_value": "?", "summary": "s",
    "suggested_reply": "r", "dm_closing_script": "d", "is_opportunity": True, "niche": "n",
}


@pytest.mark.parametrize("score,audit,confidence,blocked", [
    (6, 1, "low", True),       # opportunité #9 du 2026-11-23
    (8, 4, "low", True),       # audit < 5
    (9, 5, "low", True),       # écart de 4
    (5, 9, "low", True),       # écart de 4 dans l'autre sens
    (8, 5, "low", False),      # écart de 3, audit 5
    (5, 5, "high", False),
    (8, 8, "unknown", True),   # audit en échec: audit() recopie le score du QUALIFIER
    (8, None, None, True),     # pas d'audit
])
def test_review_reason(score, audit, confidence, blocked):
    reason = ai_qualifier.review_reason({"score": score, "audit_score": audit, "confidence": confidence})
    assert bool(reason) is blocked


def test_defaults():
    assert (config.AUDIT_MIN_SCORE, config.AUDIT_MAX_GAP, config.REVIEW_STATUS) == (5, 4, "À vérifier")


@pytest.fixture
def run_with(monkeypatch):
    sent = []

    def fake_post(url, json=None, **kwargs):
        sent.append(json["text"])
        return SimpleNamespace(status_code=200, json=lambda: {"ok": True})

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "c")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)

    def run(opps):
        posts = [{"id": f"x:{i}", "platform": "X", "text": f"t{i}", "author": "a",
                  "url": f"https://x.com/a/status/{i}", "query": "q"} for i in range(len(opps))]
        monkeypatch.setattr(radar, "collect_queries", lambda queries: [dict(p) for p in posts])
        monkeypatch.setattr(ai_qualifier, "process_posts_batch",
                            lambda posts, niche_name, dry_run=False: [{**p, **BASE, **o} for p, o in zip(posts, opps)])
        radar.run_radar(dry_run=False)
        return sent
    return run


def _rows(db):
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT external_id, status, notified, notify_attempts FROM opportunities ORDER BY id").fetchall()


def test_low_audit_is_stored_for_review_without_alert(run_with, isolated, capsys):
    sent = run_with([
        {"score": 8, "audit_score": 8, "confidence": "high"},
        {"score": 6, "audit_score": 1, "confidence": "low"},
    ])
    assert len(sent) == 1
    assert _rows(isolated) == [("x:0", "Nouveau", 1, 1), ("x:1", "À vérifier", 0, 0)]
    out = capsys.readouterr().out
    assert "« À vérifier » (audit 1/10 < 5): pas d'alerte Telegram" in out
    assert "🔎 « À vérifier » (sans alerte): 1" in out
    assert database.get_stats()["a_verifier"] == 1


def test_review_opportunity_is_never_retried(run_with, isolated):
    run_with([{"score": 9, "audit_score": 5, "confidence": "low"}])
    with sqlite3.connect(isolated) as conn:   # même si une tentative avait été comptée
        conn.execute("UPDATE opportunities SET notify_attempts = 1")
    assert database.get_alerts_to_retry(config.MIN_SCORE, config.MAX_ALERT_RETRIES) == []


def test_review_status_in_dashboard(run_with, isolated):
    run_with([{"score": 9, "audit_score": 2, "confidence": "low"}])
    client = dashboard.app.test_client()
    html = client.get("/").get_data(as_text=True)
    assert '<option value="À vérifier">À vérifier</option>' in html
    assert "🔎 À vérifier</option>" in html
    assert "À Vérifier" in html
    assert database.get_all_opportunities(status="À vérifier")[0]["external_id"] == "x:0"
    assert "t0" in client.get("/", query_string={"status": "À vérifier"}).get_data(as_text=True)
    assert "t0" not in client.get("/", query_string={"status": "Nouveau"}).get_data(as_text=True)
    opp_id = database.get_all_opportunities()[0]["id"]
    assert client.post(f"/api/opportunity/{opp_id}/status", json={"status": "Nouveau"}).status_code == 200
    assert client.post(f"/api/opportunity/{opp_id}/status", json={"status": "À vérifier"}).status_code == 200
