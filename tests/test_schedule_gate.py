"""Lot 5: aiguillage du workflow (heure de Zurich), cohérence de radar.yml, sauvegarde chiffrée."""
import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import encrypt_db  # noqa: E402
import schedule_gate  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = open(os.path.join(ROOT, ".github", "workflows", "radar.yml"), encoding="utf-8").read()

WINTER_TUE = datetime(2026, 1, 13, tzinfo=timezone.utc)   # mardi, Zurich en UTC+1
SUMMER_TUE = datetime(2026, 7, 14, tzinfo=timezone.utc)   # mardi, Zurich en UTC+2
LOCAL_HOUR = {"trends": 7, "ecommerce": 8, "weekly-report": 19}
LOCAL_MINUTE = {"trends": 7, "ecommerce": 13, "weekly-report": 7}
LOCAL_DAYS = {"trends": set(range(7)), "ecommerce": {1, 4}, "weekly-report": {6}}  # lundi = 0


def at(day, hour, minute=0):
    return day.replace(hour=hour, minute=minute)


# --- Aiguillage --------------------------------------------------------------

def test_winter_keeps_cet_entry_and_skips_cest_entry():
    assert schedule_gate.resolve("schedule", "7 6 * * *", "", at(WINTER_TUE, 6))[0] == "trends"
    assert schedule_gate.resolve("schedule", "7 5 * * *", "", at(WINTER_TUE, 5))[0] == ""


def test_summer_keeps_cest_entry_and_skips_cet_entry():
    assert schedule_gate.resolve("schedule", "7 5 * * *", "", at(SUMMER_TUE, 5))[0] == "trends"
    assert schedule_gate.resolve("schedule", "7 6 * * *", "", at(SUMMER_TUE, 6))[0] == ""


def test_delayed_cron_keeps_its_verdict():
    """GitHub lance souvent les cron en retard: la décision ne dépend pas de l'heure."""
    assert schedule_gate.resolve("schedule", "7 6 * * *", "", at(WINTER_TUE, 7, 55))[0] == "trends"
    # l'entrée d'été lancée avec 90 min de retard en hiver tombe à 07:30 à Zurich: toujours ignorée
    assert schedule_gate.resolve("schedule", "7 5 * * *", "", at(WINTER_TUE, 6, 30))[0] == ""


def test_dst_switch_day():
    """29 mars 2026: passage à l'heure d'été à 01:00 UTC, le cron d'été vaut dès le matin."""
    switch = datetime(2026, 3, 29, tzinfo=timezone.utc)
    assert schedule_gate.resolve("schedule", "7 5 * * *", "", at(switch, 5))[0] == "trends"
    assert schedule_gate.resolve("schedule", "7 6 * * *", "", at(switch, 6))[0] == ""
    back = datetime(2026, 10, 25, tzinfo=timezone.utc)  # retour à l'heure d'hiver
    assert schedule_gate.resolve("schedule", "7 6 * * *", "", at(back, 6))[0] == "trends"
    assert schedule_gate.resolve("schedule", "7 5 * * *", "", at(back, 5))[0] == ""


def _next_matching(base, dow_field):
    """Premier jour à partir de base dont le jour de semaine cron (dimanche = 0) convient."""
    days = set(range(7)) if dow_field == "*" else {int(d) for d in dow_field.split(",")}
    for i in range(7):
        day = base + timedelta(days=i)
        if (day.weekday() + 1) % 7 in days:
            return day
    raise AssertionError(dow_field)


@pytest.mark.parametrize("cron", list(schedule_gate.SCHEDULES))
def test_each_valid_entry_fires_at_the_lausanne_time(cron):
    minute, hour, _, _, dow = cron.split()
    mode, offset = schedule_gate.SCHEDULES[cron]
    day = _next_matching(WINTER_TUE if offset == 1 else SUMMER_TUE, dow)
    now = day.replace(hour=int(hour), minute=int(minute))
    assert schedule_gate.resolve("schedule", cron, "", now)[0] == mode
    local = now.astimezone(schedule_gate.ZURICH)
    assert (local.hour, local.minute) == (LOCAL_HOUR[mode], LOCAL_MINUTE[mode])
    assert local.weekday() in LOCAL_DAYS[mode]
    expected_days = {(d + 1) % 7 for d in LOCAL_DAYS[mode]}
    assert (set(range(7)) if dow == "*" else {int(d) for d in dow.split(",")}) == expected_days


def test_each_mode_has_a_winter_and_a_summer_entry():
    for mode in LOCAL_HOUR:
        assert sorted(o for m, o in schedule_gate.SCHEDULES.values() if m == mode) == [1, 2]


def test_manual_dispatch():
    assert schedule_gate.resolve("workflow_dispatch", "", "ecommerce", WINTER_TUE)[0] == "ecommerce"
    assert schedule_gate.resolve("workflow_dispatch", "", "radar", WINTER_TUE)[0] == "radar"
    assert schedule_gate.resolve("workflow_dispatch", "", "rm -rf", WINTER_TUE)[0] is None


def test_unknown_cron_or_event_is_an_error():
    assert schedule_gate.resolve("schedule", "*/5 * * * *", "", WINTER_TUE)[0] is None
    assert schedule_gate.resolve("push", "", "", WINTER_TUE)[0] is None


def test_main_writes_github_output(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("REQUESTED_MODE", "weekly-report")
    assert schedule_gate.main() == 0
    assert out.read_text(encoding="utf-8") == "mode=weekly-report\nargs=--weekly-report\n"
    monkeypatch.setenv("REQUESTED_MODE", "inconnu")
    assert schedule_gate.main() == 1


def test_modes_map_to_radar_flags():
    assert schedule_gate.MODES == {"trends": "--trends", "ecommerce": "--ecommerce",
                                   "weekly-report": "--weekly-report", "radar": ""}



# --- Anti-doublon (déclenchement externe + cron en relais) --------------------

def run(title, created, status="completed", conclusion="success"):
    return {"display_title": title, "created_at": created, "status": status, "conclusion": conclusion}


NOW = datetime(2026, 11, 28, 14, 40, tzinfo=timezone.utc)  # cron arrivé à 15:40 à Zurich


def test_cron_skipped_after_successful_dispatch_same_zurich_day():
    runs = [run("manuel trends", "2026-11-28T06:07:30Z")]
    assert schedule_gate.already_dispatched_today("trends", NOW, runs)


def test_cron_kept_when_dispatch_failed_or_other_mode_or_other_day():
    assert not schedule_gate.already_dispatched_today(
        "trends", NOW, [run("manuel trends", "2026-11-28T06:07:30Z", conclusion="failure")])
    assert not schedule_gate.already_dispatched_today(
        "trends", NOW, [run("manuel ecommerce", "2026-11-28T07:13:00Z")])
    # 22:59 UTC la veille = 23:59 à Zurich le 27: pas le même jour
    assert not schedule_gate.already_dispatched_today(
        "trends", NOW, [run("manuel trends", "2026-11-27T22:59:00Z")])
    assert schedule_gate.already_dispatched_today(
        "trends", NOW, [run("manuel trends", "2026-11-27T23:00:00Z")])


def test_dispatch_still_running_counts():
    runs = [run("manuel ecommerce", "2026-11-28T07:13:00Z", status="in_progress", conclusion=None)]
    assert schedule_gate.already_dispatched_today("ecommerce", NOW, runs)


def test_zurich_day_start_follows_dst():
    assert schedule_gate.zurich_day_start_utc(NOW) == datetime(2026, 11, 27, 23, tzinfo=timezone.utc)
    summer = datetime(2026, 7, 14, 12, tzinfo=timezone.utc)
    assert schedule_gate.zurich_day_start_utc(summer) == datetime(2026, 7, 13, 22, tzinfo=timezone.utc)


def _gate(monkeypatch, tmp_path, event, schedule="", requested="", runs=None, error=None):
    out = tmp_path / "out"
    out.write_text("", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("SCHEDULE", schedule)
    monkeypatch.setenv("REQUESTED_MODE", requested)
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "jeton-de-test")
    calls = []

    def fake_fetch(repo, token, since):
        calls.append((repo, token, since))
        if error:
            raise error
        return runs or []
    monkeypatch.setattr(schedule_gate, "fetch_dispatch_runs", fake_fetch)
    code = schedule_gate.main()
    return code, out.read_text(encoding="utf-8"), calls


def test_main_skips_cron_already_dispatched(monkeypatch, tmp_path):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cron = next(c for c, (m, o) in schedule_gate.SCHEDULES.items()
                if m == "trends" and o == schedule_gate.zurich_offset_hours(datetime.now(timezone.utc)))
    code, out, calls = _gate(monkeypatch, tmp_path, "schedule", cron, runs=[run("manuel trends", today)])
    assert code == 0 and out == "mode=\nargs=\n"
    assert calls and calls[0][:2] == ("owner/repo", "jeton-de-test")


def test_main_runs_cron_when_api_fails(monkeypatch, tmp_path):
    cron = next(c for c, (m, o) in schedule_gate.SCHEDULES.items()
                if m == "trends" and o == schedule_gate.zurich_offset_hours(datetime.now(timezone.utc)))
    code, out, _ = _gate(monkeypatch, tmp_path, "schedule", cron, error=OSError("réseau"))
    assert code == 0 and out == "mode=trends\nargs=--trends\n"


def test_main_never_checks_api_for_manual_dispatch(monkeypatch, tmp_path):
    code, out, calls = _gate(monkeypatch, tmp_path, "workflow_dispatch", requested="trends",
                             runs=[run("manuel trends", "2026-11-28T06:07:30Z")])
    assert code == 0 and out == "mode=trends\nargs=--trends\n" and calls == []


def test_workflow_run_name_matches_dispatch_title_and_gate_gets_token():
    assert "format('manuel {0}', inputs.mode)" in WORKFLOW
    assert schedule_gate.dispatch_title("trends") == "manuel trends"
    gate = WORKFLOW.split("id: gate", 1)[1].split("- name:", 1)[0]
    assert "GITHUB_TOKEN: ${{ github.token }}" in gate
    assert re.search(r"^  actions: read$", WORKFLOW, flags=re.M)


def test_trigger_script_modes_match_gate():
    script = open(os.path.join(ROOT, "trigger_radar.sh"), encoding="utf-8").read()
    modes = re.search(r"^  ([\w|-]+)\) ;;$", script, flags=re.M).group(1).split("|")
    assert set(modes) == {m for m, _ in schedule_gate.SCHEDULES.values()}
    assert "gh workflow run radar.yml" in script and '-f mode="$mode"' in script

# --- Cohérence et sûreté de radar.yml ----------------------------------------

def test_workflow_crons_match_gate():
    crons = re.findall(r"^\s*- cron: '([^']+)'", WORKFLOW, flags=re.M)
    assert sorted(crons) == sorted(schedule_gate.SCHEDULES)


def test_workflow_dispatch_options_match_modes():
    options = re.search(r"options: \[([^\]]+)\]", WORKFLOW).group(1)
    assert {o.strip() for o in options.split(",")} == set(schedule_gate.MODES)


def test_every_action_is_pinned_to_a_commit():
    uses = re.findall(r"uses:\s*(\S+)", WORKFLOW)
    assert uses
    for ref in uses:
        assert re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", ref), ref


def test_actions_run_on_node_24():
    """Versions dont l'action.yml déclare runs.using: node24 (vérifié le 2026-11-25)."""
    assert re.findall(r"uses:\s*(\S+) # (v\S+)", WORKFLOW) == [
        ("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
        ("actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0", "v7.1.0"),
        ("actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7.0.2")]


def test_database_never_published_in_clear_nor_committed_on_current_branch():
    assert "leads.db\n" not in WORKFLOW.replace("path: leads.db", "")  # pas d'artefact de la base
    assert not re.search(r"path:\s*leads\.db", WORKFLOW)
    assert "github.ref" not in WORKFLOW
    assert "--force" not in WORKFLOW and "push -f" not in WORKFLOW
    assert "git push -q origin HEAD:refs/heads/data" in WORKFLOW
    assert "git add leads.db.encrypted" in WORKFLOW


def test_encrypted_database_ignored_on_main():
    gitignore = open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read().splitlines()
    assert "*.db.encrypted" in gitignore and "!*.db.encrypted" not in gitignore


def test_run_is_refused_without_encryption_key():
    restore = WORKFLOW.split("id: restore", 1)[1].split("- name:", 1)[0]
    assert 'if [ -z "$DB_ENCRYPTION_KEY" ]; then' in restore
    assert "exit 1" in restore.split('if [ -z "$DB_ENCRYPTION_KEY" ]; then', 1)[1].split("fi", 1)[0]


def test_save_runs_after_failed_pass():
    save = WORKFLOW.split("💾 Sauvegarde", 1)[1].split("- name:", 1)[0]
    assert "if: ${{ !cancelled() && steps.restore.outcome == 'success' }}" in save


def test_workflow_env_names_match_config():
    import config  # noqa: F401  (le module lit APIFY_API_TOKEN)
    config_src = open(os.path.join(ROOT, "config.py"), encoding="utf-8").read()
    run_step = WORKFLOW.split("🎯 Exécution du radar", 1)[1].split("- name:", 1)[0]
    names = re.findall(r"^\s+([A-Z_]+): \$\{\{ (?:secrets|vars)\.", run_step, flags=re.M)
    assert "APIFY_API_TOKEN" in names
    for name in names:
        if name.endswith("_PROVIDERS") or name in ("GROQ_API_KEY", "DEEPSEEK_API_KEY", "MAX_COST_PER_RUN"):
            continue  # lus par llm_client.py
        assert f'"{name}"' in config_src, name


def test_launch_kits_uploaded_as_artifact():
    assert "path: launches/" in WORKFLOW
    assert "if-no-files-found: ignore" in WORKFLOW


# --- Sauvegarde chiffrée -----------------------------------------------------

def test_encrypt_includes_wal_writes(tmp_path):
    """Les écritures encore dans leads.db-wal doivent se retrouver dans la copie chiffrée."""
    from cryptography.fernet import Fernet
    db, enc, out = tmp_path / "leads.db", tmp_path / "leads.db.encrypted", tmp_path / "restored.db"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (v TEXT)")
    conn.execute("INSERT INTO t VALUES ('coût Apify')")
    conn.commit()  # connexion gardée ouverte: rien n'est encore reporté dans leads.db
    key = Fernet.generate_key().decode()
    try:
        encrypt_db.encrypt_database(str(db), key, str(enc))
    finally:
        conn.close()
    encrypt_db.decrypt_database(str(enc), key, str(out))
    restored = sqlite3.connect(out)
    try:
        assert restored.execute("SELECT v FROM t").fetchall() == [("coût Apify",)]
    finally:
        restored.close()


def test_cli_key_from_argument_or_environment(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["encrypt_db.py", "encrypt", "clé-argument"])
    assert encrypt_db.cli_key() == "clé-argument"
    monkeypatch.setattr(sys, "argv", ["encrypt_db.py", "encrypt"])
    monkeypatch.setenv("DB_ENCRYPTION_KEY", "clé-env")
    assert encrypt_db.cli_key() == "clé-env"
    monkeypatch.delenv("DB_ENCRYPTION_KEY")
    with pytest.raises(SystemExit):
        encrypt_db.cli_key()


def _run_trigger(tmp_path, fails):
    """Lance trigger_radar.sh avec un faux gh qui échoue `fails` fois puis réussit."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    counter = tmp_path / "calls"
    fake = bin_dir / "gh"
    fake.write_text('#!/usr/bin/env bash\n'
                    f'n=$(( $(cat "{counter}" 2>/dev/null || echo 0) + 1 )); echo $n > "{counter}"\n'
                    f'[ $n -gt {fails} ] && exit 0\n'
                    'echo "error connecting to api.github.com" >&2; exit 1\n')
    fake.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "RADAR_TRIGGER_DELAY": "0"}
    proc = subprocess.run(["bash", os.path.join(ROOT, "trigger_radar.sh"), "ecommerce"], env=env)
    log = (tmp_path / ".local/state/radar-trigger.log").read_text(encoding="utf-8")
    return proc.returncode, int(counter.read_text()), log


def test_trigger_retries_long_enough_when_network_is_late(tmp_path):
    # 01.12.2026: réseau absent pendant plus de 3 essais au réveil du PC
    code, calls, log = _run_trigger(tmp_path, fails=5)
    assert code == 0 and calls == 6 and "lancé (essai 6)" in log


def test_trigger_gives_up_after_15_attempts(tmp_path):
    code, calls, log = _run_trigger(tmp_path, fails=99)
    assert code == 1 and calls == 15 and "abandon après 15 essais" in log
