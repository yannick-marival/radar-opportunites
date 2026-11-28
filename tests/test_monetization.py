"""Fiche de monétisation (lot 3): type d'opportunité, unit economics, arbitrage CH/FR,
action sous 48 h, script de 15 s, pour --ecommerce et --trends. Base temporaire, aucun réseau."""
import json
import sqlite3

import pytest

import config
import database
import ecommerce_telegram
import trends
from llm_client import (MONETIZATION_FIELDS, TREND_PROMPT, parse_product, parse_trend, product_system_prompt)

SCRIPT = {"hook": "Ton bureau ne sera plus jamais en désordre",
          "demonstration": "Avant/après: les câbles se clipsent en 5 secondes",
          "cta": "Le lien affilié est dans ma bio #pub"}
MONEY = {"unit_economics": "Commission 3-5 % sur 15 $, soit 0,5-0,75 $ par vente",
         "arbitrage_ch_fr": "Livrable en Suisse et en France (hypothèse)",
         "monetization_action_plan": "Ajouter le produit à la vitrine Beacons et publier la vidéo",
         "ready_to_post_script": SCRIPT}
PRODUCT = {"score": 9, "product_name": "Organiseur de câbles", "category": "Bureau",
           "demand_proof": "Des commentaires demandent le lien.", "margin_potential": "Moyen: achat 2-4 $, revente 12-18 $",
           "marketing_angle": "Avant/après.", "search_keywords": ["magnetic cable organizer", "b", "c"],
           "video_hook": "Never messy again", "risks": "aucun", "opportunity_type": "Affiliation Rapide", **MONEY}
TREND = {"score": 8, "opportunity_type": "Micro-SaaS / Outil IA", "name": "Relance de factures",
         "keyword": "invoice reminder tool", "keyword_fr": "relance factures", "demand_signal": "Plusieurs le demandent.",
         "risks": "aucun", **MONEY, "ready_to_post_script": {**SCRIPT, "cta": "Liste d'attente: lien dans ma bio"}}

FLAT = ("script_hook", "script_demo", "script_cta")


def _with(base, **change):
    data = json.loads(json.dumps(base))
    for key, value in change.items():
        if key.startswith("script."):
            data["ready_to_post_script"][key[7:]] = value
        elif value is None:
            data.pop(key)
        else:
            data[key] = value
    return json.dumps(data)


# --- Schéma strict -----------------------------------------------------------------------

def test_valid_answers_are_flattened():
    product = parse_product(json.dumps(PRODUCT))
    assert (product["script_hook"], product["script_demo"], product["script_cta"]) == \
        (SCRIPT["hook"], SCRIPT["demonstration"], SCRIPT["cta"])
    assert "ready_to_post_script" not in product and product["opportunity_type"] == "Affiliation Rapide"
    trend = parse_trend(json.dumps(TREND))
    assert trend["script_cta"] == "Liste d'attente: lien dans ma bio" and trend["unit_economics"] == MONEY["unit_economics"]


@pytest.mark.parametrize("parse, base", [(parse_product, PRODUCT), (parse_trend, TREND)])
@pytest.mark.parametrize("change", [
    {"unit_economics": None}, {"arbitrage_ch_fr": None}, {"monetization_action_plan": None},
    {"ready_to_post_script": None}, {"ready_to_post_script": "Hook puis démo puis CTA"},
    {"script.hook": ""}, {"script.demonstration": "  "}, {"script.cta": None},
    {"unit_economics": "**30 CHF**"}, {"monetization_action_plan": "```faire```"},
    {"script.cta": "Achète ici https://amzn.to/x #pub"}, {"script.demonstration": "Va sur www.exemple.ch"},
    {"unit_economics": "   "},
])
def test_monetization_fields_are_strict(parse, base, change, capsys):
    assert parse(_with(base, **change)) is None


@pytest.mark.parametrize("parse, base", [(parse_product, PRODUCT),
                                         (parse_trend, {**TREND, "opportunity_type": "Affiliation Rapide"})])
def test_affiliation_cta_gets_the_affiliate_disclosure(parse, base):
    # mention oubliée: ajoutée au cta au lieu de refuser la réponse
    assert parse(_with(base, **{"script.cta": " Le lien est dans ma bio "}))["script_cta"] == \
        "Le lien est dans ma bio (lien affilié)"
    for cta in ("Lien AFFILIÉ en bio", "Lien en bio #pub", "Link in bio #ad", "En partenariat, lien en bio"):
        assert parse(_with(base, **{"script.cta": cta}))["script_cta"] == cta
    # cta vide: toujours refusé, la mention ne le remplit pas
    assert parse(_with(base, **{"script.cta": "  "})) is None


@pytest.mark.parametrize("parse, base", [(parse_product, PRODUCT),
                                         (parse_trend, {**TREND, "opportunity_type": "Affiliation Rapide"})])
def test_affiliation_voice_over_gets_the_disclosure(parse, base):
    voice = "Le grand match approche. Cliquez sur le lien dans ma bio."
    assert parse(_with(base, voice_over=voice))["voice_over"] == voice + " Lien affilié dans ma bio."
    for already in ("Lien AFFILIÉ en bio.", "Lien en bio #pub", "En partenariat, lien en bio."):
        assert parse(_with(base, voice_over=already))["voice_over"] == already
    assert parse(_with(base, voice_over=""))["voice_over"] == ""          # facultatif: rien inventé
    other = {**base, "opportunity_type": "E-commerce Physique" if parse is parse_product else "Micro-SaaS / Outil IA"}
    assert parse(_with(other, voice_over=voice))["voice_over"] == voice


def test_no_disclosure_added_outside_affiliation():
    cta = "Commande avec le lien dans ma bio"
    assert parse_product(_with(PRODUCT, opportunity_type="E-commerce Physique",
                               **{"script.cta": cta}))["script_cta"] == cta
    assert parse_trend(json.dumps(TREND))["script_cta"] == TREND["ready_to_post_script"]["cta"]  # Micro-SaaS
    assert parse_trend(_with(TREND, opportunity_type="Affiliation Rapide"))["script_cta"] == \
        "Liste d'attente: lien dans ma bio (lien affilié)"


def test_product_type_is_physical_or_affiliation_only():
    assert parse_product(_with(PRODUCT, opportunity_type="Micro-SaaS / Outil IA")) is None
    assert parse_product(_with(PRODUCT, opportunity_type="Dropshipping")) is None


def test_both_prompts_ask_for_the_monetization_fields():
    for prompt in (product_system_prompt(), TREND_PROMPT):
        assert MONETIZATION_FIELDS in prompt
    for words in ("unit_economics", "PRUDENTE", "arbitrage_ch_fr", "AUCUN chiffre inventé",
                  "monetization_action_plan", "48 h avec 0 CHF", "ready_to_post_script", "SANS URL",
                  "#pub", "Jamais de promesse de gain"):
        assert words in MONETIZATION_FIELDS
    assert "« E-commerce Physique »" in product_system_prompt() and "« Affiliation Rapide »" in product_system_prompt()


# --- Stockage ------------------------------------------------------------------------------

def _product_row(**extra):
    return {**json.loads(json.dumps(PRODUCT)), "external_id": "tiktok:1", "platform": "TikTok",
            "url": "https://www.tiktok.com/@x/video/1", "caption": "c", "buy_signals": 2, **extra}


def test_product_monetization_is_stored():
    database.init_database()
    product = {**_product_row(), **parse_product(json.dumps(PRODUCT))}
    database.insert_product(product)
    row = database.products_to_notify(1)[0]
    assert row["opportunity_type"] == "Affiliation Rapide" and row["script_cta"] == SCRIPT["cta"]
    assert row["unit_economics"] == MONEY["unit_economics"] and row["arbitrage_ch_fr"] == MONEY["arbitrage_ch_fr"]


def test_trend_monetization_is_stored():
    database.init_database()
    trend = {**parse_trend(json.dumps(TREND)), "external_id": "hn:1", "source": "Hacker News",
             "community": "Ask HN", "kind": "saas", "url": "https://news.ycombinator.com/item?id=1", "title": "t",
             "points": 50, "comments": 4, "arbitrage": trends.ARBITRAGE_VIRGIN, "suggest_counts": {}}
    database.insert_trend(trend)
    row = database.trends_to_notify(1)[0]
    assert row["monetization_action_plan"] == MONEY["monetization_action_plan"]
    assert (row["script_hook"], row["script_demo"]) == (SCRIPT["hook"], SCRIPT["demonstration"])


def test_old_databases_get_empty_monetization_columns(isolated):
    conn = sqlite3.connect(isolated)
    conn.execute("""CREATE TABLE ecommerce_products (id INTEGER PRIMARY KEY AUTOINCREMENT, external_id TEXT UNIQUE NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP, platform TEXT NOT NULL, url TEXT NOT NULL,
                    caption TEXT NOT NULL, buy_signals INTEGER NOT NULL, score INTEGER NOT NULL,
                    product_name TEXT NOT NULL, demand_proof TEXT NOT NULL, margin_potential TEXT NOT NULL,
                    marketing_angle TEXT NOT NULL, search_keywords TEXT NOT NULL, video_hook TEXT NOT NULL,
                    risks TEXT NOT NULL)""")
    conn.execute("""INSERT INTO ecommerce_products (external_id, platform, url, caption, buy_signals, score,
                    product_name, demand_proof, margin_potential, marketing_angle, search_keywords, video_hook, risks)
                    VALUES ('tiktok:old', 'TikTok', 'u', 'c', 2, 8, 'Ancien', 'd', 'Moyen', 'a', '[]', 'h', 'r')""")
    conn.execute("""CREATE TABLE trends (id INTEGER PRIMARY KEY AUTOINCREMENT, external_id TEXT UNIQUE NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP, source TEXT NOT NULL, community TEXT NOT NULL,
                    kind TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL, points INTEGER NOT NULL,
                    comments INTEGER NOT NULL, score INTEGER NOT NULL, opportunity_type TEXT NOT NULL,
                    name TEXT NOT NULL, keyword TEXT NOT NULL, keyword_fr TEXT NOT NULL, demand_signal TEXT NOT NULL,
                    risks TEXT NOT NULL, arbitrage TEXT NOT NULL, suggest_counts TEXT NOT NULL, notified_at DATETIME)""")
    conn.commit()
    conn.close()
    database.init_database()
    old = database.products_to_notify(1)[0]
    assert all(old[key] == "" for key in database.MONETIZATION_KEYS)
    with database.get_db() as conn:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(trends)")}
    assert set(database.MONETIZATION_KEYS) <= columns


# --- Fiches Telegram -----------------------------------------------------------------------

def test_product_card_shows_the_escaped_monetization_kit():
    product = {**_product_row(), **parse_product(json.dumps(PRODUCT)), "unit_economics": "Vente <30> CHF & plus"}
    text = ecommerce_telegram.format_product_message(product)
    assert "🏷️ Affiliation Rapide · TikTok" in text
    assert "💰 <b>Gain estimé :</b> Vente &lt;30&gt; CHF &amp; plus" in text
    assert "🎬 <b>PACK VIDÉO PRÊT À PUBLIER (15 s)</b>" in text
    assert text.index("PACK VIDÉO") < text.index("Vidéo source")


def test_old_product_card_has_no_empty_kit_lines():
    product = {**_product_row(), **{key: "" for key in database.MONETIZATION_KEYS}}
    text = ecommerce_telegram.format_product_message(product)
    assert "💼" not in text and "Gain estimé" not in text
    assert "Texte écran" not in text and "Voix off" not in text and "Légende" not in text
    assert "🔗 <b>Vitrine :</b>" in text                       # la vitrine reste toujours


def test_demo_card_shows_the_kit():
    text = ecommerce_telegram.format_product_message(ecommerce_telegram.DEMO_PRODUCT,
                                                      ecommerce_telegram.DEMO_AFFILIATE)
    assert "PACK VIDÉO PRÊT À PUBLIER" in text and "#pub</code>" in text


def test_trend_card_has_the_kit_and_the_matched_affiliate_link():
    trend = {**parse_trend(_with(TREND, opportunity_type="E-commerce Physique", name="Diffuseur voiture",
                                 keyword="car diffuser")),
             "id": 1, "source": "Reddit", "community": "r/x", "points": 50, "comments": 20,
             "url": "https://www.reddit.com/r/x/comments/a/", "arbitrage": trends.ARBITRAGE_VIRGIN,
             "suggest_counts": {}}
    affiliate = trends.trend_affiliate(trend)                  # affiliates.example.json (démo) en test
    assert affiliate["label"] == "Accessoires Auto" and affiliate["matched"] == "car"
    text = trends.format_trend_message(trend, affiliate)
    assert "💰 <b>Gain estimé :</b>" in text and "🎬 <b>PACK VIDÉO PRÊT À PUBLIER (15 s)</b>" in text
    assert "🏷️ E-commerce Physique" in text
    assert "🔗 <b>Vitrine :</b>" in text and "beacons.ai/test-vitrine" in text   # lien démo jamais affiché
    assert text.index("PACK VIDÉO") < text.index("Vitrine") < text.index("Voir la discussion")


def test_trend_affiliate_falls_back_to_the_showcase():
    trend = {"name": "Relance de factures", "opportunity_type": "Micro-SaaS / Outil IA",
             "keyword": "invoice reminder", "keyword_fr": "relance factures"}
    assert trends.trend_affiliate(trend)["label"] == "Vitrine"


def test_trend_card_without_affiliate_or_kit():
    trend = {"name": "n", "score": 8, "opportunity_type": "t", "source": "Reddit", "community": "r/x", "points": 1,
             "comments": 1, "arbitrage": "a", "demand_signal": "d", "keyword": "k", "keyword_fr": "k", "risks": "r",
             "url": "https://x"}
    text = trends.format_trend_message(trend)
    assert "🔗 <b>Vitrine :</b>" in text and "beacons.ai/test-vitrine" in text
    assert "Gain estimé" not in text and "Kit complet" not in text and "Voix off" not in text


def test_notify_trends_sends_the_affiliate_block(monkeypatch):
    database.init_database()
    database.insert_trend({**parse_trend(json.dumps(TREND)), "external_id": "hn:1", "source": "Hacker News",
                           "community": "Ask HN", "kind": "saas", "url": "https://news.ycombinator.com/item?id=1",
                           "title": "t", "points": 50, "comments": 4, "arbitrage": trends.ARBITRAGE_VIRGIN,
                           "suggest_counts": {}})
    sent = []
    monkeypatch.setattr(ecommerce_telegram, "send_message", lambda text, reply_markup=None: sent.append(text) or True)
    assert trends.notify_trends() == 1
    assert "🔗 <b>Vitrine :</b>" in sent[0] and "PACK VIDÉO" in sent[0]


def test_notify_trends_uses_the_matching_affiliate_rule(monkeypatch):
    """Le lien vient de la règle affiliates.json qui correspond, pas de la vitrine par défaut."""
    with open(config.AFFILIATES_PATH, "w", encoding="utf-8") as f:
        json.dump({"default_showcase": "https://beacons.ai/moi",
                   "rules": [{"keywords": ["invoice"], "label": "Outils factures",
                              "url": "https://beacons.ai/moi#factures"}]}, f)
    database.init_database()
    database.insert_trend({**parse_trend(json.dumps(TREND)), "external_id": "hn:2", "source": "Hacker News",
                           "community": "Ask HN", "kind": "saas", "url": "https://news.ycombinator.com/item?id=2",
                           "title": "t", "points": 50, "comments": 4, "arbitrage": trends.ARBITRAGE_VIRGIN,
                           "suggest_counts": {}})
    sent = []
    monkeypatch.setattr(ecommerce_telegram, "send_message", lambda text, reply_markup=None: sent.append(text) or True)
    assert trends.notify_trends() == 1
    assert "utm_source=tiktok&amp;utm_medium=video&amp;utm_campaign=radar-1#factures\">TikTok</a>" in sent[0]
    assert "utm_source=youtube&amp;utm_medium=video&amp;utm_campaign=radar-1#factures\">YouTube</a>" in sent[0]
    assert "utm_source=instagram&amp;utm_medium=video&amp;utm_campaign=radar-1#factures\">Instagram</a>" in sent[0]
    assert "beacons.ai/test-vitrine" not in sent[0]
