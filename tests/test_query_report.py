"""Rapport par requête: résultats DDG, tweets retenus, passés au FILTER, qualifiés, alertes, coût."""
import json
from types import SimpleNamespace

import pytest

import config
import llm_client
import radar
import requests
import scrapers
from tests.test_llm_client import VALID

M = 1_000_000
Q1, Q2 = "automate", "automation"  # deux premières requêtes de la rotation


class FakeDDGS:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        if Q2 in query:   # 'automation': 3 résultats dont 1 sans /status/
            return [{"href": "https://x.com/a/status/1861234567890123401", "body": "OUI any alternative to Notion?"},
                    {"href": "https://x.com/b/status/1861234567890123402", "body": "NON we built an alternative to X"},
                    {"href": "https://x.com/c", "body": "profil"}]
        return [{"href": "https://x.com/d/status/1861234567890123403", "body": "NON une alternative à Canva, mon outil"}]


def test_per_query_report(monkeypatch, capsys):
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x"})
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "gemini:gemini-2.5-flash")  # simulé par _call_gemini
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS())

    def fake_post(url, json=None, headers=None, timeout=None):
        if "api.telegram.org" in url:
            return SimpleNamespace(status_code=200, json=lambda: {"ok": True})
        last = json["messages"][-1]["content"]
        if "Réponds par 'oui' ou 'non'" in last:
            content = "oui" if "OUI" in last else "non"
        else:
            content = "8"
        body = {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": M, "completion_tokens": 0, "total_tokens": M}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(llm_client.LLMClient, "_call_gemini",
                        lambda self, *a, **k: llm_client.LLMResponse(json.dumps({**VALID, "score": 8}), "m", "gemini", 0, 0.0))

    radar.run_radar(dry_run=False)
    out = capsys.readouterr().out

    # FILTER gpt-oss-20b: 1M tokens d'entrée = 0.075 $ par appel; AUDITOR qwen: 0.80 $
    # DDG / tweets / Reddit / HN / FILTER / qualifiés / à vérifier / alertes / coût
    assert f"'{Q1}': 1 / 1 / 0 / 0 / 1 / 0 / 0 / 0 / $0.075000" in out
    assert f"'{Q2}': 3 / 2 / 0 / 0 / 2 / 1 / 0 / 1 / $0.950000" in out
    assert "Coût LLM total du passage: $1.025000" in out
