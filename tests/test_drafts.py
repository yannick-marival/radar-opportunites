"""Brouillons honnêtes (aucune expérience, équipe ou agence inventée) et routes du profil."""
import json

import pytest

import config
from llm_client import LLMClient, LLMResponse, draft_problem, parse_qualification
from tests.test_llm_client import VALID

SERVICE = {**VALID, "monetization_type": "Prestation", "niche": "Demande de prestation"}


def test_profile():
    assert config.USER_PROFILE == ("Python, scraping, automatisations (Zapier, Make, n8n), "
                                   "intégration Stripe, petits correctifs web")


@pytest.mark.parametrize("phrase", [
    "years of experience", "années d'expérience", "notre équipe", "our team", "agence",
])
@pytest.mark.parametrize("field", ["suggested_reply", "dm_closing_script"])
def test_invented_experience_team_or_agency_is_refused(phrase, field, capsys):
    draft = {**SERVICE, field: f"Bonjour, avec {phrase.upper()} on règle ça vite."}
    assert parse_qualification(json.dumps(draft)) is None
    assert f"brouillon refusé: contient « {phrase} »" in capsys.readouterr().out


def test_curly_apostrophe_is_caught():
    assert draft_problem("Prestation", "Avec 5 années d’expérience en Python")


def test_honest_service_draft_is_accepted():
    draft = {**SERVICE, "suggested_reply": "I can help: I'd write the scraper in Python with requests."}
    assert parse_qualification(json.dumps(draft))["monetization_type"] == "Prestation"


@pytest.mark.parametrize("offer", ["I can help with that", "DM me", "Je peux vous aider", "contactez-moi"])
def test_tool_recommendation_never_offers_services(offer):
    draft = {**VALID, "suggested_reply": f"Try Submagic for captions. {offer}!"}
    assert parse_qualification(json.dumps(draft)) is None


def test_tool_recommendation_without_offer_is_accepted():
    draft = {**VALID, "suggested_reply": "Try OpusClip: it cuts your long video into shorts automatically."}
    assert parse_qualification(json.dumps(draft)) == draft


def test_refused_draft_gets_one_retry_then_next_answer(monkeypatch):
    bad = {**SERVICE, "suggested_reply": "Our team has 10 years of experience."}
    answers = [json.dumps(bad), json.dumps(SERVICE)]
    calls = []

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        calls.append(messages)
        return LLMResponse(content=answers.pop(0), model="m", provider="groq", tokens_used=0, cost_usd=0.0)

    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:openai/gpt-oss-120b")
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    assert LLMClient().qualify("need a scraper for 200 shops", "X", config.AUTOMATION_NICHE) == SERVICE
    assert len(calls) == 2


@pytest.mark.parametrize("marker_text", [
    "Try **Submagic** for captions, it is fast.",
    "Use this:\n```python\nprint(1)\n```",
])
@pytest.mark.parametrize("field", ["suggested_reply", "dm_closing_script"])
def test_markdown_in_drafts_is_refused(marker_text, field, capsys):
    draft = {**VALID, field: marker_text}
    assert parse_qualification(json.dumps(draft)) is None
    assert "brouillon refusé: Markdown" in capsys.readouterr().out


def test_markdown_refusal_triggers_the_single_retry(monkeypatch):
    answers = [json.dumps({**VALID, "suggested_reply": "Try **Submagic**."}), json.dumps(VALID)]
    calls = []

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        calls.append(1)
        return LLMResponse(answers[len(calls) - 1], "m", "groq", 0, 0.0)

    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    assert LLMClient().qualify("Any alternative to Notion?", "X", config.GROWTH_NICHE) == VALID
    assert len(calls) == 2


def test_plain_text_draft_is_accepted():
    assert draft_problem("Recommandation d'outil", "Try Submagic: it adds captions in one click.",
                         "Submagic vs OpusClip: Submagic for captions, OpusClip for clips.") is None


def test_qualifier_prompt_requires_post_language_and_plain_text():
    from llm_client import qualifier_system_prompt
    prompt = qualifier_system_prompt()
    assert "IMPÉRATIVEMENT écrits dans la même langue que\n  le post original" in prompt
    assert "AUCUN Markdown" in prompt
    assert "dm_closing_script: message privé dans la langue du post, en texte brut" in prompt
    assert "message privé en français" not in prompt
    assert "X, Reddit et Hacker News" in prompt
