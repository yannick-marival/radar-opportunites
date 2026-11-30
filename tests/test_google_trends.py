"""Google Trends (flux RSS officiel des recherches en forte hausse) dans --trends:
collecte par pays, sujets « evenement » envoyés au QUALIFIER avec la consigne produits
dérivés légaux, kit de lancement. Réseau simulé, base et launches/ temporaires."""
import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from html import escape as html_escape
import xml.etree.ElementTree as ET

import pytest

import config
import database
import launchpad
import llm_client
import price_probe
import trends
from llm_client import LLMClient, LLMResponse
from test_trends import ANALYSIS, ANALYSIS_RAW, NOW, FakeTelegram, _post, _real_pass_setup, web  # noqa: F401

HT_NS = "https://trends.google.com/trending/rss"


def _news(title, source="Gamespot"):
    return (f"<ht:news_item><ht:news_item_title>{html_escape(title)}</ht:news_item_title>"
            f"<ht:news_item_url>https://example.com/a</ht:news_item_url>"
            f"<ht:news_item_source>{html_escape(source)}</ht:news_item_source></ht:news_item>")


def _gt_item(title="gta 6", traffic="2000+", hours_old=3, news=None):
    pub = format_datetime(datetime.now(timezone.utc) - timedelta(hours=hours_old))
    news = [_news("GTA 6 release date confirmed")] if news is None else news
    return (f"<item><title>{html_escape(title)}</title><ht:approx_traffic>{traffic}</ht:approx_traffic>"
            f"<link>https://trends.google.com/trending/rss?geo=US</link><pubDate>{pub}</pubDate>"
            f"<ht:picture>https://encrypted-tbn1.gstatic.com/images?q=secret-picture</ht:picture>"
            + "".join(news) + "</item>")


def _gt_feed(*items):
    return (f"<?xml version='1.0' encoding='UTF-8' standalone='yes'?><rss xmlns:ht='{HT_NS}' version='2.0'>"
            "<channel><title>Daily Search Trends</title>" + "".join(items) + "</channel></rss>")


def _item(xml):
    return ET.fromstring(_gt_feed(xml)).find("channel/item")


# --- Réglages et lecture du flux -------------------------------------------------------

def test_google_trends_defaults():
    assert config.TRENDS_GTRENDS_URL == "https://trends.google.com/trending/rss"
    assert config.TRENDS_GTRENDS_GEOS == ["CH", "US"]
    assert config.TRENDS_GTRENDS_NEWS == 3
    assert trends.GOOGLE_TRENDS in trends.RSS_SOURCES


@pytest.mark.parametrize("text, value", [("2000+", 2000), ("200+", 200), ("1,000+", 1000), ("20K+", 20000),
                                         ("1.5M+", 1_500_000), ("", 0), ("n/a", 0)])
def test_parse_traffic(text, value):
    assert trends.parse_traffic(text) == value


def test_item_is_normalized_as_an_event():
    news = [_news(f"Titre {i}", f"Média {i}") for i in range(5)]
    post = trends.normalize_gtrends_item(_item(_gt_item("Black  Friday", "20000+", news=news)), "us")
    assert post["id"].startswith("gtrends:us:") and len(post["id"]) == len("gtrends:us:") + 16
    assert (post["source"], post["community"], post["kind"]) == ("Google Trends", "US", "evenement")
    assert post["title"] == "Black Friday" and post["points"] == 20000 and post["comments"] == 0
    assert post["url"] == "https://trends.google.com/trends/explore?geo=US&q=Black+Friday"
    assert post["text"].startswith("Sujet en forte hausse sur Google US: environ 20000+ recherches")
    assert "- Titre 2 (Média 2)" in post["text"] and "Titre 3" not in post["text"]     # 3 titres au plus
    assert "secret-picture" not in json.dumps(post, default=str)                       # images jamais lues
    assert post["created"].tzinfo is not None


def test_item_id_is_stable_across_days_and_distinct_per_country():
    today = trends.normalize_gtrends_item(_item(_gt_item("GTA 6", hours_old=1)), "US")
    tomorrow = trends.normalize_gtrends_item(_item(_gt_item("gta 6", "5000+", hours_old=30)), "US")
    swiss = trends.normalize_gtrends_item(_item(_gt_item("gta 6")), "CH")
    assert today["id"] == tomorrow["id"] != swiss["id"]


@pytest.mark.parametrize("xml", ["<item><title>x</title><pubDate>pas une date</pubDate></item>",
                                 "<item><title></title><pubDate>Wed, 25 Nov 2026 07:40:00 -0800</pubDate></item>",
                                 "<item><title>x</title></item>"])
def test_invalid_items_are_skipped(xml):
    assert trends.normalize_gtrends_item(_item(xml), "CH") is None


def test_item_without_news_still_works():
    post = trends.normalize_gtrends_item(_item(_gt_item(news=[])), "CH")
    assert post["text"].endswith("Actualités liées:\n(aucune)")


def test_collect_reads_one_feed_per_country(web, capsys):
    fake = web(gtrends={"CH": _gt_feed(_gt_item("davos")), "US": _gt_feed(_gt_item("gta 6"), _gt_item("vix"))})
    posts = trends.collect_google_trends()
    assert [(p["community"], p["title"]) for p in posts] == [("CH", "davos"), ("US", "gta 6"), ("US", "vix")]
    assert [c["params"] for c in fake.calls] == [{"geo": "CH"}, {"geo": "US"}]
    assert "Google Trends (RSS, CH, US): 3 sujet(s) en hausse" in capsys.readouterr().out


@pytest.mark.parametrize("failure", [503, OSError("réseau coupé")])
def test_a_failing_country_is_skipped_and_the_others_continue(web, capsys, failure):
    web(gtrends={"CH": failure, "US": _gt_feed(_gt_item("gta 6"))})
    assert [p["community"] for p in trends.collect_google_trends()] == ["US"]
    assert "⚠️ Google Trends CH (RSS):" in capsys.readouterr().out


def test_feed_with_dtd_is_refused(web, capsys):
    web(gtrends={"CH": "<!DOCTYPE x [<!ENTITY a 'b'>]>" + _gt_feed(_gt_item())})
    assert trends.collect_google_trends() == []
    assert "flux avec DTD refusé" in capsys.readouterr().out


# --- Pré-filtre -----------------------------------------------------------------------

def _gt_post(post_id, geo, traffic, hours_old=5):
    return {**_post(post_id, "Google Trends", traffic, 0, hours_old=hours_old, kind="evenement"), "community": geo}


def test_prefilter_keeps_the_most_searched_topics_per_country(monkeypatch):
    database.init_database()
    monkeypatch.setattr(config, "TRENDS_MAX_ANALYSES", 0)
    monkeypatch.setattr(config, "TRENDS_RSS_MAX_PER_SOURCE", 2)
    posts = [_gt_post("gtrends:us:a", "US", 500), _gt_post("gtrends:us:b", "US", 20000),
             _gt_post("gtrends:us:c", "US", 2000), _gt_post("gtrends:us:old", "US", 99999, hours_old=80),
             _gt_post("gtrends:ch:a", "CH", 100), _gt_post("gtrends:ch:b", "CH", 200)]
    kept = [p["id"] for p in trends.prefilter(posts, now=NOW)]
    # pas de seuil d'engagement; un seau par pays (la Suisse n'est pas écrasée par les volumes US)
    assert kept == ["gtrends:us:b", "gtrends:us:c", "gtrends:ch:b", "gtrends:ch:a"]


def test_engagement_text_shows_the_search_volume():
    assert trends.engagement_text(_gt_post("gtrends:us:a", "US", 2000)) == "environ 2000+ recherches"
    trend = {**ANALYSIS, "source": "Google Trends", "community": "US", "points": 2000, "comments": 0,
             "arbitrage": trends.ARBITRAGE_UNKNOWN, "suggest_counts": {}, "url": "https://trends.google.com/x"}
    assert "Google Trends US (environ 2000+ recherches)" in trends.format_trend_message(trend)


# --- Qualification --------------------------------------------------------------------

def _capture_prompt(monkeypatch):
    seen = []

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        seen.append(messages[1]["content"])
        return LLMResponse(json.dumps(ANALYSIS_RAW), "m", "groq", 0, 0.0)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    return seen


def test_event_prompt_asks_for_legal_merchandise_accessories_or_software(monkeypatch):
    seen = _capture_prompt(monkeypatch)
    assert LLMClient().qualify_trend("TITRE: gta 6", "evenement") is not None
    prompt = seen[0]
    assert "(sujet de recherche Google en forte hausse, sans pseudos)" in prompt
    assert llm_client.EVENT_INSTRUCTIONS in prompt
    for needle in ("produits dérivés LÉGAUX", "accessoires hardware", "logiciels", "Affiliation Rapide",
                   "Jamais de contrefaçon", "piratage", "Black Friday", "ready_to_post_script"):
        assert needle in llm_client.EVENT_INSTRUCTIONS


@pytest.mark.parametrize("kind", ["produit", "saas"])
def test_other_families_do_not_get_the_event_instructions(monkeypatch, kind):
    seen = _capture_prompt(monkeypatch)
    LLMClient().qualify_trend("TITRE: x", kind)
    assert "CONSIGNE POUR CE SUJET GOOGLE TRENDS" not in seen[0] and "forte hausse" not in seen[0]


# --- Passage complet ------------------------------------------------------------------

def test_full_pass_sends_google_trends_topics_as_events(monkeypatch, web):
    fake, texts, telegram = _real_pass_setup(monkeypatch, web)
    fake.gtrends = {"US": _gt_feed(_gt_item("gta 6", "20000+"))}
    monkeypatch.setattr(price_probe, "lookup", lambda text: pytest.fail("pas de prix pour un sujet Google Trends")
                        if "gta" in text else {"query": "", "prices": []})
    stats = trends.run_trends()
    events = [text for text, kind in texts if kind == "evenement"]
    assert stats["analysed"] == 2 and len(events) == 1                        # Reddit + Google Trends
    assert events[0].startswith("SOURCE: Google Trends US (environ 20000+ recherches)\nTITRE: gta 6")
    assert "GTA 6 release date confirmed (Gamespot)" in events[0]
    with database.get_db() as conn:
        row = dict(conn.execute("SELECT * FROM trends WHERE source = 'Google Trends'").fetchone())
    assert (row["kind"], row["points"], row["community"]) == ("evenement", 20000, "US")
    assert any("Google Trends US" in text for text in telegram.texts)


def test_same_topic_the_next_day_is_not_analysed_again(monkeypatch, web):
    fake, texts, _ = _real_pass_setup(monkeypatch, web)
    fake.gtrends = {"US": _gt_feed(_gt_item("gta 6", "20000+"))}
    trends.run_trends()
    fake.gtrends = {"US": _gt_feed(_gt_item("GTA 6", "50000+", hours_old=1))}
    trends.run_trends()
    assert len([1 for _, kind in texts if kind == "evenement"]) == 1


def test_event_with_a_high_score_gets_a_video_script_kit_in_launches(monkeypatch, web):
    monkeypatch.setattr(config, "LAUNCH_MIN_SCORE", 7)
    fake, texts, telegram = _real_pass_setup(monkeypatch, web)
    fake.reddit = {}
    fake.gtrends = {"US": _gt_feed(_gt_item("gta 6", "20000+"))}
    analysis = {**ANALYSIS, "name": "Manette compatible console", "keyword": "wireless controller"}
    monkeypatch.setattr(LLMClient, "qualify_trend", lambda self, text, kind: dict(analysis))
    monkeypatch.setattr(LLMClient, "generate_json", lambda self, system, user, parse, label:
                        parse(json.dumps(launchpad.demo_kit(llm_client.TYPE_AFFILIATION))))
    trends.run_trends()
    files = os.listdir(config.LAUNCHES_DIR)
    assert len(files) == 1 and files[0].endswith("_manette-compatible-console_affiliation.md")
    with open(os.path.join(config.LAUNCHES_DIR, files[0]), encoding="utf-8") as f:
        assert "Regarde ça (démo)" in f.read()                                  # scripts vidéo du kit
    assert "📁 <b>Kit complet :</b>" in telegram.texts[0]


def test_dry_run_never_reads_google_trends(monkeypatch):
    monkeypatch.setattr(trends, "collect_google_trends", lambda: pytest.fail("aucun appel en dry-run"))
    assert trends.run_trends(dry_run=True)["collected"] == 2


# --- Sujets sans produit écartés avant le LLM (trends.gtrends_noise) -------------------------

def _topic(title, *headlines):
    return {"title": title, "text": "Sujet en forte hausse\nActualités liées:\n"
            + "\n".join(f"- {h} (Média)" for h in headlines)}


# Flux réels CH et US du 2026-11-30: 20 sujets sur 20 sans produit physique
@pytest.mark.parametrize("topic, reason", [
    (_topic("clima", "Pronóstico del clima en Miami para este lunes 30 de noviembre"), "météo"),
    (_topic("weather nyc", "Video: Rain, wind gusts ahead for early Monday"), "météo"),
    (_topic("kamerun", "Schweizer stirbt nach Elefantenangriff in Kamerun"), "décès ou accident"),
    (_topic("derendingen", "E-Scooter-Unfall bei Derendingen: 23-Jähriger wird erheblich verletzt"), "décès ou accident"),
    (_topic("la liberté", "Leuenberger Louis, avis de décès"), "décès ou accident"),
    (_topic("michael buffat", "Le conseiller national UDC Michaël Buffat reconnu coupable de violences conjugales"),
     "politique ou justice"),
    (_topic("trump-xi summit", "Trump's personalized diplomacy hits its limits", "Prisoner release talks stall"),
     "politique ou justice"),
    (_topic("irs", "Trump is using the IRS as a weapon"), "politique ou justice"),
    (_topic("pensionamento", "Pensione: 65 anni per tutti?"), "politique ou justice"),
    (_topic("nifty 50", "Indian shares advance as markets head for best month in six years"), "finance"),
    (_topic("world liberty financial crypto pool dry", "a $105 million crypto pool"), "finance"),
    (_topic("bowl projections after week 13", "College Football Playoff top 12 projection"), "sport"),
    (_topic("lakers vs celtics", "Free agent signs with Lakers"), "sport"),
])
def test_topics_without_a_product_are_dropped(topic, reason):
    assert trends.gtrends_noise(topic) == reason


@pytest.mark.parametrize("topic", [
    _topic("lidl autobahnvignette 2027", "Vignette 2027 für 18.90 statt 40 Franken: Lidl lanciert den Preiskampf"),
    _topic("dunkin free coffee nov 30", "Dunkin' Donuts Is Giving Away 1 Million Free Coffees"),
    _topic("schokolade", "Zartbittere Realität: Wieso Lindt & Co. ein Deutschland-Problem haben"),
    # Mots de bruit, mais signal commercial: gardé
    _topic("stanley cup tumbler", "Stanley Cup tumbler deal at Target"),
    _topic("fire tv stick", "Fire TV Stick price drops to $20"),
    _topic("iphone 17 vs pixel 10", "iPhone 17 vs Pixel 10 review"),
    _topic("trump tariffs", "Black Friday prices rise on imported toys"),
    # Sortie produit dans le titre; forme d'un nom de personne: le LLM tranche
    _topic("gta 6 release", "Rockstar shares trailer"),
    _topic("air fryer", "Best air fryers of 2026"),
    _topic("nintendo switch 2", "Switch 2 restock at Walmart"),
])
def test_product_topics_are_kept(topic):
    assert trends.gtrends_noise(topic) is None


def test_words_match_whole_words_without_accents_or_case():
    assert trends.gtrends_noise(_topic("matcha latte", "Matcha prices climb")) is None        # pas « match »
    assert trends.gtrends_noise(_topic("METEO Genève", "x")) == "météo"
    assert trends.gtrends_noise(_topic("Décès", "x")) == "décès ou accident"


def test_prefilter_drops_noise_topics_before_the_llm_and_says_why(capsys):
    database.init_database()
    noise = {**_gt_post("gtrends:us:weather", "US", 20000), "title": "weather nyc", "text": "Rain ahead"}
    product = {**_gt_post("gtrends:us:fryer", "US", 500), "title": "air fryer", "text": "Best air fryers"}
    other = _post("reddit:1", points=500)
    kept = [p["id"] for p in trends.prefilter([noise, product, other], now=NOW)]
    assert kept == ["reddit:1", "gtrends:us:fryer"]
    out = capsys.readouterr().out
    assert "🚫 Google Trends sans produit, écartés avant le LLM: 1 (météo: 1)" in out
    assert not database.is_seen(trends.SEEN_PREFIX + "gtrends:us:weather")   # rien de stocké: rejugé gratuitement


def test_noise_filter_only_applies_to_google_trends():
    database.init_database()
    reddit = {**_post("reddit:storm", points=500), "title": "Storm-proof umbrella", "text": "weather"}
    assert [p["id"] for p in trends.prefilter([reddit], now=NOW)] == ["reddit:storm"]
