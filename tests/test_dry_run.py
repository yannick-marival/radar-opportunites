"""--dry-run: aucun appel d'API, aucune écriture dans la base configurée (le vrai leads.db)."""
import os

import config
import llm_client
import notifier
import radar
import requests
import scrapers


def _record_all_external_calls(monkeypatch):
    calls = []

    def spy(name):
        def fake(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"appel interdit en dry-run: {name}")
        return fake

    monkeypatch.setattr(requests, "post", spy("requests.post"))
    monkeypatch.setattr(requests, "get", spy("requests.get"))
    monkeypatch.setattr(scrapers, "DDGS", spy("DDGS"))
    monkeypatch.setattr(scrapers, "ApifyClient", spy("ApifyClient"))
    monkeypatch.setattr(llm_client.genai, "Client", spy("genai.Client"))
    monkeypatch.setattr(llm_client.LLMClient, "filter", spy("LLMClient.filter"))
    monkeypatch.setattr(llm_client.LLMClient, "qualify", spy("LLMClient.qualify"))
    monkeypatch.setattr(llm_client.LLMClient, "audit", spy("LLMClient.audit"))
    monkeypatch.setattr(notifier, "send_telegram_notification", spy("telegram"))
    return calls


def test_dry_run_calls_no_api_and_leaves_configured_db_alone(monkeypatch, capsys, isolated):
    configured_db = isolated  # joue le rôle du vrai leads.db
    calls = _record_all_external_calls(monkeypatch)

    radar.run_radar(dry_run=True)

    out = capsys.readouterr().out
    assert calls == []
    assert not os.path.exists(configured_db), "le dry-run a écrit dans la base configurée"
    assert config.DB_PATH == configured_db
    # Le pipeline a bien tourné jusqu'au bout sur la base temporaire
    assert "Nouvelles opportunités: 3" in out
    assert "alerte(s) Telegram simulée(s)" in out
    # Compteurs lus par run_costs après un passage réel (le dry-run n'enregistre rien)
    collected = int(out.split("📡 Posts collectés: ")[1].split()[0])
    assert collected > 0 and radar.RUN_TOTALS["analyzed"] == collected
