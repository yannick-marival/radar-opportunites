"""Pré-tri viral (viral_object_detector), garde-fou marge CFO, modèle d'affaires,
bouton « 📤 Publié », UTM de la vitrine et conversion du bilan hebdomadaire."""
import json
from datetime import datetime, timedelta, timezone

import pytest

import config
import database
import ecommerce
import ecommerce_telegram
import guardrails
import weekly_report
from llm_client import MODEL_PRICES_PER_M, LLMClient, parse_product
from viral_object_detector import (CONFIDENCE_HIGH, CONFIDENCE_MEDIUM, SocialPostMetrics,
                                   detect_viral_object_bulletproof as detect)
from test_ecommerce import ANALYSIS, ANALYSIS_RAW, _product, apify, telegram  # noqa: F401 (fixtures)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def _m(**extra):
    base = dict(platform="TikTok", title_or_caption="Magnetic cable organizer", age_hours=10,
                views=20000, likes=1000, shares=50, saves=50, comments_count=50, top_comments=[])
    return SocialPostMetrics(**{**base, **extra})


# --- Détecteur ----------------------------------------------------------------

@pytest.mark.parametrize("age", [720.1, 1000])
def test_freshness_lock_rejects_only_known_ages_over_30_days(age):
    result = detect(_m(age_hours=age, likes=50000, top_comments=["link?", "price?"]))
    assert result.is_candidate is False and result.reason == "plus de 720 h"


@pytest.mark.parametrize("age", [0, 72, 120, 500, 720])
def test_freshness_bounds_are_inclusive(age):
    assert detect(_m(age_hours=age, top_comments=["link?", "price?"])).is_candidate


@pytest.mark.parametrize("age", [None, -1, "x", float("nan"), float("inf")])
def test_unknown_or_invalid_age_is_kept_without_speed_signal(age):
    # 2026-12-01: une date absente des métadonnées Apify n'est plus un motif de rejet
    asked = detect(_m(age_hours=age, likes=50000, comments_count=50000, top_comments=["link?"]))
    assert asked.is_candidate and "virale" not in asked.reason and "Early-Bird" not in asked.reason
    # sans âge, la vitesse ne compte pas: une vidéo très likée mais muette reste écartée
    silent = detect(_m(age_hours=age, likes=50000, shares=0, saves=0, comments_count=50000))
    assert silent.is_candidate is False and silent.velocity_per_hour == 0


@pytest.mark.parametrize("caption", ["Breaking news: accident on the A1", "Best goals highlights",
                                     "Concert tonight", "Funny prank on my dad", "Politics meme", "War update"])
def test_noise_captions_are_rejected(caption):
    result = detect(_m(title_or_caption=caption, likes=50000, top_comments=["link?", "price?"]))
    assert result.is_candidate is False and result.reason.startswith("bruit")


@pytest.mark.parametrize("caption", ["Cheap but useful lamp", "A perfect match for your desk",
                                     "#couplegoals gift idea", "Newsletter holder"])
def test_noise_is_whole_words_and_skips_ambiguous_english(caption):
    assert detect(_m(title_or_caption=caption, top_comments=["link?", "price?"])).is_candidate


def test_bot_lock():
    bots = detect(_m(views=50000, likes=0, shares=0, saves=0, comments_count=0, top_comments=["link?", "price?"]))
    assert bots.is_candidate is False and "bots" in bots.reason
    assert detect(_m(views=49999, shares=0, saves=0, comments_count=0, top_comments=["link?", "price?"])).is_candidate
    assert detect(_m(views=50000, shares=1, saves=0, comments_count=0, top_comments=["link?", "price?"])).is_candidate


@pytest.mark.parametrize("likes, engagement, viral, early", [
    (4000, 480, True, False),     # 400 likes/h, 12 %
    (4000, 479, False, False),    # 11,98 %
    (8000, 4000, True, False),    # 800 likes/h, 50 %: virale, jamais Early-Bird
    (3990, 600, False, True),     # 399 likes/h: Early-Bird si >= 15 %
    (200, 30, False, True),       # 20 likes/h, 15 %
    (190, 100, False, False),     # 19 likes/h
    (200, 29, False, False),      # 14,5 %
])
def test_viral_and_early_bird_thresholds(likes, engagement, viral, early):
    # engagement en commentaires: le signal « partages » (>= 8 %) reste hors jeu
    result = detect(_m(age_hours=10, likes=likes, shares=0, saves=0, comments_count=engagement))
    assert result.is_candidate is (viral or early)
    if viral:
        assert "virale" in result.reason and "Early-Bird" not in result.reason
    if early:
        assert "Early-Bird" in result.reason


def test_one_buyer_question_is_enough_counted_once_per_comment():
    quiet = dict(likes=10, shares=0, saves=0, comments_count=2)
    assert detect(_m(**quiet, top_comments=["so cute", "nice"])).is_candidate is False
    single = detect(_m(**quiet, top_comments=["link? price? where to buy?"]))
    assert single.is_candidate and single.curiosity_hits == 1 and single.confidence == CONFIDENCE_MEDIUM
    assert detect(_m(**quiet, top_comments=["Link please", "how much??", "so cute"])).curiosity_hits == 2
    assert detect(_m(**quiet, top_comments=["c'est quoi le lien ?", "combien ?"])).curiosity_hits == 2


@pytest.mark.parametrize("shares, kept", [(50, True), (49, False)])
def test_share_ratio_of_5_percent_is_a_signal(shares, kept):
    # 100 likes/h et 4,9-5 % de propagation: ni virale ni Early-Bird, aucune question
    result = detect(_m(likes=1000, shares=shares, saves=0, comments_count=0))
    assert result.is_candidate is kept
    if kept:
        assert result.reason == "5% de partages par like"


@pytest.mark.parametrize("comment", ["I need it!!", "want it", "just ordered mine", "got mine yesterday",
                                     "j'en veux un", "je veux ça", "commandé !"])
def test_declared_purchase_intent_counts_as_buyer_curiosity(comment):
    assert detect(_m(likes=10, shares=0, saves=0, comments_count=1, top_comments=[comment])).curiosity_hits == 1


def test_loosened_thresholds_of_2026_12_01():
    import viral_object_detector as v
    assert (v.MAX_AGE_HOURS, v.EARLY_MIN_LIKES_PER_HOUR, v.EARLY_MIN_RATIO, v.MIN_SHARE_RATIO) == (720, 20, 0.15, 0.05)
    assert (v.VIRAL_MIN_LIKES_PER_HOUR, v.VIRAL_MIN_RATIO, v.MIN_CURIOSITY_HITS) == (400, 0.12, 1)


def test_confidence_and_score_with_marketplace_bonus():
    high = detect(_m(likes=8000, shares=1000, top_comments=["link?", "price?", "where to buy", "amazon?"]))
    assert high.confidence == CONFIDENCE_HIGH
    # virale 4 + 3 questions (« amazon? » n'en est pas une) + marketplace 1 = 8 (13,75 % < 25 %: pas de bonus)
    assert high.math_score == 8.0 and high.curiosity_hits == 3 and "marketplace" in high.reason
    capped = detect(_m(likes=8000, shares=4000, title_or_caption="Temu find",
                       top_comments=["link?", "price?", "where to buy", "need this", "how much"]))
    assert capped.math_score == 10.0
    assert detect(_m(likes=8000, shares=1000)).confidence == CONFIDENCE_MEDIUM   # virale sans questions


@pytest.mark.parametrize("values", [
    dict(views=None, likes=None, shares=None, saves=None, comments_count=None, top_comments=None),
    dict(views="abc", likes=0, shares=-5, saves=float("inf"), comments_count="3", top_comments="link?"),
    dict(title_or_caption=None, likes=0, top_comments=[None, 12, "price?"]),
])
def test_never_crashes_on_dirty_input(values):
    result = detect(_m(**values))
    assert isinstance(result.is_candidate, bool) and 0 <= result.math_score <= 10


# --- Branchement dans --ecommerce ---------------------------------------------

def _post(post_id, comments, **extra):
    return {"id": post_id, "platform": "TikTok", "url": "u", "caption": "cool gadget", "comments": comments,
            "created": NOW - timedelta(hours=5), "created_at": "", "likes": 0, "comment_count": 0, **extra}


def test_presort_runs_after_prefilter_and_before_the_llm(capsys):
    database.init_database()
    posts = [_post("tiktok:1", ["link?", "price?"]), _post("tiktok:2", ["link?"]),
             _post("tiktok:3", ["link?", "price?"], caption="Breaking news gadget"),
             _post("tiktok:4", ["link?", "price?"], created=NOW - timedelta(days=6)),   # gardée depuis 2026-12-01
             _post("tiktok:5", ["need this"], created=None),                            # sans date: gardée
             _post("tiktok:6", ["so cute, need"])]                                     # pas une question
    kept = ecommerce.viral_presort(ecommerce.prefilter(posts, now=NOW))
    assert [p["id"] for p in kept] == ["tiktok:1", "tiktok:2", "tiktok:4", "tiktok:5"]
    assert kept[0]["confidence"] == CONFIDENCE_MEDIUM and kept[0]["math_score"] == 2.0
    out = capsys.readouterr().out
    assert "🎯 Pré-tri viral: 4 gardée(s) sur 6" in out and "bruit" in out
    assert "sans date (gardées): 1" in out


def test_presorted_out_videos_cost_no_llm_call(monkeypatch, apify, telegram):
    from test_ecommerce import _video
    video = _video("7000000000000000001")
    video["createTimeISO"] = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    # « need » est un signal d'achat du pré-filtre, mais pas une question d'acheteur
    apify(videos=[video], comments={"c7000000000000000001": [{"text": "so cute, need"}]})
    calls = []
    monkeypatch.setattr(LLMClient, "qualify_product", lambda self, text, rejected=None: calls.append(text))
    telegram()
    stats = ecommerce.run_ecommerce()
    assert calls == [] and stats["candidates"] == 0


def test_saves_come_from_collect_count():
    from test_ecommerce import _video
    post = ecommerce.normalize_video(_video("7000000000000000002", collectCount="42"), [])
    assert post["saves"] == 42


# --- Garde-fou marge CFO et modèle d'affaires ----------------------------------

def _analysis(**extra):
    return {**ANALYSIS, "score": 9, "risks": "aucun", "availability_eu": "Achetable EU/CH", **extra}


def test_cheap_product_is_capped_at_6():
    item = _analysis(unit_economics="Vente 1,25 $ (Dollar Tree), commission 0,05 $")
    assert guardrails.check_margin(item) and item["score"] == 6
    assert item["risks"].startswith("Prix estimé ≈ 1.25 $, sous 10 $")


def test_unverified_availability_is_capped_but_us_only_is_left_to_rule_4():
    for availability in ("Inconnu", ""):
        item = _analysis(availability_eu=availability, unit_economics="Vente 29 CHF, marge 12 CHF")
        assert guardrails.check_margin(item) and item["score"] == 6
        assert item["risks"] == "Disponibilité EU/CH non vérifiée."
        # pas de doublon dans la ligne Risques de la fiche
        assert guardrails.risk_line(item, []).count("non vérifiée") == 1
    us = _analysis(availability_eu="US uniquement", unit_economics="Vente 29 CHF")
    assert guardrails.check_margin(us) is False and us["score"] == 9


def test_fair_price_and_unknown_price_are_not_capped():
    assert guardrails.check_margin(_analysis(unit_economics="Vente 10 $, marge 4 $")) is False
    assert guardrails.check_margin(_analysis(unit_economics="Inconnu: vérifier le prix")) is False


def test_business_model():
    assert guardrails.business_model({"net_margin_chf": 15, "ch_fr_market_untapped": True}) == \
        "🏪 Potentiel Boutique (marge nette ≈ 15 CHF, marché CH/FR vierge)"
    for item in ({"net_margin_chf": 12, "ch_fr_market_untapped": True},
                 {"net_margin_chf": 30, "ch_fr_market_untapped": False},
                 {"net_margin_chf": "x", "ch_fr_market_untapped": True}, {}):
        assert guardrails.business_model(item) == "⚡ Affiliation rapide"


def test_schema_accepts_margin_fields_and_null():
    parsed = parse_product(json.dumps({**ANALYSIS_RAW, "net_margin_chf": 14.5, "ch_fr_market_untapped": True}))
    assert (parsed["net_margin_chf"], parsed["ch_fr_market_untapped"]) == (14.5, True)
    assert parse_product(json.dumps({**ANALYSIS_RAW, "net_margin_chf": 14}))["net_margin_chf"] == 14
    nulls = parse_product(json.dumps({**ANALYSIS_RAW, "net_margin_chf": None, "ch_fr_market_untapped": None}))
    assert (nulls["net_margin_chf"], nulls["ch_fr_market_untapped"]) == (0.0, False)
    assert parse_product(json.dumps({**ANALYSIS_RAW, "ch_fr_market_untapped": "true"})) is None   # strict


def test_prompt_states_the_margin_cap():
    from llm_client import product_system_prompt
    prompt = product_system_prompt()
    assert "inférieur à 10 $" in prompt and "net_margin_chf" in prompt and "ch_fr_market_untapped" in prompt


def test_card_shows_confidence_and_business_model():
    message = ecommerce_telegram.format_product_message(
        _product(confidence="Élevée", business_model="⚡ Affiliation rapide", id=7))
    assert "🎯 <b>Confiance :</b> Élevée" in message and "💼 <b>Modèle :</b> ⚡ Affiliation rapide" in message
    old = ecommerce_telegram.format_product_message(_product())
    assert "Confiance" not in old and "Modèle :" not in old


def test_pass_stores_confidence_and_business_model(monkeypatch, apify, telegram):
    from test_ecommerce import _video
    video = _video("7000000000000000001")
    video["createTimeISO"] = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
    apify(videos=[video], comments={"c7000000000000000001": [{"text": "link?"}, {"text": "price?"}]})
    answer = {**parse_product(json.dumps(ANALYSIS_RAW)), "net_margin_chf": 18.0, "ch_fr_market_untapped": True}
    monkeypatch.setattr(LLMClient, "qualify_product", lambda self, text, rejected=None: dict(answer))
    telegram()
    ecommerce.run_ecommerce()
    with database.get_db() as conn:
        row = dict(conn.execute("SELECT confidence, business_model FROM ecommerce_products").fetchone())
    assert row == {"confidence": "Moyenne",
                   "business_model": "🏪 Potentiel Boutique (marge nette ≈ 18 CHF, marché CH/FR vierge)"}


# --- Bouton « 📤 Publié », UTM, conversion -------------------------------------

def test_published_button_is_recorded_without_touching_the_verdict():
    database.init_database()
    product_id = database.insert_product(_product("tiktok:1"))
    assert database.set_product_feedback(product_id, "approved")
    assert ecommerce_telegram.parse_feedback(f"fb:published:{product_id}") == ("published", product_id)
    assert database.mark_product_published(product_id)
    with database.get_db() as conn:
        first = conn.execute("SELECT feedback, published_at FROM ecommerce_products").fetchone()
        conn.execute("UPDATE ecommerce_products SET published_at = '2026-01-01 00:00:00'")
        conn.commit()
    assert first["feedback"] == "approved" and first["published_at"]
    assert database.mark_product_published(product_id)            # 2e clic: la 1re date reste
    with database.get_db() as conn:
        assert conn.execute("SELECT published_at FROM ecommerce_products").fetchone()[0] == "2026-01-01 00:00:00"
    assert database.mark_product_published(999) is False
    assert database.set_product_feedback(product_id, "published") is False   # pas un verdict


def test_poll_records_published_clicks(monkeypatch):
    database.init_database()
    product_id = database.insert_product(_product("tiktok:1"))
    monkeypatch.setattr(ecommerce_telegram, "credentials", lambda: ("t", "42"))
    update = {"update_id": 5, "callback_query": {"data": f"fb:published:{product_id}",
                                                  "message": {"chat": {"id": 42}}}}
    monkeypatch.setattr(ecommerce_telegram, "_call", lambda *a, **k: {"ok": True, "result": [update]})
    assert ecommerce_telegram.poll_feedback() == 1
    with database.get_db() as conn:
        row = conn.execute("SELECT feedback, published_at FROM ecommerce_products").fetchone()
    assert row["feedback"] is None and row["published_at"]


@pytest.mark.parametrize("url, product_id, expected", [
    ("https://beacons.ai/moi", 12, "https://beacons.ai/moi?utm_source=tiktok&utm_medium=video&utm_campaign=radar-12"),
    ("https://beacons.ai/moi#tech", None, "https://beacons.ai/moi?utm_source=tiktok&utm_medium=video&utm_campaign=radar#tech"),
    ("https://beacons.ai/moi?utm_source=x", 3, "https://beacons.ai/moi?utm_source=x&utm_medium=video&utm_campaign=radar-3"),
    ("https://www.amazon.fr/dp/B0?tag=moi-21", 3, "https://www.amazon.fr/dp/B0?tag=moi-21"),
    ("https://evilbeacons.ai/x", 3, "https://evilbeacons.ai/x"),
])
def test_storefront_utm(url, product_id, expected):
    assert ecommerce_telegram.with_utm(url, product_id) == expected


def test_storefront_utm_source_per_platform():
    assert (ecommerce_telegram.with_utm("https://beacons.ai/moi", 4, "youtube")
            == "https://beacons.ai/moi?utm_source=youtube&utm_medium=video&utm_campaign=radar-4")
    assert ecommerce_telegram.with_utm("https://www.amazon.fr/dp/B0", 4, "youtube") == "https://www.amazon.fr/dp/B0"


def test_card_storefront_link_carries_the_product_campaign():
    message = ecommerce_telegram.format_product_message(_product(id=12))
    assert message.count("utm_campaign=radar-12") == 3
    assert all(f"utm_source={s}" in message for s in ("tiktok", "youtube", "instagram"))
    assert ">TikTok</a> · <a" in message and ">YouTube</a> · <a" in message and ">Instagram</a>" in message


def test_weekly_report_shows_sent_vs_published():
    database.init_database()
    ids = [database.insert_product(_product(f"tiktok:{i}")) for i in range(1, 5)]
    for product_id in ids[:3]:
        database.mark_product_notified(product_id)
    database.mark_product_published(ids[0])
    with database.get_db() as conn:
        data = weekly_report.collect(conn)
    assert (data["cards_sent"], data["cards_published"]) == (3, 1)
    assert "📤 Conversion: <b>1</b> fiche(s) publiée(s) sur 3 envoyée(s) (33%)" in weekly_report.format_report(data)


def test_weekly_report_without_cards():
    database.init_database()
    with database.get_db() as conn:
        text = weekly_report.format_report(weekly_report.collect(conn))
    assert "📤 Conversion: aucune fiche e-commerce envoyée cette semaine" in text


# --- Tarifs Groq ---------------------------------------------------------------

def test_llama_prices_are_known(monkeypatch):
    assert MODEL_PRICES_PER_M[("groq", "llama-3.3-70b-versatile")] == (0.59, 0.79)
    assert MODEL_PRICES_PER_M[("groq", "llama-3.1-8b-instant")] == (0.05, 0.08)
    assert MODEL_PRICES_PER_M[("groq", "qwen/qwen3.8-27b")] == (0.80, 4.00)   # déjà présent, inchangé
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:llama-3.3-70b-versatile,groq:llama-3.1-8b-instant")
    LLMClient()   # aucun UnpricedModelError au démarrage


LINK_BIO_FR = ["lien", "le lien", "lien stp", "lien svp", "où acheter", "ou acheter", "c'est où", "sur amazon",
               "référence", "lien en bio", "dans ma bio", "en bio", "sur mon profil", "commente"]
LINK_BIO_EN = ["link", "link please", "link plz", "where to buy", "where did you get", "where from", "amazon link",
               "drop the link", "send link", "need the link", "link in bio", "in my bio", "check bio", "comment"]


@pytest.mark.parametrize("expression", LINK_BIO_FR + LINK_BIO_EN)
def test_link_and_bio_redirections_count_as_buyer_curiosity(expression):
    # 2026-12-01: redirections lien / bio, FR et EN, dans une phrase et sans casse
    comment = f"Trop bien, {expression.upper()} ?"
    assert detect(_m(likes=10, shares=0, saves=0, comments_count=1, top_comments=[comment])).curiosity_hits == 1
