"""Passage --trends du 27.11.2026: 11 analyses sur 18 perdues (limite de débit Groq,
réponses hors schéma, un seul modèle). Modèle de secours, attentes 429 qui ne
consomment pas les essais, champs facultatifs à null acceptés."""
import json
import os
import sys
from types import SimpleNamespace

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import llm_client  # noqa: E402
from llm_client import LLMClient, LLMResponse, parse_product, parse_trend  # noqa: E402
from test_monetization import PRODUCT, TREND  # noqa: E402


# --- Champs facultatifs à null ---------------------------------------------------

def test_null_optional_pack_fields_are_accepted_as_empty():
    nulls = {k: None for k in ("exact_name", "availability_eu", "availability_detail",
                               "screen_text", "voice_over", "post_caption")}
    trend = parse_trend(json.dumps({**TREND, **nulls}))
    assert trend is not None and trend["exact_name"] == "" and trend["voice_over"] == ""
    product = parse_product(json.dumps({**PRODUCT, **nulls, "category": None}))
    assert product is not None and product["category"] == "" and product["post_caption"] == ""


def test_null_required_field_is_still_rejected(capsys):
    assert parse_trend(json.dumps({**TREND, "name": None})) is None
    assert parse_product(json.dumps({**PRODUCT, "product_name": None})) is None
    assert parse_trend(json.dumps({**TREND, "score": None})) is None


def test_only_optional_fields_turn_null_into_empty_text():
    # Un champ obligatoire à null reste null (refusé par le schéma comme « null », pas
    # transformé en "" qui pourrait passer si le champ n'avait pas de longueur minimale).
    assert llm_client._blank_optional_nulls({"name": None, "score": None, "exact_name": None}) == \
        {"name": None, "score": None, "exact_name": ""}


def test_schema_error_names_the_fields_not_their_content(capsys):
    assert parse_trend(json.dumps({**TREND, "score": "8", "keyword": None})) is None
    out = capsys.readouterr().out
    assert "hors schéma (2 erreur(s): keyword, score)" in out
    assert TREND["name"] not in out


# --- Limite de débit (429) ---------------------------------------------------------

def _post_sequence(monkeypatch, statuses):
    calls, sleeps = [], []

    def fake_post(url, headers, json, timeout):
        status = statuses[min(len(calls), len(statuses) - 1)]
        calls.append(status)
        if status == "error":
            raise requests.exceptions.ConnectionError("coupure")
        body = {"choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11}}
        return SimpleNamespace(status_code=status, headers={"retry-after": "3"},
                               raise_for_status=lambda: None, json=lambda: body)
    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    monkeypatch.setattr(llm_client.time, "sleep", lambda s: sleeps.append(s))
    return calls, sleeps


def _call(max_retries=2):
    provider = LLMClient().providers["qualifier"][0]
    return LLMClient()._call_openai_compatible(provider, [{"role": "user", "content": "x"}],
                                               max_retries=max_retries)


def test_rate_limit_waits_do_not_use_up_the_retries(monkeypatch):
    calls, sleeps = _post_sequence(monkeypatch, [429, 429, 429, 200])
    response = _call(max_retries=2)
    assert response is not None and response.content == "ok"
    assert calls == [429, 429, 429, 200] and sleeps == [3.0, 3.0, 3.0]


def test_persistent_rate_limit_gives_up_after_the_wait_budget(monkeypatch, capsys):
    calls, sleeps = _post_sequence(monkeypatch, [429])
    assert _call() is None
    assert len(sleeps) == llm_client.MAX_RATE_LIMIT_WAITS == 4
    assert len(calls) == llm_client.MAX_RATE_LIMIT_WAITS + 1
    assert "limite de débit persistante, modèle suivant" in capsys.readouterr().out


def test_network_errors_still_retry_max_retries_times(monkeypatch):
    calls, sleeps = _post_sequence(monkeypatch, ["error"])
    assert _call(max_retries=2) is None
    assert calls == ["error", "error"] and sleeps == [2]
    calls, sleeps = _post_sequence(monkeypatch, [429, "error", 200])
    assert _call(max_retries=2) is not None and calls == [429, "error", 200]


def test_rate_limit_backoff_without_retry_after_grows(monkeypatch):
    sleeps = []

    def fake_post(url, headers, json, timeout):
        return SimpleNamespace(status_code=429, headers={}, raise_for_status=lambda: None, json=lambda: {})
    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    monkeypatch.setattr(llm_client.time, "sleep", lambda s: sleeps.append(s))
    assert _call() is None
    assert sleeps == [2, 4, 8, 16]


# --- Modèle de secours ---------------------------------------------------------------

def test_trend_qualifier_falls_back_to_the_second_groq_model(monkeypatch):
    calls = []

    def fake_call(self, provider, messages, response_format=None):
        calls.append(provider.model)
        if provider.model == "openai/gpt-oss-120b":
            return None   # limite de débit persistante sur le 120b
        return LLMResponse(json.dumps(TREND), provider.model, provider.name, 10, 0.0)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_call)
    result = LLMClient().qualify_trend("x", "saas")
    assert result is not None and result["score"] == TREND["score"]
    assert calls == ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]


def test_fallback_model_is_priced():
    assert ("groq", "openai/gpt-oss-20b") in llm_client.MODEL_PRICES_PER_M
