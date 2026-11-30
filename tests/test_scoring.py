"""Note finale calculée en code (scoring.py): six critères pondérés, plafond dur, élimination."""
import json

import pytest

import guardrails
import scoring

# CD « Detour » constaté le 2026-11-28: noté 7/10 par le LLM pour 0,6-1 CHF par vente
DETOUR_CD = {
    "score": 7, "opportunity_type": "Affiliation Rapide", "name": "CD Detour",
    "unit_economics": "Commission 3-5 % sur 20 CHF, soit 0,6-1 CHF par vente",
    "availability_eu": "Achetable EU/CH", "availability_detail": "Amazon FR/DE, environ 20 CHF",
    "demand_signal": "Les fans demandent où acheter le CD.", "arbitrage_ch_fr": "Déjà très présent en France",
    "competition_fr_ch_be": "Saturé", "lifespan": "1-3 semaines",
    "kind": "produit", "points": 450, "comments": 60,
}

# Forte marge: 15 CHF nets sur un panier de 80 EUR
HIGH_MARGIN = {
    "score": 7, "opportunity_type": "E-commerce Physique", "product_name": "Lampe de bureau pliable",
    "category": "Bureau",
    "unit_economics": "Vente 80 EUR, achat 30 $ + port 8 $, marge nette prudente 15-18 CHF",  # borne basse 15
    "availability_eu": "Achetable EU/CH", "availability_detail": "Amazon DE, environ 80 EUR",
    "demand_proof": "Beaucoup demandent le lien et le prix.", "arbitrage_ch_fr": "Peu de contenu francophone",
    "ch_fr_market_untapped": False, "competition_fr_ch_be": "Modéré", "lifespan": "Evergreen",
    "likes": 12000, "buy_signals": 5, "emerging": False,
}


def test_detour_cd_low_margin_scores_under_5():
    detail = scoring.score_breakdown(DETOUR_CD)
    assert detail["margin_chf"] == 0.6
    assert detail["final"] < 5


def test_detour_cd_stays_capped_at_5_even_with_perfect_other_criteria():
    perfect = {**DETOUR_CD, "unit_economics": "Vente 250 CHF, soit 0,6-1 CHF par vente", "score": 10,
               "availability_detail": "Galaxus", "competition_fr_ch_be": "Quasi inexistant",
               "lifespan": "Evergreen", "points": 50000, "arbitrage": "Vierge en CH/FR (indice)",
               "arbitrage_ch_fr": "Marché vierge"}
    detail = scoring.score_breakdown(perfect)
    assert sum(detail["notes"][k] * scoring.WEIGHTS[k] for k in scoring.WEIGHTS) > 5
    assert detail["final"] == 5.0 and detail["capped"]


def test_high_margin_basket_80_scores_7_or_more():
    detail = scoring.score_breakdown(HIGH_MARGIN)
    assert detail["margin_chf"] == 15.0 and detail["price"] == 80.0
    assert detail["notes"]["marge"] == 9 and detail["notes"]["panier"] == 7
    assert detail["final"] >= 7 and not detail["capped"]


def test_weights_are_the_agreed_ones():
    assert scoring.WEIGHTS == {"marge": 0.30, "panier": 0.10, "demande": 0.25, "concurrence": 0.15,
                               "facilite_eu_ch": 0.10, "duree_de_vie": 0.10}


def test_weighted_sum_on_10_rounded_to_one_decimal():
    assert sum(scoring.WEIGHTS.values()) == pytest.approx(1.0)
    detail = scoring.score_breakdown(HIGH_MARGIN)
    expected = sum(detail["notes"][k] * scoring.WEIGHTS[k] for k in scoring.WEIGHTS)
    assert detail["final"] == pytest.approx(round(expected, 1), abs=0.051)
    assert detail["final"] == round(detail["final"], 1)


def test_cap_is_on_margin_under_4_only():
    at_4 = {**HIGH_MARGIN, "unit_economics": "Vente 80 EUR, marge nette prudente 4-5 CHF"}
    low_bound_3 = {**HIGH_MARGIN, "unit_economics": "Vente 80 EUR, marge nette prudente 3-4 CHF"}
    assert scoring.score_breakdown(low_bound_3)["capped"] == "marge"   # borne basse 3 < 4
    under_4 = {**HIGH_MARGIN, "unit_economics": "Vente 80 EUR, marge nette prudente 3-3,9 CHF",
               "competition_fr_ch_be": "Quasi inexistant", "availability_detail": "Galaxus"}
    assert not scoring.score_breakdown(at_4)["capped"]
    assert scoring.score_breakdown(under_4)["final"] <= 5


@pytest.mark.parametrize("margin, note", [(None, 1), (0.5, 1), (1, 2), (3.9, 3), (4, 5), (6, 7), (10, 8),
                                          (15, 9), (25, 10)])
def test_margin_note(margin, note):
    assert scoring.note_margin(margin) == note


def test_unreadable_margin_gets_note_1():
    detail = scoring.score_breakdown({**HIGH_MARGIN, "unit_economics": "Inconnu: vérifier le prix fournisseur"})
    assert detail["margin_chf"] is None and detail["notes"]["marge"] == 1


def test_unreadable_margin_is_capped_at_5_even_with_perfect_other_criteria():
    perfect = {**HIGH_MARGIN, "unit_economics": "Inconnu: vérifier la commission", "score": 10,
               "availability_detail": "Galaxus, environ 250 CHF", "competition_fr_ch_be": "Quasi inexistant",
               "likes": 200000, "buy_signals": 15}
    detail = scoring.score_breakdown(perfect)
    assert sum(detail["notes"][k] * scoring.WEIGHTS[k] for k in scoring.WEIGHTS) > 5
    assert detail["final"] == 5.0 and detail["capped"]


@pytest.mark.parametrize("price, note", [(None, 2), (29.9, 2), (30, 5), (59, 5), (60, 7), (99, 7), (100, 9),
                                         (150, 9), (150.5, 7), (800, 7)])
def test_basket_note(price, note):
    assert scoring.note_basket(price) == note


def test_basket_falls_back_to_availability_detail():
    item = {"unit_economics": "Commission 5 %, soit environ 4 CHF", "availability_detail": "Galaxus, environ 120 CHF"}
    assert scoring.basket_price(item) == 120.0


@pytest.mark.parametrize("availability", ["US uniquement", "Inconnu", "", None])
def test_us_only_or_unknown_availability_is_eliminated(availability):
    detail = scoring.score_breakdown({**HIGH_MARGIN, "availability_eu": availability})
    assert detail["final"] == 1.0 and detail["notes"] is None and detail["eliminated"]


@pytest.mark.parametrize("detail, note", [("Galaxus, environ 80 CHF", 10), ("Amazon FR/DE", 8),
                                          ("AliExpress, 3 semaines de livraison", 6), ("", 6)])
def test_eu_ch_ease(detail, note):
    assert scoring.note_eu_ch({"availability_eu": guardrails.AVAILABLE_EU, "availability_detail": detail}) == note


@pytest.mark.parametrize("level, note", [("Très saturé", 2), ("Saturé", 4), ("Modéré", 6), ("Faible", 8),
                                         ("Quasi inexistant", 10)])
def test_competition_levels_from_llm(level, note):
    assert scoring.note_competition({"competition_fr_ch_be": level}) == note


def test_competition_blends_llm_and_heuristics_and_defaults_to_saturated():
    assert scoring.note_competition({}) == scoring.COMPETITION_UNKNOWN
    assert scoring.note_competition({"arbitrage": "Vierge en CH/FR (indice)"}) == 10
    blended = scoring.note_competition({"competition_fr_ch_be": "Faible", "ch_fr_market_untapped": False})
    assert blended == 6  # (8 + 4) / 2
    assert scoring.note_competition({"arbitrage_ch_fr": "Marché saturé en France"}) == 3


@pytest.mark.parametrize("level, note", [("Flash", 2), ("1-3 semaines", 5), ("3-6 semaines", 7),
                                         ("Evergreen", 9)])
def test_lifespan_levels_from_llm(level, note):
    assert scoring.note_lifespan({"lifespan": level}) == note


def test_lifespan_heuristics():
    assert scoring.note_lifespan({}) == scoring.LIFESPAN_UNKNOWN
    assert scoring.note_lifespan({"kind": "evenement"}) == 2
    assert scoring.note_lifespan({"name": "Pull de Noël"}) == 5
    assert scoring.note_lifespan({"category": "Cuisine"}) == 9
    assert scoring.note_lifespan({"category": "Achat groupé"}) == 5  # « chat » dans « achat » ne compte pas


def test_demand_uses_source_signal_and_llm_as_minor_input():
    strong = {"likes": 150000, "buy_signals": 12, "score": 1}
    weak = {"likes": 300, "buy_signals": 0, "score": 10}
    assert scoring.note_demand(strong) > scoring.note_demand(weak)
    assert scoring.note_demand(strong) == pytest.approx(0.7 * 10 + 0.3 * 1)
    no_proof = {"points": 10, "comments": 0, "demand_signal": "Aucune demande de lien ni de prix", "score": 5}
    assert scoring.note_demand(no_proof) == pytest.approx(0.7 * (2 + 3) / 2 + 0.3 * 5)


def test_apply_replaces_llm_score_and_logs_six_notes(capsys):
    analysis = dict(DETOUR_CD)
    assert scoring.apply(analysis, {"points": 450}, "x:1")
    assert analysis["llm_score"] == 7 and analysis["score"] < 5
    line = [l for l in capsys.readouterr().out.splitlines() if "SCORE_JSON" in l][0]
    log = json.loads(line.split("SCORE_JSON ", 1)[1])
    assert log["ref"] == "x:1" and log["final"] == analysis["score"] and log["llm_score"] == 7
    assert set(log["notes"]) == set(scoring.WEIGHTS)


def test_apply_leaves_saas_to_the_llm(capsys):
    saas = {"score": 8, "opportunity_type": "Micro-SaaS / Outil IA", "unit_economics": "soit 1 $ par client"}
    assert not scoring.apply(saas) and saas["score"] == 8 and "llm_score" not in saas
    assert "SCORE_JSON" not in capsys.readouterr().out


def test_guardrail_cap_bites_on_decimal_scores():
    analysis = {"score": 6.8, "risks": "aucun"}
    assert guardrails._cap(analysis, 6, "test") and analysis["score"] == 6


# Chaise de garage avec robinet à bière (leads.db, trend #21): 800 $, article Google News sans
# engagement, noté 7 par le LLM. Demande faible: plus jamais de fiche, quelle que soit la marge.
BEER_CHAIR = {
    "score": 7, "opportunity_type": "Affiliation Rapide", "name": "Chaise de garage avec robinet à bière",
    "unit_economics": "Commission 5 % sur 800 $ ≈ 40 $, marge nette prudente 35-40 $ par vente",
    "availability_eu": "Achetable EU/CH", "availability_detail": "", "source": "Google News", "kind": "produit",
    "points": 0, "comments": 0, "demand_signal": "Article de presse, aucune demande d'achat visible",
    "arbitrage": "Vierge en CH/FR (indice)",
}


def test_beer_chair_without_demand_is_capped_at_6():
    detail = scoring.score_breakdown(BEER_CHAIR)
    assert detail["notes"]["demande"] < scoring.DEMAND_MIN_NOTE and detail["notes"]["panier"] == 7
    assert sum(detail["notes"][k] * scoring.WEIGHTS[k] for k in scoring.WEIGHTS) > 6
    assert detail["final"] == 6.0 and detail["capped"] == "demande"


def test_demand_gate_is_strictly_under_5():
    base = {**HIGH_MARGIN, "llm_score": 5}
    at_5 = scoring.score_breakdown({**base, "likes": 1000, "buy_signals": 2})   # (4 + 6) / 2 * 0.7 + 1.5 = 5.0
    assert at_5["notes"]["demande"] == pytest.approx(5.0) and at_5["capped"] is False


def test_margin_reads_the_prudent_lower_bound():
    assert scoring.margin_chf({"unit_economics": "Vente 39 CHF, marge nette prudente 2-4,5 CHF"}) == 2.0
    assert scoring.margin_chf(DETOUR_CD) == 0.6
    # la règle 7 de guardrails garde la borne haute
    assert guardrails.estimated_gain(DETOUR_CD["unit_economics"]) == 1.0
