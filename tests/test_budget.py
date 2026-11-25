"""Gouvernance financière (lot 1): table run_costs, coupe-circuit hebdomadaire Apify,
bilan --weekly-report. Base temporaire (conftest), aucun appel réseau réel."""
import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

import ai_qualifier
import budget
import config
import database
import radar
import weekly_report

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _config_value(name, **env):
    """Valeur lue par config.py dans un processus neuf, sans jamais charger le vrai .env."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("WEEKLY_",))}
    code = ("import dotenv; dotenv.load_dotenv = lambda *a, **k: False; import config; "
            f"print(config.{name})")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**clean, **env},
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def _cost_row(mode="ecommerce", apify=0.0, llm=0.0, age="-1 days", items=0, alerts=0):
    with database.get_db() as conn:
        conn.execute("""INSERT INTO run_costs (timestamp, mode, apify_cost_usd, llm_cost_usd, items_analyzed,
                        alerts_sent) VALUES (datetime('now', ?), ?, ?, ?, ?, ?)""",
                     (age, mode, apify, llm, items, alerts))
        conn.commit()


def _rows():
    with database.get_db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT mode, apify_cost_usd, llm_cost_usd, items_analyzed, alerts_sent FROM run_costs ORDER BY id")]


# --- Coût d'un run Apify ---------------------------------------------------------

@pytest.mark.parametrize("run, cap, expected", [
    ({"usageTotalUsd": 0.081}, 0.5, 0.081),
    ({"usageTotalUsd": 0}, 0.5, 0.0),          # run gratuit: 0, pas le plafond
    ({}, 0.5, 0.5),                            # champ absent: le plafond (fail closed)
    ({"usageTotalUsd": None}, 0.25, 0.25),
    ({"usageTotalUsd": "0.1"}, 0.5, 0.5),      # valeur illisible: le plafond
    ({"usageTotalUsd": -1}, 0.5, 0.5),
    ({"usageTotalUsd": True}, 0.5, 0.5),
    ({}, None, 0.0),                           # run sans plafond et sans coût: rien
    (None, 0.5, 0.5),
])
def test_apify_run_cost(run, cap, expected):
    assert budget.apify_run_cost(run, cap) == expected


def test_add_apify_cost_accumulates_and_warns_when_cost_is_missing(capsys):
    assert budget.add_apify_cost({"usageTotalUsd": 0.1}, 0.5, "TikTok (Apify)") == 0.1
    assert capsys.readouterr().out == ""
    budget.add_apify_cost({}, 0.25, "Reddit (Apify)")
    assert "Reddit (Apify): coût réel non renvoyé par Apify, plafond de 0.25 $ compté" in capsys.readouterr().out
    budget.add_apify_cost({}, None, "X (Apify)")
    assert "run sans plafond, rien compté" in capsys.readouterr().out
    assert budget.SESSION["apify_usd"] == pytest.approx(0.35)


# --- Table run_costs ---------------------------------------------------------------

def test_init_database_creates_run_costs_without_any_handle_column():
    database.init_database()
    with database.get_db() as conn:
        columns = [r["name"] for r in conn.execute("PRAGMA table_info(run_costs)")]
    assert columns == ["id", "timestamp", "mode", "apify_cost_usd", "llm_cost_usd", "items_analyzed",
                       "alerts_sent"]


def test_record_run_stores_the_session_apify_cost_then_resets_it():
    budget.add_apify_cost({"usageTotalUsd": 0.2}, 0.5, "TikTok (Apify)")
    budget.record_run("ecommerce", 0.003, 7, 2)
    assert _rows() == [{"mode": "ecommerce", "apify_cost_usd": 0.2, "llm_cost_usd": 0.003,
                        "items_analyzed": 7, "alerts_sent": 2}]
    assert budget.SESSION["apify_usd"] == 0.0
    budget.record_run("radar", 0.0, 0, 0)
    assert _rows()[1]["apify_cost_usd"] == 0.0


def test_costs_since_days_counts_only_the_last_7_days():
    database.init_database()
    _cost_row(apify=0.4, llm=0.1, age="-6 days")
    _cost_row(apify=0.3, age="-1 hours")
    _cost_row(apify=5.0, age="-8 days")        # trop ancien
    assert database.costs_since_days(7) == pytest.approx(0.8)


def test_costs_since_days_works_before_init_database():
    assert database.costs_since_days(7) == 0.0  # table créée à la volée


# --- Coupe-circuit ---------------------------------------------------------------

def test_budget_defaults_and_env_overrides():
    assert config.WEEKLY_MAX_BUDGET_USD == 2.0 and config.WEEKLY_REPORT_MIN_SCORE == 7
    assert _config_value("WEEKLY_MAX_BUDGET_USD") == "2.0"
    assert _config_value("WEEKLY_MAX_BUDGET_USD", WEEKLY_MAX_BUDGET_USD="5") == "5.0"
    assert _config_value("WEEKLY_REPORT_MIN_SCORE") == "7"
    assert _config_value("WEEKLY_REPORT_MIN_SCORE", WEEKLY_REPORT_MIN_SCORE="8") == "8"


@pytest.mark.parametrize("spent, planned, blocked", [
    (0.0, 0.5, False),
    (1.5, 0.5, False),      # exactement le budget: autorisé
    (1.51, 0.5, True),      # le plafond du run ferait dépasser
    (2.0, 0.0, True),       # budget atteint: même un run sans plafond est bloqué
    (1.99, 0.0, False),
])
def test_apify_blocked_boundaries(spent, planned, blocked, capsys):
    database.init_database()
    if spent:
        _cost_row(apify=spent)
    assert budget.apify_blocked(planned, "TikTok (Apify)") is blocked
    out = capsys.readouterr().out
    assert ("coupe-circuit budgétaire" in out) is blocked
    if blocked:
        assert "WEEKLY_MAX_BUDGET_USD" in out and "TikTok (Apify)" in out


def test_apify_blocked_counts_runs_already_launched_in_this_pass():
    database.init_database()
    _cost_row(apify=1.0)
    assert budget.apify_blocked(0.5, "Reddit (Apify)") is False
    budget.add_apify_cost({"usageTotalUsd": 0.6}, 0.5, "Reddit (Apify)")
    assert budget.apify_blocked(0.5, "Reddit (Apify)") is True


def test_apify_blocked_follows_the_configured_budget(monkeypatch):
    database.init_database()
    _cost_row(apify=2.5)
    assert budget.apify_blocked(0.5, "x") is True
    monkeypatch.setattr(config, "WEEKLY_MAX_BUDGET_USD", 5.0)
    assert budget.apify_blocked(0.5, "x") is False


def test_old_spending_does_not_block():
    database.init_database()
    _cost_row(apify=10.0, age="-8 days")
    assert budget.apify_blocked(0.5, "x") is False


# --- Radar principal: passage enregistré, même après une erreur ----------------------

def test_radar_run_is_recorded_with_apify_and_llm_costs(monkeypatch):
    def fake_run(dry_run):
        budget.add_apify_cost({"usageTotalUsd": 0.25}, 0.25, "Reddit (Apify)")
        radar.RUN_TOTALS.update(analyzed=12, alerts=3)
    monkeypatch.setattr(radar, "_run_radar", fake_run)
    monkeypatch.setattr(ai_qualifier, "_llm_client", SimpleNamespace(total_cost=0.0125))
    radar.run_radar()
    assert _rows() == [{"mode": "radar", "apify_cost_usd": 0.25, "llm_cost_usd": 0.0125,
                        "items_analyzed": 12, "alerts_sent": 3}]


def test_radar_run_is_recorded_even_after_a_crash(monkeypatch):
    def crash(dry_run):
        budget.add_apify_cost({"usageTotalUsd": 0.2}, 0.25, "Reddit (Apify)")
        raise RuntimeError("boom")
    monkeypatch.setattr(radar, "_run_radar", crash)
    with pytest.raises(RuntimeError):
        radar.run_radar()
    assert _rows()[0]["apify_cost_usd"] == 0.2 and _rows()[0]["llm_cost_usd"] == 0.0


def test_radar_run_starts_from_a_clean_session(monkeypatch):
    budget.SESSION["apify_usd"] = 9.0           # reste d'un passage précédent dans le même processus
    radar.RUN_TOTALS.update(analyzed=99, alerts=99)
    monkeypatch.setattr(radar, "_run_radar", lambda dry_run: None)
    radar.run_radar()
    assert _rows() == [{"mode": "radar", "apify_cost_usd": 0.0, "llm_cost_usd": 0.0,
                        "items_analyzed": 0, "alerts_sent": 0}]


def test_radar_dry_run_records_nothing(monkeypatch, isolated):
    monkeypatch.setattr(radar, "_run_radar", lambda dry_run: None)
    radar.run_radar(dry_run=True)
    assert not os.path.exists(isolated)


# --- Bilan hebdomadaire ----------------------------------------------------------

def _opportunity(external_id, score, age="-1 days", summary="Besoin d'un CRM", url="https://news.ycombinator.com/item?id=1"):
    with database.get_db() as conn:
        conn.execute("""INSERT INTO opportunities (external_id, created_at, platform, niche, score, monetization_type,
                        estimated_value, original_text, summary, suggested_reply, dm_closing_script, url)
                        VALUES (?, datetime('now', ?), 'Hacker News', 'saas', ?, 'm', 'v', 't', ?, 'r', 'd', ?)""",
                     (external_id, age, score, summary, url))
        conn.commit()


def _ecom(external_id, score, age="-1 days", name="Organiseur de câbles"):
    with database.get_db() as conn:
        conn.execute("""INSERT INTO ecommerce_products (external_id, created_at, platform, url, caption, buy_signals,
                        score, product_name, demand_proof, margin_potential, marketing_angle, search_keywords,
                        video_hook, risks) VALUES (?, datetime('now', ?), 'TikTok', ?, 'c', 1, ?, ?, 'd', 'm', 'a',
                        '[]', 'h', 'r')""",
                     (external_id, age, f"https://www.tiktok.com/@x/video/{external_id}", score, name))
        conn.commit()


@pytest.fixture
def week():
    database.init_database()
    _cost_row("ecommerce", apify=0.45, llm=0.01)
    _cost_row("ecommerce", apify=0.40, llm=0.02, age="-3 days")
    _cost_row("radar", apify=0.25, llm=0.07)
    _cost_row("radar", apify=9.0, llm=1.0, age="-9 days")          # hors période
    _opportunity("hn:1", 9, summary="Outil de facturation <b>simple</b>")
    _opportunity("hn:2", 6)                                         # sous le seuil
    _opportunity("hn:3", 10, age="-10 days")                        # hors période
    _ecom("1", 8, name="Lampe de lecture")
    _ecom("2", 9, age="-2 days", name="Organiseur ancien")
    _ecom("3", 7, name="Support auto")


def _collect():
    with database.get_db() as conn:
        return weekly_report.collect(conn)


def test_collect_sums_the_week_and_ranks_the_top_3(week):
    data = _collect()
    assert data["total"] == pytest.approx(1.20) and data["apify"] == pytest.approx(1.10)
    assert data["llm"] == pytest.approx(0.10) and data["runs"] == 3
    assert [(m["mode"], m["runs"]) for m in data["by_mode"]] == [("ecommerce", 2), ("radar", 1)]
    assert data["count"] == 4                                       # 9, 8, 9, 7: le 6 et le 10 ancien exclus
    assert data["cost_per_opportunity"] == pytest.approx(0.30)
    # meilleur score d'abord; à score égal, la plus récente
    assert [(o["name"], o["score"]) for o in data["top"]] == [
        ("Outil de facturation <b>simple</b>", 9), ("Organiseur ancien", 9), ("Lampe de lecture", 8)]


def test_report_threshold_is_configurable(week, monkeypatch):
    monkeypatch.setattr(config, "WEEKLY_REPORT_MIN_SCORE", 9)
    assert _collect()["count"] == 2


def test_format_report_is_escaped_html_with_links(week):
    text = weekly_report.format_report(_collect())
    assert "📊 <b>Bilan hebdomadaire du radar</b>" in text
    assert "Dépenses: <b>1.2000 $</b> (Apify 1.1000 $, LLM 0.1000 $) sur 3 passage(s)" in text
    assert "• ecommerce: 2 passage(s), 0.8800 $" in text and "• radar: 1 passage(s), 0.3200 $" in text
    assert "Opportunités ≥ 7/10: 4, coût par opportunité <b>0.3000 $</b>" in text
    assert "1. <b>Outil de facturation &lt;b&gt;simple&lt;/b&gt;</b> — 9/10 (Hacker News)" in text
    assert "(E-commerce TikTok)" in text
    assert '<a href="https://news.ycombinator.com/item?id=1">lien</a>' in text
    assert "Budget: 1.20 $ sur 2.00 $" in text
    assert "4." not in text.split("Top 3")[1]                       # 3 opportunités au plus


def test_format_report_without_opportunity_or_run():
    database.init_database()
    text = weekly_report.format_report(_collect())
    assert "Dépenses: <b>0.0000 $</b>" in text and "sur 0 passage(s)" in text
    assert "Aucune opportunité ≥ 7/10 cette semaine" in text and "Top 3" not in text


def test_cost_per_opportunity_is_not_shown_as_zero_without_any_recorded_run():
    database.init_database()
    _opportunity("hn:1", 8)
    text = weekly_report.format_report(_collect())
    assert "Opportunités ≥ 7/10: 1, coût par opportunité non calculable (aucun passage enregistré" in text
    assert "0.0000 $</b>" not in text.split("Opportunités")[1]


def test_long_titles_are_cut_and_non_http_links_dropped():
    database.init_database()
    _opportunity("hn:9", 9, summary="x" * 200, url="javascript:alert(1)")
    text = weekly_report.format_report(_collect())
    assert "x" * 79 + "…" in text and "x" * 80 not in text
    assert "javascript" not in text and "<a " not in text


class FakeTelegram:
    def __init__(self, ok=True):
        self.ok, self.payloads = ok, []

    def __call__(self, request, timeout=None):
        self.payloads.append((request.full_url.rsplit("/", 1)[1], json.loads(request.data)))
        return io.BytesIO(json.dumps({"ok": self.ok, "result": {}}).encode())


def test_weekly_report_is_sent_on_telegram(week, monkeypatch, capsys):
    fake = FakeTelegram()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    assert weekly_report.run_weekly_report() is True
    [(method, payload)] = fake.payloads
    assert method == "sendMessage" and payload["parse_mode"] == "HTML" and payload["chat_id"] == "42"
    assert "Bilan hebdomadaire" in payload["text"] and "Lampe de lecture" in payload["text"]
    assert "✅ Bilan envoyé sur Telegram" in capsys.readouterr().out


def test_weekly_report_failure_returns_false(week, monkeypatch, capsys):
    monkeypatch.setattr(urllib.request, "urlopen", FakeTelegram(ok=False))
    assert weekly_report.run_weekly_report() is False
    assert "Bilan non envoyé" in capsys.readouterr().out


def _digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def test_weekly_report_dry_run_sends_nothing_and_never_writes(week, monkeypatch, capsys, isolated):
    database.close_connection()
    before = _digest(isolated)

    def forbidden(*a, **k):
        raise AssertionError("aucun envoi en dry-run")
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    assert weekly_report.run_weekly_report(dry_run=True) is True
    out = capsys.readouterr().out
    assert "DRY-RUN" in out and "Lampe de lecture" in out and "coût par opportunité" in out
    assert _digest(isolated) == before


def test_weekly_report_dry_run_without_database_creates_nothing(isolated, capsys, monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("aucun envoi"))
    assert weekly_report.run_weekly_report(dry_run=True) is True
    assert not os.path.exists(isolated)
    assert "Aucune opportunité" in capsys.readouterr().out


def test_weekly_report_dry_run_on_an_old_database_without_run_costs(isolated, capsys):
    with database.get_db() as conn:                                  # base d'avant le lot 1
        conn.execute("CREATE TABLE opportunities (id INTEGER)")
        conn.commit()
    database.close_connection()
    assert weekly_report.run_weekly_report(dry_run=True) is True
    assert "sur 0 passage(s)" in capsys.readouterr().out


# --- CLI -----------------------------------------------------------------------

@pytest.mark.parametrize("argv, code", [(["--weekly-report"], 0), (["--weekly-report", "--dry-run"], 0)])
def test_cli_routes_weekly_report(monkeypatch, argv, code):
    calls = []
    monkeypatch.setattr(weekly_report, "run_weekly_report", lambda dry_run=False: calls.append(dry_run) or True)
    monkeypatch.setattr(sys, "argv", ["radar.py", *argv])
    with pytest.raises(SystemExit) as exit_info:
        radar.main()
    assert exit_info.value.code == code and calls == ["--dry-run" in argv]


def test_cli_weekly_report_failure_exits_1(monkeypatch):
    monkeypatch.setattr(weekly_report, "run_weekly_report", lambda dry_run=False: False)
    monkeypatch.setattr(sys, "argv", ["radar.py", "--weekly-report"])
    with pytest.raises(SystemExit) as exit_info:
        radar.main()
    assert exit_info.value.code == 1


@pytest.mark.parametrize("other", ["--ecommerce", "--explain", "--test-telegram"])
def test_cli_weekly_report_does_not_combine(monkeypatch, other, capsys):
    monkeypatch.setattr(sys, "argv", ["radar.py", "--weekly-report", other])
    with pytest.raises(SystemExit) as exit_info:
        radar.main()
    assert exit_info.value.code == 2
