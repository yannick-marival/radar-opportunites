"""Garde-fous en code après la qualification IA: marques protégées, sujets Google Trends
qui sont des noms de personnes, prix trop élevé pour l'achat impulsif. Base temporaire,
réseau simulé."""
import json

import pytest

import config
import database
import ecommerce
import ecommerce_telegram
import guardrails
import price_probe
import trends
from llm_client import LLMClient
from test_ecommerce import ANALYSIS as PRODUCT, _one_video_run, _product, apify, telegram  # noqa: F401
from test_google_trends import _gt_feed, _gt_item, _news
from test_trends import ANALYSIS as TREND, _real_pass_setup, web  # noqa: F401


# --- 1. Marques et licences protégées ----------------------------------------------

@pytest.mark.parametrize("texts, brand", [
    (["Figurine Spider-Man"], "Spider-Man"),
    (["spider man action figure"], "Spider-Man"),
    (["SPIDERMAN mug"], "Spider-Man"),
    (["Coque pour iPhone 17"], "iPhone"),
    (["cartes Pokemon"], "Pokémon"),                 # accent ignoré
    (["lampe", "Disney castle lamp"], "Disney"),     # n'importe quel champ
    (["Manette compatible console"], None),
    (["grape juice", "applesauce maker"], None),     # mot entier seulement
    ([], None),
])
def test_protected_brand(texts, brand):
    assert guardrails.protected_brand(texts) == brand


def test_accented_text_matches_a_brand_written_without_accent(monkeypatch):
    monkeypatch.setattr(config, "PROTECTED_BRANDS", ["Pokemon"])
    assert guardrails.protected_brand(["Cartes Pokémon rares"]) == "Pokemon"


def test_brand_list_covers_the_requested_licences():
    for brand in ("Disney", "Marvel", "Spider-Man", "Nintendo", "Apple"):
        assert brand in config.PROTECTED_BRANDS
    assert config.GUARD_BRAND_MAX_SCORE == 6 < config.TRENDS_ALERT_SCORE


def test_check_brand_caps_the_score_and_explains_the_risk(capsys):
    analysis = {"score": 8, "name": "Figurines", "keyword": "Spider-Man action figure", "risks": "aucun"}
    assert guardrails.check_brand(analysis, ["name", "keyword"]) == "Spider-Man"
    assert analysis["score"] == 6
    assert analysis["risks"].startswith("Marque ou licence protégée (Spider-Man)")
    assert "aucun" not in analysis["risks"]
    assert "note 8/10 plafonnée à 6/10" in capsys.readouterr().out


def test_check_brand_keeps_a_lower_score_and_the_existing_risks():
    analysis = {"score": 3, "product_name": "x", "search_keywords": ["lego set", "b", "c"], "risks": "Fragile."}
    guardrails.check_brand(analysis, ["product_name", "search_keywords"])
    assert analysis["score"] == 3 and analysis["risks"].endswith("uniquement. Fragile.")


def test_check_brand_leaves_generic_products_untouched():
    analysis = {"score": 9, "name": "Poêle en fonte", "keyword": "cast iron skillet", "risks": "aucun"}
    assert guardrails.check_brand(analysis, ["name", "keyword"]) is None
    assert analysis == {"score": 9, "name": "Poêle en fonte", "keyword": "cast iron skillet", "risks": "aucun"}


# --- 2. Sujet Google Trends = nom de personne --------------------------------------

@pytest.mark.parametrize("title, person", [
    ("tobey maguire", True), ("courtney b. vance", True), ("jean-luc picard", True), ("Christina Hänni", True),
    ("gta 6", False), ("davos", False), ("black friday", False), ("cyber monday deals", False),
    ("what time does the stock market close today", False),
])
def test_looks_like_person(title, person):
    assert guardrails.looks_like_person(title) is person


@pytest.mark.parametrize("context, capped", [
    ("- Tobey Maguire spotted at a premiere (Variety)", True),
    ("- Tobey Maguire Spider-Man figure now available for pre-order (IGN)", False),
    ("- Sortie du coffret collector (RTS)", False),
])
def test_person_topic_capped_without_an_explicit_product_release(context, capped):
    analysis = {"score": 8, "risks": "aucun"}
    assert guardrails.check_person_topic(analysis, "tobey maguire", context) is capped
    assert analysis["score"] == (6 if capped else 8)


def test_non_person_topic_is_untouched():
    analysis = {"score": 9, "risks": "aucun"}
    assert guardrails.check_person_topic(analysis, "gta 6", "- GTA 6 mission list") is False
    assert analysis == {"score": 9, "risks": "aucun"}


# --- 3. Prix au-dessus de l'achat impulsif -----------------------------------------

@pytest.mark.parametrize("text, price", [
    ("Commission 5 % sur 800 $ ≈ 40 $", 800.0), ("Commission 3-5 % sur 40 $, soit 1,2-2 $", 40.0),
    ("Vente à CHF 199.–, marge 20 CHF", 199.0), ("aucun chiffre", None),
])
def test_estimated_price(text, price):
    assert guardrails.estimated_price(text) == price


def test_french_dollar_suffix_is_now_read_as_usd():
    assert [(p["amount"], p["currency"]) for p in price_probe.extract_prices("sur 800 $ ≈ 40 $")] == [
        (800.0, "USD"), (40.0, "USD")]


@pytest.mark.parametrize("kind, economics, warned", [
    ("Affiliation Rapide", "Commission 5 % sur 800 $ ≈ 40 $", True),
    ("Affiliation Rapide", "Commission 5 % sur 150 $", False),            # 150 $ compris
    ("Affiliation Rapide", "Commission 5 % sur 40 $", False),
    ("E-commerce Physique", "Vente 800 $", False),                        # règle propre à l'affiliation
])
def test_price_warning(kind, economics, warned):
    text = guardrails.price_warning({"opportunity_type": kind, "unit_economics": economics})
    assert bool(text) is warned
    if warned:
        assert text.startswith("prix estimé ≈ 800 $, au-dessus de 150 $")
        assert "15-80 $" in text


def test_impulse_defaults():
    assert config.IMPULSE_PRICE_MAX_USD == 150 and config.IMPULSE_PRICE_RANGE_USD == "15-80 $"


def test_trend_card_shows_the_price_warning():
    trend = {**TREND, "external_id": "gnews:x", "source": "Google News", "community": "US", "kind": "produit",
             "url": "", "title": "t", "points": 0, "comments": 0, "arbitrage": trends.ARBITRAGE_UNKNOWN,
             "suggest_counts": {}, "unit_economics": "Commission 5 % sur 800 $ ≈ 40 $"}
    card = trends.format_trend_message(trend)
    risk = [line for line in card.split("\n") if "Risques" in line]
    assert len(risk) == 1 and risk[0].startswith("⚠️ Risques : ") and "prix estimé ≈ 800 $" in risk[0]
    assert "prix estimé" not in trends.format_trend_message({**trend, "unit_economics": "sur 40 $"})


def test_product_card_shows_the_price_warning():
    card = ecommerce_telegram.format_product_message(
        _product(opportunity_type="Affiliation Rapide", unit_economics="Commission 4 % sur 300 $"))
    risk = [line for line in card.split("\n") if "Risques" in line]
    assert len(risk) == 1 and "prix estimé ≈ 300 $" in risk[0]


# --- Passages complets ---------------------------------------------------------------

def test_trends_pass_caps_a_person_topic_and_a_brand_and_sends_nothing(monkeypatch, web):
    fake, texts, telegram = _real_pass_setup(monkeypatch, web)
    fake.reddit = {}
    fake.gtrends = {"US": _gt_feed(_gt_item("tobey maguire", "500+", news=[_news("Tobey Maguire at a gala")]))}
    monkeypatch.setattr(config, "LAUNCH_MIN_SCORE", 7)
    monkeypatch.setattr(LLMClient, "generate_json", lambda *a, **k: pytest.fail("pas de kit sous 7/10"))
    monkeypatch.setattr(LLMClient, "qualify_trend", lambda self, text, kind: {
        **TREND, "name": "Figurines de super-héros sous licence", "keyword": "Spider-Man action figure"})
    trends.run_trends()
    with database.get_db() as conn:
        row = dict(conn.execute("SELECT score, risks FROM trends").fetchone())
    assert row["score"] == 6
    assert "Marque ou licence protégée (Spider-Man)" in row["risks"]
    assert "nom de personne sans sortie produit explicite" in row["risks"]
    assert telegram.texts == []


def test_trends_pass_keeps_a_generic_event_product(monkeypatch, web):
    fake, _, telegram = _real_pass_setup(monkeypatch, web)
    fake.reddit = {}
    fake.gtrends = {"US": _gt_feed(_gt_item("black friday", "20000+", news=[_news("Best Black Friday deals")]))}
    monkeypatch.setattr(LLMClient, "qualify_trend", lambda self, text, kind: {
        **TREND, "name": "Multiprise connectée", "keyword": "smart power strip"})
    trends.run_trends()
    with database.get_db() as conn:
        # Note calculée (scoring.py): gain 10 (borne basse), panier 120, pic Google Trends -> 8,0
        assert conn.execute("SELECT score FROM trends").fetchone()[0] == 8
    assert len(telegram.texts) == 1


def test_ecommerce_pass_caps_a_branded_product(monkeypatch, apify, telegram):
    _one_video_run(apify, usageTotalUsd=0.05)
    branded = {**PRODUCT, "score": 9, "search_keywords": ["disney princess lamp", "b", "c"]}
    monkeypatch.setattr(LLMClient, "qualify_product", lambda self, text, rejected=None: dict(branded))
    sent = telegram()
    ecommerce.run_ecommerce()
    with database.get_db() as conn:
        row = dict(conn.execute("SELECT score, risks FROM ecommerce_products").fetchone())
    assert row["score"] == 6 and row["risks"].startswith("Marque ou licence protégée (Disney)")
    sends = [r for r in sent.requests if r["url"].endswith("/sendMessage")]
    assert not [r for r in sends if "Organiseur" in r["body"].get("text", "")]     # 6/10: aucune fiche


def test_football_clubs_and_leagues_are_protected():
    for text in ("Maillot FC Bayern 2026", "maillot du HSV", "Écharpe PSG", "Ballon Champions League",
                 "Maillot Real Madrid", "Paris Saint Germain", "Bundesliga"):
        assert guardrails.protected_brand([text]), text
    for text in ("Ballon de foot en cuir", "Arsenal de cuisine", "Série A de tournevis", "Liverpool en hiver"):
        assert guardrails.protected_brand([text]) is None, text


@pytest.mark.parametrize("field", ["voice_over", "availability_detail", "screen_text", "post_caption", "script_cta"])
def test_brand_only_in_the_video_pack_is_caught(field):
    for brand_fields in (trends.TREND_BRAND_FIELDS, ecommerce_telegram.PRODUCT_BRAND_FIELDS):
        analysis = {"score": 7, "name": "maillots de football officiels", "risks": "aucun",
                    field: "Fans HSV vs Bayern, maillots officiels"}
        assert guardrails.check_brand(analysis, brand_fields) == "Bayern" and analysis["score"] == 6


# --- Règle 7: gain minime ---------------------------------------------------------------

@pytest.mark.parametrize("economics, gain", [
    ("Commission 3-5 % sur 20 CHF, soit 0,6‑1 CHF de marge nette prudente par vente", 1.0),  # CD du 2026-11-28
    ("Commission 5 % sur 80 CHF, soit ~4 CHF par vente", 4.0),
    ("Vente 90 CHF, coût fournisseur ~45 CHF + port 5 CHF, marge nette prudente 30-35 CHF", 35.0),
    ("Commission 3-5 % sur 15 $, soit 0,5-0,75 $ par vente", 0.75),
    ("Commission 3-5 % sur 40 $", None),                 # pas de gain écrit: rien n'est inventé
    ("Commission sur 12 $, soit 8 % ≈ 0,96 $ par vente", 0.96),  # le pourcentage n'est pas un gain
    ("Inconnu: vérifier la commission, soit 1 $", None),
    ("", None),
])
def test_estimated_gain_reads_the_gain_per_sale(economics, gain):
    assert guardrails.estimated_gain(economics) == gain


@pytest.mark.parametrize("kind", ["Affiliation Rapide", "E-commerce Physique"])
def test_low_gain_caps_the_score(kind, capsys):
    analysis = {"score": 7, "opportunity_type": kind, "risks": "aucun",
                "unit_economics": "Commission 3-5 % sur 20 CHF, soit 0,6-1 CHF par vente"}
    assert guardrails.check_low_gain(analysis) and analysis["score"] == 6
    assert analysis["risks"].startswith("Gain estimé ≈ 1.00 par vente, sous 2 CHF")
    assert "note 7/10 plafonnée à 6/10" in capsys.readouterr().out


def test_low_gain_leaves_good_gains_other_types_and_unknowns_alone(monkeypatch):
    base = {"score": 8, "opportunity_type": "Affiliation Rapide", "risks": "aucun"}
    for economics in ("soit 2-2,5 $ par vente", "soit 2 CHF par vente", "Inconnu", "Commission 5 % sur 40 $"):
        analysis = {**base, "unit_economics": economics}
        assert not guardrails.check_low_gain(analysis) and analysis["score"] == 8, economics
    saas = {**base, "opportunity_type": "Micro-SaaS / Outil IA", "unit_economics": "soit 1 $ par client"}
    assert not guardrails.check_low_gain(saas) and saas["score"] == 8
    monkeypatch.setattr(config, "GUARD_MIN_GAIN_PER_SALE", 5.0)
    analysis = {**base, "unit_economics": "soit ~4 CHF par vente"}
    assert guardrails.check_low_gain(analysis) and analysis["score"] == 6


def test_both_pipelines_apply_the_low_gain_rule():
    import inspect
    assert "guardrails.check_low_gain(analysis)" in inspect.getsource(trends._trends_pass)
    assert "guardrails.check_low_gain(analysis)" in inspect.getsource(ecommerce)
