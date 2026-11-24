"""Cohérence du QUALIFIER, raisons des rejets, « À vérifier » au lieu d'un rejet
définitif pour une non-opportunité notée >= 6, requêtes prioritaires."""
import json
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import database
import llm_client
import radar
import scrapers
from llm_client import LLMClient, LLMResponse, parse_qualification
from tests.test_llm_client import VALID

SERVICE = {**VALID, "monetization_type": "Prestation", "niche": "Demande de prestation",
           "reason": "demande de scraper Python, dans le profil"}
OUT = {**SERVICE, "is_opportunity": False, "reason": "boutique Shopify complète, hors profil"}


# --- 1. Cohérence ------------------------------------------------------------
@pytest.mark.parametrize("score,valid", [(1, True), (4, True), (5, False), (8, False), (10, False)])
def test_non_opportunity_must_score_1_to_4(score, valid, capsys):
    result = parse_qualification(json.dumps({**OUT, "score": score}))
    assert (result is not None) is valid
    if not valid:
        assert f"verdict incohérent: is_opportunity=false avec un score de {score}/10" in capsys.readouterr().out


def test_reason_is_required():
    assert parse_qualification(json.dumps({k: v for k, v in SERVICE.items() if k != "reason"})) is None


def _scripted_qualifier(monkeypatch, answers, providers="groq:openai/gpt-oss-120b"):
    calls = []

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        calls.append(provider.model)
        return LLMResponse(content=json.dumps(answers.pop(0)), model=provider.model,
                           provider="groq", tokens_used=0, cost_usd=0.0)

    monkeypatch.setenv("QUALIFIER_PROVIDERS", providers)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    return calls


def test_inconsistent_answer_is_retried(monkeypatch):
    calls = _scripted_qualifier(monkeypatch, [{**OUT, "score": 8}, {**OUT, "score": 3}])
    assert LLMClient().qualify("need a shopify store", "X", "n")["score"] == 3
    assert len(calls) == 2


def test_inconsistent_answer_falls_back_to_next_provider(monkeypatch):
    calls = _scripted_qualifier(monkeypatch, [{**OUT, "score": 8}] * 2 + [SERVICE],
                                "groq:openai/gpt-oss-120b,groq:openai/gpt-oss-20b")
    assert LLMClient().qualify("need a scraper", "X", "n") == SERVICE
    assert calls == ["openai/gpt-oss-120b"] * 2 + ["openai/gpt-oss-20b"]


def test_always_inconsistent_with_score_6_or_more_is_flagged(monkeypatch):
    _scripted_qualifier(monkeypatch, [{**OUT, "score": 8}, {**OUT, "score": 7}])
    result = LLMClient().qualify("need a shopify store", "X", "n")
    assert result["inconsistent"] is True and result["score"] == 7


def test_always_inconsistent_with_score_5_fails_closed(monkeypatch):
    _scripted_qualifier(monkeypatch, [{**OUT, "score": 5}] * 2)
    assert LLMClient().qualify("need a shopify store", "X", "n") is None


# --- 2 et 3. Passage complet: raisons, « À vérifier », rapport ----------------
TWEETS = {
    "scraper": "x:1861234567890123401",
    "shopify": "x:1861234567890123402",
    "vague": "x:1861234567890123403",
    "promo": "x:1861234567890123404",
    "five": "x:1861234567890123405",
}


class FakeDDGS:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return [{"href": f"https://x.com/u/status/{tid.split(':')[1]}", "body": f"[{name}] post text long enough"}
                for name, tid in TWEETS.items()]


QUALIFIER_ANSWERS = {
    "scraper": SERVICE,
    "shopify": {**OUT, "score": 8},                       # incohérent à chaque essai
    "vague": {**OUT, "score": 3, "reason": "pas de demande, avis de @carol sur https://spam.example.com " + "z" * 200},
    "five": {**OUT, "score": 5},                          # incohérent, score 5: fail closed
}


@pytest.fixture
def full_run(monkeypatch):
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:openai/gpt-oss-120b")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS())
    telegram = []

    def fake_post(url, json=None, headers=None, timeout=None):
        if "api.telegram.org" in url:
            telegram.append(json["text"])
            return SimpleNamespace(status_code=200, json=lambda: {"ok": True})
        system, last = json["messages"][0]["content"], json["messages"][-1]["content"]
        name = last.split("[", 1)[1].split("]", 1)[0] if "[" in last else ""
        if "Réponds par 'oui' ou 'non'" in last:
            content = "non — autopromotion de @bob, voir bob.example.com" if name == "promo" else "oui — demande claire"
        elif "ROUTE « Prestation »" in system:
            content = globals()["json_dumps"](QUALIFIER_ANSWERS[name])
        else:
            content = "8"   # AUDITOR
        body = {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 0, "total_tokens": 10}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(requests, "post", fake_post)
    return telegram


json_dumps = json.dumps


def _seen(db):
    with sqlite3.connect(db) as conn:
        return {r[0]: (r[1], r[2]) for r in conn.execute("SELECT external_id, verdict, reason FROM seen_posts")}


def _opps(db):
    with sqlite3.connect(db) as conn:
        return {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT external_id, status, review_reason FROM opportunities")}


def test_full_run_reasons_review_and_report(full_run, isolated, capsys):
    radar.run_radar(dry_run=False)
    out = capsys.readouterr().out
    seen, opps = _seen(isolated), _opps(isolated)

    # Non-opportunité notée 8 à chaque essai: « À vérifier », jamais un rejet, pas d'alerte
    status, reason = opps[TWEETS["shopify"]]
    assert status == "À vérifier"
    assert reason == "QUALIFIER incohérent: 8/10 mais non-opportunité — boutique Shopify complète, hors profil"
    assert seen[TWEETS["shopify"]][0] == "review"
    assert len(full_run) == 1 and "Shopify" not in full_run[0]

    # Score 5 incohérent à chaque essai: fail closed, ni vu ni stocké
    assert TWEETS["five"] not in seen and TWEETS["five"] not in opps

    # Rejet du QUALIFIER: raison courte, sans pseudo ni lien, <= 120 caractères
    verdict, reason = seen[TWEETS["vague"]]
    assert verdict == "rejected_qualifier"
    assert reason.startswith("pas de demande, avis de @… sur [lien]")
    assert len(reason) == 120 and "@carol" not in reason and "http" not in reason
    assert "❌ QUALIFIER: rejeté (3/10) — pas de demande" in out
    assert "Score trop faible" not in out

    # Rejet du FILTER: raison gardée
    assert seen[TWEETS["promo"]] == ("rejected_filter", "autopromotion de @…, voir [lien]")
    assert "❌ Rejeté par FILTER — autopromotion de @…" in out

    # Rapport: chaque « À vérifier » avec sa raison
    assert "🔎 « À vérifier » ET REJETS NOTÉS ≥ 6" in out
    assert "8/10 « À vérifier »: QUALIFIER incohérent: 8/10 mais non-opportunité" in out


def test_high_score_rejection_is_reported_with_its_query(monkeypatch, capsys):
    """Garde-fou: si un rejet noté >= 6 arrivait quand même, il figure au rapport."""
    database.init_database()
    monkeypatch.setattr(LLMClient, "filter", lambda self, text: True)
    monkeypatch.setattr(LLMClient, "qualify", lambda self, *a: {**VALID, "is_opportunity": False, "score": 7,
                                                               "reason": "hors profil"})
    monkeypatch.setattr(ai_qualifier.time, "sleep", lambda s: None)
    ai_qualifier.HIGH_SCORE_REJECTS.clear()
    ai_qualifier.process_posts_batch([{"id": "x:9", "platform": "X", "text": "need a shopify store asap",
                                       "query": "q9", "url": "u"}], "n")
    assert ai_qualifier.HIGH_SCORE_REJECTS == [{"score": 7, "reason": "hors profil", "query": "q9"}]
    radar.REVIEWS.clear()
    radar.print_review_report()
    assert "rejet 'q9' 7/10: hors profil" in capsys.readouterr().out


# --- Migration d'une base existante -------------------------------------------
def test_existing_database_gets_reason_columns(isolated):
    with sqlite3.connect(isolated) as conn:
        conn.execute("CREATE TABLE seen_posts (external_id TEXT PRIMARY KEY, verdict TEXT NOT NULL, "
                     "first_seen DATETIME DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO seen_posts (external_id, verdict) VALUES ('x:1', 'rejected_filter')")
    database.init_database()
    with sqlite3.connect(isolated) as conn:
        assert "reason" in [r[1] for r in conn.execute("PRAGMA table_info(seen_posts)")]
        assert "review_reason" in [r[1] for r in conn.execute("PRAGMA table_info(opportunities)")]
        assert conn.execute("SELECT verdict, reason FROM seen_posts").fetchall() == [("rejected_filter", None)]


# --- 5 et 6. Rotation: Shopify retiré, requêtes prioritaires -----------------
def test_shopify_queries_removed():
    keywords = [q["keyword"].lower() for q in radar.build_query_list()]
    assert len(keywords) == 33
    assert not [k for k in keywords if "shopify" in k]
    assert "Shopify" not in llm_client.FILTER_SYSTEM and "Shopify" not in llm_client.FILTER_QUESTION


def test_priority_queries_first_then_rotation_resumes(monkeypatch, capsys):
    database.init_database()
    keywords = [q["keyword"] for q in radar.build_query_list()]
    database.set_state("priority_queries", json.dumps(keywords[-2:] + ["requête disparue"]))
    database.set_state("rotation_index", "3")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 4)
    played = []
    monkeypatch.setattr(radar, "collect_queries", lambda qs: played.append([q["keyword"] for q in qs]) or [])
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])

    radar.run_radar(dry_run=False)
    first = [k for batch in played for k in batch]
    assert first[:2] == keywords[-2:]                       # prioritaires d'abord
    assert sorted(first[2:]) == sorted(keywords[3:5])        # puis la rotation, là où elle était
    assert database.get_state("rotation_index") == "5"       # avancée des 2 seules places de rotation
    assert json.loads(database.get_state("priority_queries")) == []
    assert "⭐ Requêtes prioritaires: 2" in capsys.readouterr().out

    played.clear()
    radar.run_radar(dry_run=False)
    assert sorted(k for batch in played for k in batch) == sorted(keywords[5:9])
