"""Usine de lancement (lot 4): kits launches/ par type d'opportunité, garde-fous (pas d'URL,
pas de preuve sociale inventée, mention affiliée), fichiers jamais écrasés, branchement dans
--trends et --ecommerce. Dossier launches/ et base temporaires (conftest), aucun réseau."""
import io
import json
import os
import sqlite3
import urllib.request
from datetime import date, datetime, timedelta, timezone

import pytest

import config
import database
import ecommerce
import ecommerce_telegram
import launchpad
import llm_client
import trends
from launchpad import TYPE_SAAS, TYPE_SHOP, parse_kit
from llm_client import LLMClient, LLMResponse, TYPE_AFFILIATION

TODAY = date(2026, 11, 25)
ITEM = {"score": 8, "name": "Poêle en fonte", "opportunity_type": TYPE_AFFILIATION, "keyword": "cast iron skillet",
        "keyword_fr": "poêle en fonte", "demand_signal": "On demande où l'acheter.",
        "unit_economics": "Commission 3-5 % sur 40 $", "arbitrage_ch_fr": "Peu de contenu francophone (hypothèse)",
        "risks": "aucun", "script_hook": "Cette poêle a 20 ans", "script_demo": "Un œuf glisse"}
AFFILIATE = {"url": "https://beacons.ai/moi#cuisine", "label": "Cuisine", "matched": "skillet", "demo": False}


@pytest.fixture
def kits_on(monkeypatch):
    monkeypatch.setattr(config, "LAUNCH_MIN_SCORE", 7)


def _kit(kind, **change):
    kit = json.loads(json.dumps(launchpad.demo_kit(kind)))
    kit.update(change)
    return kit


# --- Validation des textes --------------------------------------------------------------

@pytest.mark.parametrize("kind", [TYPE_AFFILIATION, TYPE_SHOP, TYPE_SAAS])
def test_demo_kits_are_valid(kind):
    assert parse_kit(kind, json.dumps(launchpad.demo_kit(kind))) == launchpad.demo_kit(kind)


@pytest.mark.parametrize("kind, change", [
    (TYPE_SHOP, {"headline": "Voir https://exemple.ch"}),
    (TYPE_SHOP, {"problem": "Sur www.exemple.ch"}),
    (TYPE_SHOP, {"headline": "**Génial**"}),
    (TYPE_SHOP, {"benefits": ["A", "B", "Déjà 1000 clients satisfaits"]}),
    (TYPE_SHOP, {"demonstration": "Note ★★★★★"}),
    (TYPE_SHOP, {"faq": [{"question": "Q ?", "answer": "Stock limité, commandez vite"}] * 3}),
    (TYPE_SHOP, {"headline": "Le best-seller de l'année"}),
    (TYPE_SHOP, {"problem": "Lisez les avis clients"}),
    (TYPE_SAAS, {"waitlist_subheadline": "Offre expire ce soir"}),
    (TYPE_SAAS, {"success_metric": "Témoignage de Marie"}),
    (TYPE_SHOP, {"headline": "  "}),
    (TYPE_SHOP, {"benefits": ["A", "B"]}),
    (TYPE_SHOP, {"cta_label": "x" * 41}),
    (TYPE_SHOP, {"ads": [{"angle": a, "headline": "T", "primary_text": "P"} for a in ("Statut", "Douleur", "Urgence")]}),
    (TYPE_SHOP, {"ads": [{"angle": "Douleur", "headline": "T", "primary_text": "P"}] * 3}),
    (TYPE_AFFILIATION, {"x_post": "x" * 281}),
    (TYPE_AFFILIATION, {"x_post": "Super poêle, lien en bio"}),
    (TYPE_AFFILIATION, {"scripts": [{"hook": "h", "demonstration": "d", "cta": "Lien en bio"}] * 3}),
    (TYPE_AFFILIATION, {"scripts": [{"hook": "h", "demonstration": "d", "cta": "Lien affilié en bio"}] * 2}),
    (TYPE_AFFILIATION, {"hashtags_fr": ["#a", "#b"]}),
    (TYPE_SAAS, {"waitlist_benefits": ["A", "B"]}),
    (TYPE_SAAS, {"core_features": ["A", "B"]}),
])
def test_kit_guardrails(kind, change, capsys):
    assert parse_kit(kind, json.dumps(_kit(kind, **change))) is None
    assert "Kit de lancement" in capsys.readouterr().out


def test_kit_refusal_names_the_forbidden_claim(capsys):
    parse_kit(TYPE_SHOP, json.dumps(_kit(TYPE_SHOP, headline="Dernières pièces disponibles")))
    assert "preuve sociale inventée ou fausse urgence (dernières pièces)" in capsys.readouterr().out


def test_unknown_type_or_empty_answer():
    assert parse_kit("Dropshipping", json.dumps(_kit(TYPE_SHOP))) is None
    assert parse_kit(TYPE_SHOP, None) is None and parse_kit(TYPE_SHOP, "pas du json") is None


def test_kit_prompt_states_the_rules():
    for kind in (TYPE_AFFILIATION, TYPE_SHOP, TYPE_SAAS):
        prompt = launchpad.kit_prompt(kind)
        assert "AUCUNE URL" in prompt and "Aucune preuve sociale inventée" in prompt and "Aucune fausse urgence" in prompt
    assert '"Douleur", "Statut", "Urgence"' in launchpad.kit_prompt(TYPE_SHOP)
    assert "SIGNALE le lien affilié" in launchpad.kit_prompt(TYPE_AFFILIATION)


def test_brief_has_the_analysis_but_no_link_or_handle():
    text = launchpad.brief({**ITEM, "url": "https://www.tiktok.com/@secret_handle/video/1"})
    assert "OPPORTUNITÉ: Poêle en fonte" in text and "MOTS-CLÉS: cast iron skillet, poêle en fonte" in text
    assert "secret_handle" not in text and "http" not in text


# --- Fichiers ------------------------------------------------------------------------------

@pytest.mark.parametrize("name, expected", [
    ("Poêle en fonte « durable » !", "poele-en-fonte-durable"),
    ("", "opportunite"), ("???", "opportunite"),
    ("a" * 80, "a" * 50),
])
def test_slug(name, expected):
    assert launchpad.slug(name) == expected


def test_affiliation_kit_file(isolated):
    paths = launchpad.write_kit(ITEM, _kit(TYPE_AFFILIATION), AFFILIATE, today=TODAY)
    assert paths == [os.path.join(config.LAUNCHES_DIR, "2026-11-25_poele-en-fonte_affiliation.md")]
    text = open(os.path.join(config.LAUNCHES_DIR, "2026-11-25_poele-en-fonte_affiliation.md"), encoding="utf-8").read()
    assert "Lien vitrine à mettre en bio : https://beacons.ai/moi#cuisine\n" in text
    assert "https://www.amazon.com/s?k=cast+iron+skillet" in text
    assert text.count("## Script ") == 3 and "FR : #demo #astuce #maison" in text
    assert "jamais de lien Amazon brut en DM" in text


def test_files_are_never_overwritten():
    first = launchpad.write_kit(ITEM, _kit(TYPE_AFFILIATION), today=TODAY)
    second = launchpad.write_kit(ITEM, _kit(TYPE_AFFILIATION), today=TODAY)
    assert first != second and second[0].endswith("2026-11-25_poele-en-fonte-2_affiliation.md")
    assert len(os.listdir(config.LAUNCHES_DIR)) == 2


def test_shop_page_is_escaped_aida_without_invented_social_proof():
    item = {**ITEM, "opportunity_type": TYPE_SHOP}
    kit = _kit(TYPE_SHOP, headline="Range <script>alert(1)</script> & vite")
    shop, ads = launchpad.write_kit(item, kit, AFFILIATE, today=TODAY)
    assert shop.endswith("_shop.html") and ads.endswith("_ads.md")
    page = open(os.path.join(launchpad.PROJECT_DIR, shop), encoding="utf-8").read()
    assert page.startswith("<!doctype html>") and 'name="viewport"' in page
    assert "<script>" not in page and "Range &lt;script&gt;alert(1)&lt;/script&gt; &amp; vite" in page
    assert page.count('href="https://beacons.ai/moi#cuisine" rel="sponsored noopener"') == 2
    assert "Lien affilié : je peux toucher une commission" in page
    assert "Ne jamais inventer d'avis" in page and "Questions fréquentes" in page
    text = open(os.path.join(launchpad.PROJECT_DIR, ads), encoding="utf-8").read()
    assert [line for line in text.splitlines() if line.startswith("## ")] == \
        ["## Angle Douleur", "## Angle Statut", "## Angle Urgence"]


@pytest.mark.parametrize("affiliate", [None, {"url": "javascript:alert(1)", "label": "x"}])
def test_shop_page_without_a_safe_link_has_a_placeholder(affiliate):
    shop, _ = launchpad.write_kit({**ITEM, "opportunity_type": TYPE_SHOP}, _kit(TYPE_SHOP), affiliate, today=TODAY)
    page = open(os.path.join(launchpad.PROJECT_DIR, shop), encoding="utf-8").read()
    assert 'href="#"' in page and "remplacez « # » par votre lien de vente" in page
    assert "javascript" not in page and "commission" not in page


def test_saas_kit_files():
    item = {**ITEM, "opportunity_type": TYPE_SAAS, "name": "Relance de factures"}
    mvp, waitlist = launchpad.write_kit(item, _kit(TYPE_SAAS, core_features=["Import CSV", "Relance", "Suivi"]),
                                        today=TODAY)
    assert mvp.endswith("2026-11-25_relance-de-factures_mvp_prompt.md") and waitlist.endswith("_waitlist.html")
    prompt = open(os.path.join(launchpad.PROJECT_DIR, mvp), encoding="utf-8").read()
    assert "- Import CSV" in prompt and "nLPD" in prompt and "aucun secret" in prompt
    assert "Demande observée : On demande où l'acheter." in prompt
    page = open(os.path.join(launchpad.PROJECT_DIR, waitlist), encoding="utf-8").read()
    assert '<form class="box" action="#" method="post"' in page and 'type="email"' in page
    assert page.count("action=") == 3                        # le formulaire et les deux consignes
    assert "Tant que action=\"#\", rien n'est envoyé" in page and "Responsable du traitement" in page


def test_unknown_type_writes_nothing():
    assert launchpad.write_kit({**ITEM, "opportunity_type": "Autre"}, {}, today=TODAY) == []
    assert not os.path.exists(config.LAUNCHES_DIR)


def test_relative_launches_dir_is_resolved_from_the_project(monkeypatch):
    monkeypatch.setattr(config, "LAUNCHES_DIR", "launches")
    assert launchpad.launches_dir() == os.path.join(launchpad.PROJECT_DIR, "launches")


def test_paths_are_relative_inside_the_project_and_absolute_outside(monkeypatch, tmp_path):
    monkeypatch.setattr(launchpad, "PROJECT_DIR", str(tmp_path / "projet"))
    monkeypatch.setattr(config, "LAUNCHES_DIR", "launches")
    assert launchpad.write_kit(ITEM, _kit(TYPE_AFFILIATION), today=TODAY) == \
        [os.path.join("launches", "2026-11-25_poele-en-fonte_affiliation.md")]
    monkeypatch.setattr(config, "LAUNCHES_DIR", str(tmp_path / "ailleurs"))
    assert launchpad.write_kit(ITEM, _kit(TYPE_AFFILIATION), today=TODAY) == \
        [str(tmp_path / "ailleurs" / "2026-11-25_poele-en-fonte_affiliation.md")]


def test_launches_folder_is_ignored_by_git_and_settings():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".gitignore"), encoding="utf-8") as f:
        assert "launches/" in [line.strip() for line in f]
    import subprocess, sys
    code = ("import dotenv; dotenv.load_dotenv = lambda *a, **k: False; import config; "
            "print(config.LAUNCHES_DIR, config.LAUNCH_MIN_SCORE)")
    clean = {k: v for k, v in os.environ.items() if not k.startswith("LAUNCH")}
    run = lambda env: subprocess.run([sys.executable, "-c", code], cwd=root, env={**clean, **env},
                                     capture_output=True, text=True, check=True).stdout.strip()
    assert run({}) == "launches 7"
    assert run({"LAUNCHES_DIR": "/tmp/kits", "LAUNCH_MIN_SCORE": "8"}) == "/tmp/kits 8"


# --- Génération -------------------------------------------------------------------------------

class FakeClient:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def generate_json(self, system, user, parse, label):
        self.calls.append((system, user, label))
        return parse(self.answer)


def test_create_kit_below_the_threshold_or_unknown_type_calls_nothing(kits_on):
    client = FakeClient(json.dumps(_kit(TYPE_AFFILIATION)))
    assert launchpad.create_kit({**ITEM, "score": 6}, client) == []
    assert launchpad.create_kit({**ITEM, "opportunity_type": ""}, client) == []
    assert client.calls == []


def test_create_kit_generates_paces_and_writes(kits_on, monkeypatch, capsys):
    pauses = []
    monkeypatch.setattr(launchpad.time, "sleep", pauses.append)
    client = FakeClient(json.dumps(_kit(TYPE_AFFILIATION)))
    paths = launchpad.create_kit(ITEM, client, AFFILIATE)
    assert len(paths) == 1 and os.path.isfile(os.path.join(launchpad.PROJECT_DIR, paths[0]))
    system, user, label = client.calls[0]
    assert "AUCUNE URL" in system and "OPPORTUNITÉ: Poêle en fonte" in user and label == "Kit de lancement"
    assert pauses == [config.ECOMMERCE_LLM_MIN_INTERVAL_SECS]
    assert "🚀 Kit de lancement:" in capsys.readouterr().out


def test_create_kit_failure_writes_nothing(kits_on):
    assert launchpad.create_kit(ITEM, FakeClient(json.dumps(_kit(TYPE_AFFILIATION, x_post="sans mention")))) == []
    assert not os.path.exists(config.LAUNCHES_DIR)


def test_create_kit_write_error_is_not_fatal(kits_on, monkeypatch, capsys):
    def broken(*a, **k):
        raise PermissionError("lecture seule")
    monkeypatch.setattr(launchpad, "write_kit", broken)
    assert launchpad.create_kit(ITEM, FakeClient(json.dumps(_kit(TYPE_AFFILIATION)))) == []
    assert "Kit de lancement non écrit (PermissionError)" in capsys.readouterr().out


def test_create_kit_dry_run_uses_the_demo_without_any_call(kits_on):
    client = FakeClient("{}")
    assert len(launchpad.create_kit({**ITEM, "opportunity_type": TYPE_SAAS}, client, dry_run=True)) == 2
    assert client.calls == []


def test_generate_json_retries_once_then_next_provider(monkeypatch):
    answers = ["pas du json", json.dumps(_kit(TYPE_SAAS))]
    calls = []

    def fake(self, provider, messages, response_format=None):
        calls.append(response_format)
        return LLMResponse(answers[len(calls) - 1], "m", "groq", 0, 0.0)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake)
    result = LLMClient().generate_json("s", "u", lambda c: parse_kit(TYPE_SAAS, c), "Kit de lancement")
    assert result == launchpad.demo_kit(TYPE_SAAS) and calls == [{"type": "json_object"}] * 2


def test_generate_json_gives_up_after_two_invalid_answers_and_respects_the_cap(monkeypatch):
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:openai/gpt-oss-120b")
    calls = []
    monkeypatch.setattr(LLMClient, "_call_openai_compatible",
                        lambda self, *a, **k: calls.append(1) or LLMResponse("{}", "m", "groq", 0, 0.0))
    assert LLMClient().generate_json("s", "u", lambda c: None, "Kit") is None and len(calls) == 2
    client = LLMClient()
    client.total_cost = client.max_cost_per_run
    assert client.generate_json("s", "u", lambda c: {"ok": 1}, "Kit") is None and len(calls) == 2


def test_kit_section_and_paths():
    text = launchpad.kit_section(["launches/a_mvp_prompt.md", "launches/a_waitlist.html", "launches/<b>_ads.md"])
    assert text.startswith("📁 <b>Kit complet :</b>")
    assert '<code>claude "$(cat launches/a_mvp_prompt.md)"</code>' in text
    assert "Ouvrir dans le navigateur : <code>launches/a_waitlist.html</code>" in text
    assert "<code>launches/&lt;b&gt;_ads.md</code>" in text
    assert launchpad.kit_section([]) == ""
    assert launchpad.decode_paths('["a", 1]') == ["a"]
    assert launchpad.decode_paths("{}") == [] and launchpad.decode_paths("pas du json") == []
    assert launchpad.decode_paths(None) == []


# --- Branchement dans les pipelines ----------------------------------------------------------------

class FakeTelegram:
    def __init__(self):
        self.texts = []

    def __call__(self, request, timeout=None):
        payload = json.loads(request.data)
        if "text" in payload:
            self.texts.append(payload["text"])
        return io.BytesIO(json.dumps({"ok": True, "result": []}).encode())


def _fake_generate(monkeypatch, kind):
    monkeypatch.setattr(LLMClient, "generate_json",
                        lambda self, system, user, parse, label: parse(json.dumps(launchpad.demo_kit(kind))))


def test_trends_pass_writes_the_kit_and_mentions_it_on_telegram(kits_on, monkeypatch):
    import test_trends as tt
    fake = tt.FakeWeb(reddit={("BuyItForLife", "hot"): [tt._reddit("1pan01")]}, suggest={"us": ["a"]})
    monkeypatch.setattr(config, "REDDIT_CLIENT_ID", "id")
    monkeypatch.setattr(config, "REDDIT_CLIENT_SECRET", "secret")
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["BuyItForLife"])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", [])
    monkeypatch.setattr(config, "TRENDS_HN_LISTS", [])
    monkeypatch.setattr(trends.requests, "get", fake)
    monkeypatch.setattr(trends.requests, "post", fake.post)
    monkeypatch.setattr(LLMClient, "qualify_trend", lambda self, text, kind: dict(tt.ANALYSIS))
    _fake_generate(monkeypatch, TYPE_AFFILIATION)
    telegram = FakeTelegram()
    monkeypatch.setattr(urllib.request, "urlopen", telegram)
    trends.run_trends()
    files = os.listdir(config.LAUNCHES_DIR)
    assert len(files) == 1 and files[0].endswith("_poele-en-fonte_affiliation.md")
    with database.get_db() as conn:
        stored = json.loads(conn.execute("SELECT launch_kit FROM trends").fetchone()["launch_kit"])
    assert stored[0].endswith(files[0])
    assert "📁 <b>Kit complet :</b>" in telegram.texts[0] and files[0] in telegram.texts[0]


def test_ecommerce_pass_writes_the_kit(kits_on, monkeypatch):
    import test_ecommerce as te
    now = datetime.now(timezone.utc)
    video = te._video("7000000000000000001")
    video["createTimeISO"] = (now - timedelta(days=1)).isoformat()
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    fake = te.FakeApify(videos=[video], comments={"c7000000000000000001": [{"text": "link?"}, {"text": "price?"}]})
    monkeypatch.setattr(ecommerce.scrapers, "ApifyClient", fake)
    monkeypatch.setattr(LLMClient, "qualify_product", lambda self, text, rejected=None:
                        {**te.ANALYSIS, "opportunity_type": TYPE_SHOP})
    _fake_generate(monkeypatch, TYPE_SHOP)
    telegram = FakeTelegram()
    monkeypatch.setattr(urllib.request, "urlopen", telegram)
    ecommerce.run_ecommerce()
    assert sorted(f.rsplit("_", 1)[1] for f in os.listdir(config.LAUNCHES_DIR)) == ["ads.md", "shop.html"]
    with database.get_db() as conn:
        assert len(json.loads(conn.execute("SELECT launch_kit FROM ecommerce_products").fetchone()["launch_kit"])) == 2
    assert "Ouvrir dans le navigateur" in telegram.texts[0]


def test_no_kit_when_generation_fails_and_the_card_is_still_sent(kits_on, monkeypatch):
    database.init_database()
    monkeypatch.setattr(LLMClient, "generate_json", lambda *a, **k: None)
    paths = launchpad.create_kit({**ITEM}, LLMClient())
    assert paths == [] and not os.path.exists(config.LAUNCHES_DIR)


@pytest.mark.parametrize("run", [trends.run_trends, ecommerce.run_ecommerce])
def test_dry_runs_write_demo_kits_only_in_a_temporary_folder(kits_on, monkeypatch, isolated, capsys, run):
    def forbidden(*a, **k):
        raise AssertionError("aucun appel en dry-run")
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    monkeypatch.setattr(LLMClient, "generate_json", forbidden)
    launches = config.LAUNCHES_DIR
    run(dry_run=True)
    assert "🚀 Kit de lancement:" in capsys.readouterr().out
    assert not os.path.exists(launches) and config.LAUNCHES_DIR == launches and not os.path.exists(isolated)


def test_old_databases_get_an_empty_launch_kit(isolated):
    database.init_database()
    with database.get_db() as conn:
        for table in ("ecommerce_products", "trends"):
            columns = {r["name"]: r["dflt_value"] for r in conn.execute(f"PRAGMA table_info({table})")}
            assert columns["launch_kit"] == "'[]'"
    with pytest.raises(ValueError):
        database.set_launch_kit("opportunities", "x", [])


def test_product_card_shows_the_kit():
    product = {**ecommerce_telegram.DEMO_PRODUCT, "launch_kit": json.dumps(["launches/x_shop.html"])}
    text = ecommerce_telegram.format_product_message(product)
    assert "Ouvrir dans le navigateur : <code>launches/x_shop.html</code>" in text
    assert "Kit complet" in text
    assert "Kit complet" not in ecommerce_telegram.format_product_message(ecommerce_telegram.DEMO_PRODUCT)
