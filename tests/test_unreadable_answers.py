"""Réponse vide, illisible ou autre que oui/non = erreur (post non marqué vu), FILTER et QUALIFIER."""
from types import SimpleNamespace

import pytest

import ai_qualifier
import database
import llm_client
from llm_client import LLMClient, parse_yes_no

TEXT = "Any good alternative to Notion for a small team?"


@pytest.mark.parametrize("content,expected", [
    ("oui", True), ("Oui.", True), ("**Yes**", True), ("yes, clearly", True),
    ("non", False), ("Non !", False), ("NO", False),
    ("", None), ("   ", None), ("peut-être", None), ("not sure", None),
    ("La réponse est oui", None), ("nonsense", None), (None, None),
])
def test_parse_yes_no(content, expected):
    assert parse_yes_no(content) is expected


def _groq(monkeypatch, contents):
    answers = list(contents)

    def fake_post(url, headers, json, timeout):
        body = {"choices": [{"message": {"content": answers.pop(0) if answers else ""}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)


@pytest.mark.parametrize("content", ["", "peut-être", "La réponse est oui"])
def test_unreadable_filter_answer_is_an_error_not_a_rejection(monkeypatch, content):
    _groq(monkeypatch, [content])
    assert LLMClient().filter(TEXT) is None


@pytest.mark.parametrize("content", ["", "je ne sais pas"])
def test_unreadable_filter_answer_does_not_mark_post_seen(monkeypatch, content):
    database.init_database()
    _groq(monkeypatch, [content, "non"])
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:9") is None
    assert not database.is_seen("x:9")
    # passage suivant: rejugé, cette fois « non » lisible -> marqué vu
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:9") is None
    assert database.is_seen("x:9")


@pytest.mark.parametrize("content", ["", "pas du json", '{"score": "8"}'])
def test_unreadable_qualifier_answer_does_not_mark_post_seen(monkeypatch, content):
    database.init_database()
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "gemini:gemini-2.5-flash")  # la réponse simulée est bien lue
    monkeypatch.setattr(LLMClient, "filter", lambda self, text: True)
    monkeypatch.setattr(LLMClient, "_call_gemini",
                        lambda self, *a, **k: llm_client.LLMResponse(content, "m", "gemini", 0, 0.0))
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:10") is None
    assert not database.is_seen("x:10")


def test_unreadable_answer_falls_back_to_next_filter_provider(monkeypatch):
    """Réponse illisible du premier fournisseur: on essaie le suivant de la cascade."""
    monkeypatch.setenv("FILTER_PROVIDERS", "groq:openai/gpt-oss-20b,groq:openai/gpt-oss-120b")
    _groq(monkeypatch, ["", "oui"])
    assert LLMClient().filter(TEXT) is True
