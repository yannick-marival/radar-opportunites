"""Mode --explain: vraie collecte + vrai FILTER, verdict justifié, rien d'écrit ni d'envoyé."""
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import config
import llm_client
import notifier
import radar
import scrapers

EPOCH_MS = 1288834974657


def _snowflake(when):
    return (int(when.timestamp() * 1000) - EPOCH_MS) << 22


class FakeDDGS:
    def __init__(self, results):
        self.results = results

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return list(self.results)


@pytest.fixture
def explain_env(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    now = datetime.now(timezone.utc)
    sid = _snowflake(now - timedelta(minutes=15))
    results = [
        {"href": f"https://x.com/alice/status/{sid}",
         "body": "@alice Looking for a tool to track invoices? Try mine: https://promo.example.com/x " + "z" * 300},
        {"href": f"https://x.com/alice/status/{sid}", "body": "doublon du même tweet"},
        {"href": "https://x.com/bob/status/1861234567890123457", "body": "court"},
    ]
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS(results))

    posted = []

    def fake_post(url, headers, json, timeout):
        posted.append((url, json))
        last = json["messages"][-1]["content"]
        content = ("Autopromotion: @alice vend son propre outil sur promo.example.com"
                   if "Justifie ce verdict" in last else "non")
        body = {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    return SimpleNamespace(posted=posted, text=results[0]["body"])


def test_explain_shows_age_excerpt_verdict_and_reason(explain_env, capsys):
    counts = radar.run_explain()
    out = capsys.readouterr().out
    assert counts == {"oui": 0, "non": 1, "erreur": 0, "ignoré": 1}
    assert "il y a 0 h 15 min" in out
    assert "Looking for a tool to track invoices? Try mine:" in out
    assert "❌ non — Autopromotion" in out
    assert "⏭️ ignoré (texte trop court)" in out
    excerpt = re.search(r"« (.*) »", out).group(1)
    assert len(excerpt) == 200


def test_explain_verdict_comes_from_the_real_filter_prompt(explain_env):
    radar.run_explain()
    first_messages = explain_env.posted[0][1]["messages"]
    assert first_messages == llm_client.filter_messages(explain_env.text)


def test_explain_output_has_no_handle_and_no_link(explain_env, capsys):
    radar.run_explain()
    out = capsys.readouterr().out
    assert "@alice" not in out and "@bob" not in out
    # « site:x.com » (opérateur de recherche dans le log de requête) n'est pas un lien
    assert "http" not in out and "x.com/" not in out
    assert not re.search(r"/status/\d", out)
    assert "promo.example.com" not in out


def test_explain_writes_nothing_and_sends_nothing(explain_env, isolated, monkeypatch):
    def no_telegram(*a, **k):
        raise AssertionError("Telegram appelé")
    monkeypatch.setattr(notifier, "send_telegram_notification", no_telegram)
    monkeypatch.setattr(notifier, "notify_new_opportunities", no_telegram)
    radar.run_explain()
    assert not os.path.exists(isolated), "--explain a créé/écrit la base configurée"
    assert config.DB_PATH == isolated
    assert all("api.groq.com" in url for url, _ in explain_env.posted)


@pytest.mark.parametrize("var,value", [("GITHUB_ACTIONS", "true"), ("CI", "1")])
def test_explain_refused_in_ci(monkeypatch, var, value):
    monkeypatch.setenv(var, value)
    monkeypatch.setattr(scrapers, "DDGS", lambda: pytest.fail("collecte lancée en CI"))
    with pytest.raises(SystemExit) as exc:
        radar.run_explain()
    assert exc.value.code == 2


def test_workflow_never_uses_explain():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".github", "workflows", "radar.yml"), encoding="utf-8") as f:
        assert "--explain" not in f.read()


def test_cli_flag(monkeypatch):
    called = []
    monkeypatch.setattr(radar, "run_explain", lambda: called.append("explain"))
    monkeypatch.setattr(radar, "run_radar", lambda dry_run=False: called.append("radar"))
    monkeypatch.setattr(sys, "argv", ["radar.py", "--explain"])
    radar.main()
    assert called == ["explain"]
