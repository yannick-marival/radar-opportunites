"""
Fixtures communes.

- Chaque test tourne sur une base SQLite temporaire (jamais le vrai leads.db).
- Le réseau est bloqué: requests, urllib, DuckDuckGo, Apify et google-genai lèvent une erreur
  si un test oublie de les simuler.
- En fin de session, on vérifie que le vrai leads.db n'a pas bougé.
"""
import hashlib
import os
import sys
import threading

import pytest

# Avant tout import du projet: config.py appelle load_dotenv() à l'import.
# Les tests ne doivent jamais charger les vraies clés de .env.
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

REAL_DB = os.path.join(ROOT, "leads.db")


def _fingerprint(path):
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest(), os.path.getmtime(path)


@pytest.fixture(scope="session", autouse=True)
def real_db_untouched():
    before = _fingerprint(REAL_DB)
    yield
    assert _fingerprint(REAL_DB) == before, "Un test a modifié le vrai leads.db"


class NetworkBlocked(AssertionError):
    pass


def _blocked(*args, **kwargs):
    raise NetworkBlocked(f"Appel réseau interdit en test: {args[:1]}")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    import config
    import database
    import ai_qualifier

    # Clés factices: jamais les vraies clés de .env (ni relecture de .env)
    import dotenv
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    for var in ("GROQ_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.setenv(var, "test-key")
    for var in ("FILTER_PROVIDERS", "QUALIFIER_PROVIDERS", "AUDITOR_PROVIDERS", "GEMINI_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(config, "APIFY_TOKEN", "")
    monkeypatch.setattr(config, "REDDIT_CLIENT_ID", "")      # jamais d'identifiants Reddit réels
    monkeypatch.setattr(config, "REDDIT_CLIENT_SECRET", "")
    monkeypatch.setattr(config, "TRENDS_REDDIT_VIA_APIFY", False)  # repli payant: opt-in par test
    monkeypatch.setattr(config, "TRENDS_X_VIA_APIFY", False)
    # Kits de lancement: jamais dans le vrai dossier launches/, et désactivés sauf dans
    # les tests qui les réactivent (sinon chaque produit noté 9 appellerait le LLM)
    monkeypatch.setattr(config, "LAUNCHES_DIR", str(tmp_path / "launches"))
    monkeypatch.setattr(config, "LAUNCH_MIN_SCORE", 11)
    # Recherche de prix DuckDuckGo désactivée sauf dans les tests qui la réactivent
    monkeypatch.setattr(config, "PRICE_LOOKUP", False)
    # Voix off MP3 (edge-tts, réseau) désactivée sauf dans les tests qui la réactivent
    monkeypatch.setattr(config, "VOICE_OVER_AUDIO", False)
    # Vitrine par défaut fictive: jamais le vrai lien personnel dans les tests
    monkeypatch.setattr(config, "DEFAULT_STOREFRONT_URL", "https://beacons.ai/test-vitrine")
    # Jamais les vrais liens d'affiliation personnels: affiliates.json absent, modèle commité
    monkeypatch.setattr(config, "AFFILIATES_PATH", str(tmp_path / "affiliates.json"))
    monkeypatch.setattr(config, "AFFILIATES_EXAMPLE_PATH", os.path.join(ROOT, "affiliates.example.json"))

    db_path = str(tmp_path / "test_leads.db")
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(database, "_thread_local", threading.local())
    monkeypatch.setattr(ai_qualifier, "_llm_client", None)

    # Réseau bloqué
    import requests
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests.Session, "request", _blocked)
    import scrapers
    monkeypatch.setattr(scrapers, "DDGS", _blocked)
    monkeypatch.setattr(scrapers, "ApifyClient", _blocked)  # jamais de run Apify payant
    scrapers.reset_run_stats()  # compteurs du passage propres à chaque test
    import budget
    budget.reset_session()  # coût Apify du passage propre à chaque test
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", _blocked)  # Telegram e-commerce (urllib)
    monkeypatch.setattr(config, "DDG_RETRY_PAUSE", 0)
    import llm_client
    monkeypatch.setattr(llm_client.genai, "Client", _blocked)

    # Pas d'attente réelle
    import time
    monkeypatch.setattr(time, "sleep", lambda *_: None)

    yield db_path
