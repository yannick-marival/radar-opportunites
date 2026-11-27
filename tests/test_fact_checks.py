"""Fiabilité factuelle des fiches: pub déguisée écartée, liens de vérification en 1 clic,
prix réels constatés (DuckDuckGo) donnés au QUALIFIER. Réseau simulé, base temporaire."""
from datetime import timedelta

import pytest

import config
import database
import ecommerce
import ecommerce_telegram
import price_probe
import scrapers
import trends
from llm_client import LLMClient
from test_ecommerce import ANALYSIS as PRODUCT, NOW, _one_video_run, _post, _product, apify, telegram  # noqa: F401
from test_trends import ANALYSIS as TREND, _gnews_feed, _gnews_item, _ph_entry, _ph_feed, _real_pass_setup, web  # noqa: F401


# --- 1. Pub déguisée ---------------------------------------------------------

@pytest.mark.parametrize("caption, marker", [
    ("Love this lamp #ad", "#ad"),
    ("#AD obsessed with it", "#ad"),
    ("Best mop ever #sponsored #fyp", "#sponsored"),
    ("Paid Partnership with Brand", "paid partnership"),
    ("link in bio (commission earned)", "commission earned"),
    ("#adhd hack for my desk", None),
    ("so #adorable", None),
    ("badge holder, ad hoc fix", None),
    ("", None),
])
def test_sponsor_markers_are_whole_words(caption, marker):
    assert ecommerce.sponsor_marker(caption) == marker


def test_prefilter_drops_sponsored_videos_and_counts_them(capsys):
    database.init_database()
    posts = [_post("tiktok:1", caption="My new lamp #ad"), _post("tiktok:2", caption="my new lamp #adhd")]
    assert [p["id"] for p in ecommerce.prefilter(posts, now=NOW)] == ["tiktok:2"]
    assert "sponsorisées (#ad...): 1" in capsys.readouterr().out


def test_sponsor_markers_default():
    assert config.ECOMMERCE_SPONSOR_MARKERS == ["#ad", "#sponsored", "paid partnership", "commission earned"]


# --- 2. Liens de vérification en 1 clic --------------------------------------

def test_verification_links_are_url_encoded_and_target_switzerland():
    section = ecommerce_telegram.verification_section(7, "poêle en fonte & co", "cast iron skillet")
    assert section.startswith("🔍 <b>Vérifier en 1 clic :</b> ") and "\n" not in section
    assert ('href="https://www.facebook.com/ads/library/?active_status=active&amp;ad_type=all&amp;country=CH'
            '&amp;media_type=all&amp;q=po%C3%AAle+en+fonte+%26+co&amp;search_type=keyword_unordered"') in section
    assert 'href="https://trends.google.com/trends/explore?geo=CH&amp;q=po%C3%AAle+en+fonte+%26+co"' in section
    assert 'href="https://www.aliexpress.com/wholesale?SearchText=cast+iron+skillet"' in section
    assert ">Meta Ads CH</a> · <a" in section and ">AliExpress</a>" in section


@pytest.mark.parametrize("score, keyword, shown", [(7, "lamp", True), (10, "lamp", True), (6, "lamp", False),
                                                   (None, "lamp", False), (9, "  ", False)])
def test_verification_links_only_from_score_7_with_a_keyword(score, keyword, shown):
    assert bool(ecommerce_telegram.verification_section(score, keyword, keyword)) is shown


def test_supplier_keyword_falls_back_to_the_swiss_one():
    assert "SearchText=lampe" in ecommerce_telegram.verification_section(8, "lampe", "")


def test_product_card_has_the_links_after_the_affiliate_block():
    product = _product(score=8, search_keywords=["magnetic cable organizer", "b", "c"])
    affiliate = {"url": "https://beacons.ai/moi#tech", "label": "Tech"}
    card = ecommerce_telegram.format_product_message(product, affiliate)
    assert card.index("Vitrine") < card.index("Vérifier en 1 clic") < card.index("Publier :")
    assert "country=CH&amp;media_type=all&amp;q=magnetic+cable+organizer" in card
    assert "Vérifier en 1 clic" not in ecommerce_telegram.format_product_message(_product(score=6))


def test_trend_card_uses_the_french_keyword_for_switzerland():
    trend = {**TREND, "external_id": "reddit:x", "source": "Reddit", "community": "r/x", "kind": "produit",
             "url": "https://www.reddit.com/r/x/", "title": "t", "points": 1, "comments": 1,
             "arbitrage": trends.ARBITRAGE_UNKNOWN, "suggest_counts": {}}
    card = trends.format_trend_message(trend)
    assert "geo=CH&amp;q=po%C3%AAle+en+fonte" in card and "SearchText=cast+iron+skillet" in card
    assert "Vérifier en 1 clic" not in trends.format_trend_message({**trend, "score": 6})


# --- 3. Prix réels constatés -------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("Only $24.99 on Amazon, was $1,299.00", [(24.99, "USD"), (1299.0, "USD")]),
    ("CHF 49.90 chez Galaxus, 39,95 € ou 1.299,00 €", [(49.9, "CHF"), (39.95, "EUR"), (1299.0, "EUR")]),
    ("Fr. 19.– et 12 USD", [(19.0, "CHF"), (12.0, "USD")]),
    ("1’299 CHF", [(1299.0, "CHF")]),
    ("29.99EUR, US$ 15", [(29.99, "EUR"), (15.0, "USD")]),
    ("2024 model, 3 pack, 20000 $", []),                  # sans devise, ou hors bornes
    ("$0.10 coupon", []),
    ("$24.99 or $24.99", [(24.99, "USD")]),               # sans doublon
])
def test_extract_prices(text, expected):
    assert [(p["amount"], p["currency"]) for p in price_probe.extract_prices(text)] == expected


def test_query_from_text_drops_tags_mentions_and_links():
    caption = "This #tiktokmademebuyit heated lunch box @shop https://x.co/a is 🔥 amazing for work and travel ok"
    assert price_probe.query_from_text(caption) == "This heated lunch box is amazing for work"
    assert price_probe.query_from_text("#fyp #viral wow") == ""


class FakeDDGS:
    """Faux ddgs: résultats par moteur, ou exception."""

    def __init__(self, by_engine):
        self.by_engine, self.calls = by_engine, []

    def __call__(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def text(self, query, region=None, safesearch=None, max_results=None, backend=None):
        self.calls.append({"query": query, "backend": backend, "region": region, "max_results": max_results})
        rows = self.by_engine.get(backend, [])
        if isinstance(rows, Exception):
            raise rows
        return rows


@pytest.fixture
def ddg(monkeypatch):
    monkeypatch.setattr(config, "PRICE_LOOKUP", True)
    monkeypatch.setattr(scrapers, "_ddg_engines", lambda: ["yahoo", "brave"])

    def install(by_engine):
        fake = FakeDDGS(by_engine)
        monkeypatch.setattr(scrapers, "DDGS", fake)
        return fake
    return install


ROWS = [{"title": "Heated Lunch Box - $39.99", "href": "https://www.amazon.com/dp/1", "body": "Was $49.99."},
        {"title": "Lunchbox chauffante", "href": "https://www.galaxus.ch/fr/s1", "body": "CHF 54.90 livré"},
        {"title": "Same", "href": "https://www.amazon.com/dp/2", "body": "$39.99"}]


def test_lookup_returns_prices_with_their_site(ddg, capsys):
    fake = ddg({"yahoo": RuntimeError("bloqué"), "brave": ROWS})
    result = price_probe.lookup("This #fyp heated lunch box is great")
    assert result["query"] == "This heated lunch box is great price"
    assert result["prices"] == [{"amount": 39.99, "currency": "USD", "domain": "amazon.com"},
                                {"amount": 49.99, "currency": "USD", "domain": "amazon.com"},
                                {"amount": 54.9, "currency": "CHF", "domain": "galaxus.ch"}]
    assert [c["backend"] for c in fake.calls] == ["yahoo", "brave"]       # moteur en échec: le suivant
    assert fake.calls[1]["max_results"] == config.PRICE_SEARCH_RESULTS
    assert "💲 Prix constatés" in capsys.readouterr().out


def test_lookup_caps_the_number_of_prices(ddg, monkeypatch):
    monkeypatch.setattr(config, "PRICE_MAX_RESULTS", 2)
    ddg({"yahoo": ROWS})
    assert len(price_probe.lookup("heated lunch box")["prices"]) == 2


def test_lookup_never_fails(ddg):
    ddg({"yahoo": RuntimeError("x"), "brave": OSError("y")})
    assert price_probe.lookup("heated lunch box")["prices"] == []


@pytest.mark.parametrize("enabled, text", [(False, "heated lunch box"), (True, "#fyp")])
def test_lookup_skipped_when_disabled_or_without_words(ddg, monkeypatch, enabled, text):
    fake = ddg({"yahoo": ROWS})
    monkeypatch.setattr(config, "PRICE_LOOKUP", enabled)
    assert price_probe.lookup(text)["prices"] == [] and fake.calls == []


def test_prices_context_is_labelled_unverified():
    assert price_probe.prices_context({"query": "q", "prices": []}) == ""
    context = price_probe.prices_context({"query": "lunch box price", "prices": [
        {"amount": 39.99, "currency": "USD", "domain": "amazon.com"}]})
    assert context.startswith("PRIX CONSTATÉS (résultats de recherche pour « lunch box price », non vérifiés")
    assert "- 39.99 USD (amazon.com)" in context
    assert "« prix constaté »" in context and "« estimation »" in context


def test_ecommerce_pass_gives_observed_prices_to_the_qualifier(monkeypatch, apify, telegram, ddg):
    _one_video_run(apify, usageTotalUsd=0.05)
    fake = ddg({"yahoo": ROWS})
    texts = []
    monkeypatch.setattr(LLMClient, "qualify_product",
                        lambda self, text, rejected=None: texts.append(text) or dict(PRODUCT))
    telegram()
    ecommerce.run_ecommerce()
    assert fake.calls[0]["query"] == "Magnetic cable organizer price"           # légende sans hashtag
    assert "PRIX CONSTATÉS" in texts[0] and "- 39.99 USD (amazon.com)" in texts[0]
    assert texts[0].index("LÉGENDE:") < texts[0].index("PRIX CONSTATÉS")


def test_ecommerce_pass_without_prices_is_unchanged(monkeypatch, apify, telegram, ddg):
    _one_video_run(apify, usageTotalUsd=0.05)
    ddg({"yahoo": OSError("hors ligne"), "brave": []})
    texts = []
    monkeypatch.setattr(LLMClient, "qualify_product",
                        lambda self, text, rejected=None: texts.append(text) or dict(PRODUCT))
    telegram()
    assert ecommerce.run_ecommerce()["analysed"] == 1
    assert "PRIX CONSTATÉS" not in texts[0]


def test_trends_look_up_prices_for_physical_products_only(monkeypatch, web, ddg):
    fake, texts, _ = _real_pass_setup(monkeypatch, web)
    fake.product_hunt = _ph_feed(_ph_entry(11, title="Invoice chaser"))        # outil logiciel
    searches = ddg({"yahoo": ROWS})
    trends.run_trends()
    by_kind = {kind: text for text, kind in texts}
    assert "PRIX CONSTATÉS" in by_kind["produit"] and "PRIX CONSTATÉS" not in by_kind["saas"]
    assert [c["query"] for c in searches.calls] == ["Great pan price"]          # titre Reddit seulement


def test_trends_never_look_up_prices_for_google_news(monkeypatch, web, ddg):
    fake, texts, _ = _real_pass_setup(monkeypatch, web)
    monkeypatch.setattr(config, "TRENDS_GNEWS_QUERIES", ["viral product"])
    fake.gnews = {"viral product": _gnews_feed(_gnews_item("g1", "Viral heated lunch box sells out - GH"))}
    searches = ddg({"yahoo": ROWS})
    trends.run_trends()
    gnews = [text for text, kind in texts if text.startswith("SOURCE: Google News")]
    assert len(gnews) == 1 and "PRIX CONSTATÉS" not in gnews[0]
    assert [c["query"] for c in searches.calls] == ["Great pan price"]          # Reddit oui, Google News non


def test_dry_run_never_searches(ddg):
    fake = ddg({"yahoo": ROWS})
    ecommerce.run_ecommerce(dry_run=True)
    trends.run_trends(dry_run=True)
    assert fake.calls == []
