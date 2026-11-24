"""Plafond de coût: prix entrée/sortie par modèle, tokens réels, modèle sans prix refusé."""
from types import SimpleNamespace

import pytest

import llm_client
import radar
from llm_client import LLMClient, UnpricedModelError

M = 1_000_000


def test_prices_of_default_models():
    c = LLMClient()
    got = {(p.name, p.model): (p.input_price_per_m, p.output_price_per_m)
           for provs in c.providers.values() for p in provs}
    assert got == {
        ("groq", "openai/gpt-oss-20b"): (0.075, 0.30),
        ("groq", "openai/gpt-oss-120b"): (0.15, 0.60),
        ("groq", "qwen/qwen3.8-27b"): (0.80, 4.00),
    }


def _groq(monkeypatch, usage, content="non"):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append(json["model"])
        body = {"choices": [{"message": {"content": content}}], "usage": usage}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    return calls


def test_groq_cost_from_real_tokens(monkeypatch):
    _groq(monkeypatch, {"prompt_tokens": M, "completion_tokens": M, "total_tokens": 2 * M,
                        "completion_tokens_details": {"reasoning_tokens": M // 2}})
    c = LLMClient()
    c.filter("alternative to Notion?")
    # reasoning_tokens est inclus dans completion_tokens: pas compté deux fois
    assert c.total_cost == pytest.approx(0.075 + 0.30)


def test_groq_reasoning_billed_separately_is_counted(monkeypatch):
    _groq(monkeypatch, {"prompt_tokens": M, "completion_tokens": 0, "total_tokens": 2 * M})
    c = LLMClient()
    c.filter("alternative to Notion?")
    assert c.total_cost == pytest.approx(0.075 + 0.30)


def test_gemini_thoughts_count_as_output(monkeypatch):
    class FakeModels:
        def generate_content(self, model, contents, config):
            usage = SimpleNamespace(prompt_token_count=M, candidates_token_count=M,
                                    thoughts_token_count=M, total_token_count=3 * M)
            return SimpleNamespace(text="{}", usage_metadata=usage)

    monkeypatch.setattr(llm_client.genai, "Client", lambda api_key: SimpleNamespace(models=FakeModels()))
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "gemini:gemini-2.5-flash")  # chemin Gemini testé explicitement
    c = LLMClient()
    provider = c.providers["qualifier"][0]
    c._call_gemini(provider, "sys", "user", response_schema=None)
    assert c.total_cost == pytest.approx(0.30 + 2 * 2.50)


def test_cap_stops_calls_once_reached(monkeypatch):
    monkeypatch.setenv("MAX_COST_PER_RUN", "0.5")
    calls = _groq(monkeypatch, {"prompt_tokens": M, "completion_tokens": M, "total_tokens": 2 * M})
    c = LLMClient()
    assert c.max_cost_per_run == 0.5
    assert c.filter("post 1") is False          # 0.375 $
    assert c.filter("post 2") is False          # 0.75 $ >= 0.5 $
    assert c.filter("post 3") is None           # plafond: fail closed, sans appel
    assert c.qualify("post 4", "X", "n") is None
    assert len(calls) == 2


@pytest.mark.parametrize("value", ["groq:llama-3.1-8b-instant", "openai:gpt-4o", "gemini:gemini-9", "groq"])
def test_unpriced_model_refused_at_startup(monkeypatch, value):
    monkeypatch.setenv("FILTER_PROVIDERS", value)
    with pytest.raises(UnpricedModelError):
        LLMClient()


def test_radar_refuses_to_start_with_unpriced_model(monkeypatch, capsys):
    monkeypatch.setenv("AUDITOR_PROVIDERS", "groq:qwen/qwen3.6-27b")
    collected = []
    monkeypatch.setattr(radar, "collect_queries", lambda q: collected.append(q) or [])
    with pytest.raises(SystemExit) as exc:
        radar.run_radar(dry_run=False)
    assert exc.value.code == 1
    assert collected == []
    assert "Démarrage refusé" in capsys.readouterr().out


def test_gpt_oss_120b_as_qualifier_is_priced_and_strictly_validated(monkeypatch):
    """QUALIFIER=groq:openai/gpt-oss-120b (Gemini en 402): prix 0.15/0.60, JSON
    validé strictement par Qualification, demandé en mode json_object."""
    import json as _json
    from tests.test_llm_client import VALID
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:openai/gpt-oss-120b")
    seen = []

    def fake_post(url, headers, json, timeout):
        seen.append(json)
        body = {"choices": [{"message": {"content": _json.dumps(VALID)}}],
                "usage": {"prompt_tokens": M, "completion_tokens": M, "total_tokens": 2 * M}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    c = LLMClient()
    q = c.providers["qualifier"][0]
    assert (q.name, q.model, q.input_price_per_m, q.output_price_per_m) == \
        ("groq", "openai/gpt-oss-120b", 0.15, 0.60)
    assert c.qualify("alternative to Zapier?", "X", "n") == VALID
    assert seen[0]["model"] == "openai/gpt-oss-120b"
    assert seen[0]["response_format"] == {"type": "json_object"}
    assert c.total_cost == pytest.approx(0.15 + 0.60)
