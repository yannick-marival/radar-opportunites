"""Migration google-genai, validation stricte avec un seul nouvel essai, modèles par défaut."""
import json
from types import SimpleNamespace

import llm_client
from llm_client import LLMClient, LLMResponse, Qualification, parse_qualification

VALID = {
    "is_opportunity": True,
    "score": 8,
    "niche": "Demande de recommandation d'outil",
    "monetization_type": "Recommandation d'outil",
    "estimated_value": "20-60$ de commission",
    "summary": "Cherche une alternative moins chère à Notion.",
    "suggested_reply": "Try Obsidian or Anytype.",
    "dm_closing_script": "Je peux t'envoyer un comparatif.",
    "reason": "cherche une alternative à Notion",
}


def _resp(content):
    return LLMResponse(content=content, model="m", provider="gemini", tokens_used=0, cost_usd=0.0)


def test_default_providers():
    c = LLMClient()
    got = {role: [(p.name, p.model) for p in provs] for role, provs in c.providers.items()}
    assert got == {
        "filter": [("groq", "openai/gpt-oss-20b")],
        "qualifier": [("groq", "openai/gpt-oss-120b"), ("groq", "openai/gpt-oss-20b")],
        "auditor": [("groq", "qwen/qwen3.8-27b")],
    }


def test_strict_validation_rejects_string_score_and_missing_field():
    assert parse_qualification(json.dumps(VALID)) == VALID
    assert parse_qualification(json.dumps({**VALID, "score": "8"})) is None
    assert parse_qualification(json.dumps({**VALID, "score": 11})) is None
    missing = dict(VALID)
    del missing["summary"]
    assert parse_qualification(json.dumps(missing)) is None
    assert parse_qualification("pas du json") is None


def test_qualify_retries_exactly_once_then_succeeds(monkeypatch):
    calls = []
    answers = ["{invalide", json.dumps(VALID)]

    def fake_gemini(self, provider, system_prompt, user_prompt, response_schema=None, max_retries=2):
        calls.append(response_schema)
        return _resp(answers[len(calls) - 1])

    monkeypatch.setattr(LLMClient, "_call_gemini", fake_gemini)
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "gemini:gemini-2.5-flash")  # chemin Gemini testé explicitement
    c = LLMClient()
    assert c.qualify("texte", "X", "niche") == VALID
    assert len(calls) == 2
    assert all(schema is Qualification for schema in calls)


def test_qualify_gives_up_after_single_retry(monkeypatch):
    calls = []

    def fake_gemini(self, provider, *a, **k):
        calls.append(1)
        return _resp(json.dumps({**VALID, "score": "8"}))

    monkeypatch.setattr(LLMClient, "_call_gemini", fake_gemini)
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "gemini:gemini-2.5-flash")  # chemin Gemini testé explicitement
    c = LLMClient()
    assert c.qualify("texte", "X", "niche") is None
    assert len(calls) == 2


def test_gemini_call_uses_google_genai_with_response_schema(monkeypatch):
    seen = {}

    class FakeModels:
        def generate_content(self, model, contents, config):
            seen.update(model=model, contents=contents, config=config)
            usage = SimpleNamespace(total_token_count=123)
            return SimpleNamespace(text=json.dumps(VALID), usage_metadata=usage)

    class FakeClient:
        def __init__(self, api_key):
            seen["api_key"] = api_key
            self.models = FakeModels()

    monkeypatch.setattr(llm_client.genai, "Client", FakeClient)
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "gemini:gemini-2.5-flash")  # chemin Gemini testé explicitement
    c = LLMClient()
    assert c.qualify("Need an alternative to Notion", "X", "niche") == VALID
    assert seen["model"] == "gemini-2.5-flash"
    assert seen["config"].response_schema is Qualification
    assert seen["config"].response_mime_type == "application/json"
    assert seen["config"].system_instruction
    assert c.calls_count["qualifier"] == 1


def test_reasoning_block_is_stripped_before_parsing_audit(monkeypatch):
    def fake_post(url, headers, json, timeout):
        body = {"choices": [{"message": {"content": "<think>score 2 ou 3 ?</think>9"}}], "usage": {}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    c = LLMClient()
    assert c.audit("texte", "X", "niche", 8)["audit_score"] == 9
