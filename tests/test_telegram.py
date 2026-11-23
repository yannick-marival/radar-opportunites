"""Une alerte n'est marquée comme envoyée que si Telegram a répondu OK."""
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import notifier
import radar

OPP = {
    "score": 9, "platform": "X", "niche": "n", "monetization_type": "Recommandation d'outil",
    "estimated_value": "?", "summary": "s", "suggested_reply": "r", "dm_closing_script": "d",
    "url": "https://x.com/a/status/1", "audit_score": 9, "confidence": "high",
}


def _fake_response(status, body):
    def json():
        if body is None:
            raise ValueError("pas du JSON")
        return body
    return SimpleNamespace(status_code=status, json=json)


@pytest.mark.parametrize("status,body,expected", [
    (200, {"ok": True, "result": {}}, True),
    (200, {"ok": False, "description": "Bad Request: chat not found"}, False),
    (200, None, False),
    (400, {"ok": False, "description": "Bad Request"}, False),
    (500, {"ok": True}, False),
])
def test_send_returns_true_only_on_telegram_ok(monkeypatch, status, body, expected):
    monkeypatch.setattr(requests, "post", lambda *a, **k: _fake_response(status, body))
    assert notifier.send_telegram_notification(OPP) is expected


def test_network_error_is_not_sent_and_token_not_logged(monkeypatch, capsys):
    def boom(url, **kwargs):
        raise requests.exceptions.ConnectionError(f"failed for url: {url}")
    monkeypatch.setattr(requests, "post", boom)
    assert notifier.send_telegram_notification(OPP) is False
    assert config.TELEGRAM_BOT_TOKEN not in capsys.readouterr().out


def _posts():
    return [
        {"id": f"x:{i}", "platform": "X", "text": f"alternative to tool {i}?", "author": "a",
         "url": f"https://x.com/a/status/{i}"}
        for i in (1, 2)
    ]


def test_only_telegram_ok_alerts_are_marked_notified(monkeypatch, isolated):
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)
    monkeypatch.setattr(radar, "collect_queries", lambda queries: _posts())
    monkeypatch.setattr(
        ai_qualifier, "process_posts_batch",
        lambda posts, niche_name, dry_run=False: [{**p, **OPP, "url": p["url"]} for p in posts],
    )
    answers = iter([_fake_response(200, {"ok": True}), _fake_response(200, {"ok": False})])
    monkeypatch.setattr(requests, "post", lambda *a, **k: next(answers))

    radar.run_radar(dry_run=False)

    with sqlite3.connect(isolated) as conn:
        rows = dict(conn.execute("SELECT external_id, notified FROM opportunities"))
    assert rows == {"x:1": 1, "x:2": 0}
