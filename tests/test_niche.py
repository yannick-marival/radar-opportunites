"""Deux niches (automation_ai, b2b_growth): subreddits, mots-clés courts, prompts, schéma, MIN_SCORE."""
import json

import pytest

import config
import radar
import scrapers
from llm_client import LLMClient, LLMResponse, parse_qualification, qualifier_system_prompt
from tests.test_llm_client import VALID

AUTOMATION_SUBREDDITS = ["n8n", "Make", "zapier", "automation", "webscraping", "AI_Agents", "nocode"]
AUTOMATION_KEYWORDS = [
    "automate", "automation", "workflow", "scraper", "scraping", "api", "webhook", "ai agent",
    "n8n", "make", "zapier", "integration", "hire", "freelance", "consultant", "help with", "looking for",
]
GROWTH_SUBREDDITS = ["SaaS", "Entrepreneur", "smallbusiness", "sales", "leadgeneration", "coldemail", "agency"]
GROWTH_KEYWORDS = [
    "lead gen", "leads", "outreach", "cold email", "clients", "crm", "hubspot", "apollo", "clay",
    "deliverability", "agency", "looking for", "recommend", "alternative", "budget", "pay for",
]


def test_two_niches_with_subreddits_and_short_keywords():
    assert list(config.NICHES) == ["automation_ai", "b2b_growth"]
    assert config.AUTOMATION_NICHE == "automation_ai" and config.GROWTH_NICHE == "b2b_growth"
    assert config.NICHES["automation_ai"]["subreddits"] == AUTOMATION_SUBREDDITS
    assert config.NICHES["automation_ai"]["keywords"] == AUTOMATION_KEYWORDS
    assert config.NICHES["b2b_growth"]["subreddits"] == GROWTH_SUBREDDITS
    assert config.NICHES["b2b_growth"]["keywords"] == GROWTH_KEYWORDS
    assert config.niche_label("automation_ai") == "Automatisation IA & Scraping"
    assert config.niche_label("b2b_growth") == "Acquisition B2B & Lead Gen"


def test_keywords_are_short_and_lowercase():
    for niche in config.NICHES.values():
        for keyword in niche["keywords"]:
            assert 1 <= len(keyword.split()) <= 2, keyword
            assert keyword == keyword.lower()


def test_rotation_uses_the_niche_keywords_for_x_and_hn():
    queries = radar.build_query_list()
    assert [q["keyword"] for q in queries] == AUTOMATION_KEYWORDS + GROWTH_KEYWORDS
    assert {q["niche_name"] for q in queries if q["keyword"] == "webhook"} == {"automation_ai"}
    assert {q["niche_name"] for q in queries if q["keyword"] == "cold email"} == {"b2b_growth"}


@pytest.mark.parametrize("text, expected", [
    ("Need help with our n8n WORKFLOW", "workflow"),
    ("Struggling with cold email deliverability", "cold email"),
    ("Our Lead Generation is broken", "lead gen"),
    ("Can someone build an API connector?", "api"),
    ("I use their APIs daily", "api"),
])
def test_one_short_keyword_is_enough_case_insensitive(text, expected):
    keywords = AUTOMATION_KEYWORDS + GROWTH_KEYWORDS
    assert scrapers.keyword_match(text, keywords) is not None
    assert scrapers.keyword_match(text, [expected]) == expected


@pytest.mark.parametrize("text", ["capital gains tax", "rapid growth", "therapist office"])
def test_keyword_must_start_a_word(text):
    assert scrapers.keyword_match(text, ["api"]) is None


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
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "gemini:gemini-2.5-flash")  # chemin Gemini testé explicitement
    return seen


@pytest.mark.parametrize("phrase", [
    "« Recommandation d'outil »", "« Prestation »", "ROUTE « Prestation »:", "DANS CE PROFIL", config.USER_PROFILE,
    "un monteur vidéo, un designer ou un rédacteur", "Submagic, OpusClip, Descript, CapCut",
    "SANS offrir ses services", "premier client", "dépannage urgent", "Stripe",
    '"automation_ai"', '"b2b_growth"', "HubSpot, Apollo, Clay",
])
def test_qualifier_prompt_covers_tools_and_services(monkeypatch, phrase):
    seen = _capture_prompts(monkeypatch)
    LLMClient().qualify("need a shopify developer asap", "X", config.AUTOMATION_NICHE)
    assert phrase in seen["system"]
    assert "PAS de leur vendre une prestation" not in seen["system"]


def test_filter_and_audit_prompts_accept_services(monkeypatch):
    seen = _capture_prompts(monkeypatch)
    c = LLMClient()
    c.filter("need a shopify developer asap")
    c.audit("need a shopify developer asap", "X", config.AUTOMATION_NICHE, 8)
    filt, audit = seen["openai"]
    for prompt in (filt, audit):
        assert "recommandation d'outil" in prompt
        assert "prestataire" in prompt and "freelance" in prompt
    assert "recherche d'un prestataire = 'non'" not in filt
    assert "Autopromotion" in filt


def test_qualifier_prompt_prefers_concrete_problems_and_rejects_sellers():
    prompt = qualifier_system_prompt()
    assert "problème métier concret, un budget" in prompt
    assert "cherche un prestataire, un freelance ou un outil" in prompt
    assert "Vendeurs et autopromotion" in prompt
    assert "I help SaaS get leads" in prompt and "[For Hire]" in prompt


def test_filter_covers_b2b_growth_requests(monkeypatch):
    seen = _capture_prompts(monkeypatch)
    LLMClient().filter("Looking for someone to fix our cold email deliverability")
    # la QUESTION posée au FILTER (pas seulement son prompt système) couvre la croissance B2B
    assert "design, rédaction, génération de leads, cold email, CRM) ?" in seen["openai"][0]
