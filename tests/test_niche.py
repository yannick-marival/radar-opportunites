"""Deux niches: recommandation d'outil et prestation; prompts, schéma et MIN_SCORE."""
import json

import pytest

import config
import radar
from llm_client import LLMClient, LLMResponse, parse_qualification
from tests.test_llm_client import VALID

TOOL_KEYWORDS = [
    "alternative à", "alternative to", "quel logiciel pour", "quel outil pour",
    "best tool for", "looking for a tool to", "trop cher", "too expensive",
]
SERVICE_KEYWORDS = [
    "cherche un monteur vidéo", "looking for a video editor",
    "besoin d'un site web", "need a website built",
    "cherche un développeur Shopify", "need a shopify developer",
    "besoin d'aide urgent site", "urgent help with my website",
    "cherche un freelance", "looking for a freelancer",
    "automatiser avec l'IA", "need someone to automate",
    "need help with python script", "need a zapier automation", "need a scraper",
    "stripe integration help", "cherche un développeur python", "besoin d'une automatisation",
]


def test_two_niches_with_fr_en_queries_in_rotation():
    assert list(config.NICHES) == ["Demande de recommandation d'outil", "Demande de prestation"]
    assert config.NICHES[config.NICHE_NAME]["keywords"] == TOOL_KEYWORDS
    assert config.NICHES[config.SERVICE_NICHE_NAME]["keywords"] == SERVICE_KEYWORDS
    assert [q["keyword"] for q in radar.build_query_list()] == TOOL_KEYWORDS + SERVICE_KEYWORDS


def test_min_score_default_is_5():
    assert config.MIN_SCORE == 5


def test_monetization_type_is_tool_or_service_only():
    assert parse_qualification(json.dumps(VALID))["monetization_type"] == "Recommandation d'outil"
    assert parse_qualification(json.dumps({**VALID, "monetization_type": "Prestation"}))
    assert parse_qualification(json.dumps({**VALID, "monetization_type": "Affiliation SaaS"})) is None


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


@pytest.mark.parametrize("phrase", [
    "« Recommandation d'outil »", "« Prestation »", "DANS CE PROFIL", config.USER_PROFILE,
    "un monteur vidéo, un designer ou un rédacteur", "Submagic, OpusClip, Descript, CapCut",
    "SANS offrir ses services", "premier client", "dépannage urgent", "Stripe",
])
def test_qualifier_prompt_covers_tools_and_services(monkeypatch, phrase):
    seen = _capture_prompts(monkeypatch)
    LLMClient().qualify("need a shopify developer asap", "X", config.SERVICE_NICHE_NAME)
    assert phrase in seen["system"]
    assert "PAS de leur vendre une prestation" not in seen["system"]


def test_filter_and_audit_prompts_accept_services(monkeypatch):
    seen = _capture_prompts(monkeypatch)
    c = LLMClient()
    c.filter("need a shopify developer asap")
    c.audit("need a shopify developer asap", "X", config.SERVICE_NICHE_NAME, 8)
    filt, audit = seen["openai"]
    for prompt in (filt, audit):
        assert "recommandation d'outil" in prompt
        assert "prestataire" in prompt and "freelance" in prompt
    assert "recherche d'un prestataire = 'non'" not in filt
    assert "Autopromotion" in filt
