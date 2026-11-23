"""Une seule niche « demande de recommandation d'outil », prompt orienté outil et non prestation."""
import json

import config
import radar
from llm_client import LLMClient, LLMResponse

EXPECTED_KEYWORDS = [
    "alternative à", "alternative to", "quel logiciel pour", "quel outil pour",
    "best tool for", "looking for a tool to", "trop cher", "too expensive",
]


def test_single_niche_with_simple_fr_en_queries():
    assert list(config.NICHES) == ["Demande de recommandation d'outil"]
    assert config.NICHES[config.NICHE_NAME]["keywords"] == EXPECTED_KEYWORDS
    assert [q["keyword"] for q in radar.build_query_list()] == EXPECTED_KEYWORDS


def _capture_prompts(monkeypatch):
    seen = {}

    def fake_gemini(self, provider, system_prompt, user_prompt, response_schema=None, max_retries=2):
        seen["system"], seen["user"] = system_prompt, user_prompt
        return LLMResponse(content="{}", model="m", provider="gemini", tokens_used=0, cost_usd=0.0)

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        seen.setdefault("openai", []).append(" ".join(m["content"] for m in messages))
        return LLMResponse(content="non", model="m", provider="groq", tokens_used=0, cost_usd=0.0)

    monkeypatch.setattr(LLMClient, "_call_gemini", fake_gemini)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    return seen


def test_qualifier_prompt_recommends_tool_not_service(monkeypatch):
    seen = _capture_prompts(monkeypatch)
    c = LLMClient()
    c.qualify("alternative to Notion?", "X", config.NICHE_NAME)
    system = seen["system"]
    assert "RECOMMANDER UN OUTIL" in system
    assert "PAS de leur vendre une prestation" in system
    assert "Drop-servicing" not in system
    assert "demande le budget" not in system.lower()


def test_filter_and_audit_prompts_target_tool_requests(monkeypatch):
    seen = _capture_prompts(monkeypatch)
    c = LLMClient()
    c.filter("alternative to Notion?")
    c.audit("alternative to Notion?", "X", config.NICHE_NAME, 8)
    filt, audit = seen["openai"]
    assert "recommandation d'outil" in filt
    assert "recommandation d'outil" in audit
