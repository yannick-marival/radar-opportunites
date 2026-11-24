"""Liens d'affiliation (affiliate_matcher): correspondance déterministe insensible à la casse,
vitrine par défaut, affiliates.json absent ou illisible, fichier personnel ignoré par git."""
import json
import os
import subprocess

import pytest

import affiliate_matcher
import config
from affiliate_matcher import load_affiliates, match_affiliate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RULES = {
    "default_showcase": "https://beacons.ai/moi",
    "rules": [
        {"keywords": ["car", "diffuser", "auto"], "label": "Accessoires Auto", "url": "https://beacons.ai/moi#auto"},
        {"keywords": ["automation", "n8n", "make", "workflow"], "label": "Outils IA & Auto",
         "url": "https://beacons.ai/moi#tech"},
        {"keywords": ["cable organizer"], "label": "Bureau", "url": "https://beacons.ai/moi#bureau"},
    ],
}


def _write(tmp_path, data, name="affiliates.json"):
    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return str(path)


@pytest.fixture
def rules(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AFFILIATES_PATH", _write(tmp_path, RULES))
    return load_affiliates()


def _product(name="Gadget", category="", keywords=("a", "b", "c")):
    return {"product_name": name, "category": category, "search_keywords": list(keywords)}


def test_exact_keyword_match_returns_the_rule_url_and_label(rules):
    match = match_affiliate(_product("Diffuseur", keywords=["car diffuser", "vent clip", "aroma"]), rules)
    assert match == {"url": "https://beacons.ai/moi#auto", "label": "Accessoires Auto", "matched": "car",
                     "demo": False}


@pytest.mark.parametrize("product", [
    _product(keywords=["CAR Phone Holder", "x", "y"]),
    _product(name="Support AUTO magnétique"),
    _product(category="Accessoires Auto"),
    _product(keywords=["Cars dashboard mount", "x", "y"]),       # pluriel
])
def test_matching_is_case_insensitive_on_name_category_and_keywords(rules, product):
    assert match_affiliate(product, rules)["label"] == "Accessoires Auto"


def test_multi_word_keyword_and_rule_order(rules):
    assert match_affiliate(_product(keywords=["magnetic Cable Organizer", "x", "y"]), rules)["label"] == "Bureau"
    # deux règles possibles: la première du fichier l'emporte (déterministe)
    both = _product(keywords=["car vacuum", "workflow board", "x"])
    assert match_affiliate(both, rules)["label"] == "Accessoires Auto"


@pytest.mark.parametrize("word", ["card holder", "cartoon lamp", "makeup brush", "automatic"])
def test_keywords_match_whole_words_only(rules, word):
    match = match_affiliate(_product(keywords=[word, "x", "y"]), rules)
    assert match["label"] == "Vitrine" and match["matched"] is None


def test_no_rule_falls_back_to_default_showcase(rules):
    assert match_affiliate(_product("Lampe de lecture", "Maison", ["book light", "x", "y"]), rules) == \
        {"url": "https://beacons.ai/moi", "label": "Vitrine", "matched": None, "demo": False}


def test_no_rule_and_no_showcase_returns_none(tmp_path):
    affiliates = load_affiliates(_write(tmp_path, {"rules": RULES["rules"]}), str(tmp_path / "absent.json"))
    assert match_affiliate(_product(keywords=["book light", "x", "y"]), affiliates) is None


def test_missing_affiliates_json_uses_the_example_flagged_as_demo(tmp_path):
    affiliates = load_affiliates(str(tmp_path / "absent.json"), os.path.join(ROOT, "affiliates.example.json"))
    assert affiliates["demo"] is True
    match = match_affiliate(_product(keywords=["n8n workflow template", "x", "y"]), affiliates)
    assert match == {"url": "https://beacons.ai/votre-profil#tech", "label": "Outils IA & Auto",
                     "matched": "n8n", "demo": True}


def test_no_file_at_all_returns_none_without_crashing(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AFFILIATES_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(config, "AFFILIATES_EXAMPLE_PATH", str(tmp_path / "absent.example.json"))
    assert load_affiliates() is None
    assert match_affiliate(_product()) is None


@pytest.mark.parametrize("content", ["{pas du json", "[1, 2]"])
def test_unreadable_file_returns_none_with_a_warning(tmp_path, capsys, content):
    assert load_affiliates(_write(tmp_path, content), str(tmp_path / "absent.json")) is None
    assert "Affiliation" in capsys.readouterr().out


def test_invalid_rules_are_skipped(tmp_path):
    data = {"default_showcase": "javascript:alert(1)", "rules": [
        {"keywords": ["car"], "label": "Sans URL"},
        {"keywords": ["car"], "label": "Pas http", "url": "ftp://x"},
        {"keywords": [], "label": "Sans mot-clé", "url": "https://x"},
        {"keywords": [" CAR "], "label": "OK", "url": " https://ok "},
    ]}
    affiliates = load_affiliates(_write(tmp_path, data), str(tmp_path / "absent.json"))
    assert affiliates["default_showcase"] is None
    assert affiliates["rules"] == [{"keywords": ["car"], "label": "OK", "url": "https://ok"}]


def test_relative_paths_are_resolved_from_the_project_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "AFFILIATES_PATH", "absent-affiliates-for-test.json")
    monkeypatch.setattr(config, "AFFILIATES_EXAMPLE_PATH", "affiliates.example.json")
    monkeypatch.chdir(tmp_path)  # dossier courant sans aucun fichier
    assert load_affiliates()["demo"] is True


def test_example_file_matches_the_documented_format():
    with open(os.path.join(ROOT, "affiliates.example.json"), encoding="utf-8") as f:
        data = json.load(f)
    assert data["default_showcase"] == "https://beacons.ai/votre-profil"
    assert [r["label"] for r in data["rules"]] == ["Accessoires Auto", "Outils IA & Auto"]


def test_personal_affiliates_json_is_ignored_by_git():
    with open(os.path.join(ROOT, ".gitignore"), encoding="utf-8") as f:
        patterns = [line.strip() for line in f if line.strip() and not line.startswith("#")]
    assert "affiliates.json" in patterns
    assert not any("example" in p for p in patterns)
    if os.path.isdir(os.path.join(ROOT, ".git")):  # la copie du contrôle par mutation n'est pas un dépôt
        ignored = subprocess.run(["git", "check-ignore", "-q", "affiliates.json"], cwd=ROOT)
        example = subprocess.run(["git", "check-ignore", "-q", "affiliates.example.json"], cwd=ROOT)
        assert ignored.returncode == 0 and example.returncode == 1
    assert affiliate_matcher.PROJECT_DIR == ROOT
