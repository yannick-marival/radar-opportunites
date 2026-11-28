"""
Aiguillage du workflow GitHub Actions (.github/workflows/radar.yml).

GitHub n'accepte les cron qu'en UTC. Chaque créneau existe donc deux fois:
une entrée pour l'heure d'hiver de Zurich (CET, UTC+1) et une pour l'heure
d'été (CEST, UTC+2). Ce script garde l'entrée qui correspond au décalage de
Zurich du jour et ignore l'autre. Le test porte sur le décalage et non sur
l'heure: un cron que GitHub lance avec du retard reste valide.

Usage (dans le workflow):
    GITHUB_EVENT_NAME, SCHEDULE (github.event.schedule) et REQUESTED_MODE
    (inputs.mode) en variables d'environnement. Écrit mode=... et args=...
    dans $GITHUB_OUTPUT; mode vide = passage ignoré. Code de sortie 1 si le
    cron ou le mode est inconnu.

Filet anti-doublon: le radar est déclenché à l'heure par une tâche planifiée
Windows (trigger_radar.sh, workflow_dispatch), car GitHub lance les cron avec
8 à 10 h de retard ou les saute. Un cron qui arrive ensuite est ignoré si le
même mode a déjà tourné (ou tourne encore) en manuel le même jour à Zurich;
il ne sert que de relais quand le déclenchement externe a raté. Si l'API
GitHub ne répond pas, le cron tourne quand même (mieux vaut un doublon qu'un
jour sans passage).
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional, Tuple
from zoneinfo import ZoneInfo

ZURICH = ZoneInfo("Europe/Zurich")

# Mode -> arguments de radar.py
MODES = {
    "trends": "--trends",
    "ecommerce": "--ecommerce",
    "weekly-report": "--weekly-report",
    "radar": "",
}

# cron UTC -> (mode, décalage de Zurich en heures pour lequel l'entrée est valide)
# Minutes décalées de l'heure pile: GitHub retarde ou saute souvent les cron à :00
# (pic de charge). Le 27.11.2026, aucun cron de 05:00-07:00 UTC n'a été lancé.
SCHEDULES = {
    "7 6 * * *": ("trends", 1),           # tous les jours 07:07, heure d'hiver
    "7 5 * * *": ("trends", 2),           # tous les jours 07:07, heure d'été
    "13 7 * * 2,5": ("ecommerce", 1),     # mardi et vendredi 08:13, hiver
    "13 6 * * 2,5": ("ecommerce", 2),     # mardi et vendredi 08:13, été
    "7 18 * * 0": ("weekly-report", 1),   # dimanche 19:07, hiver
    "7 17 * * 0": ("weekly-report", 2),   # dimanche 19:07, été
}


def zurich_offset_hours(now_utc: datetime) -> int:
    return int(now_utc.astimezone(ZURICH).utcoffset().total_seconds() // 3600)


def resolve(event: str, schedule: str, requested: str, now_utc: datetime) -> Tuple[Optional[str], str]:
    """(mode, raison). mode None = erreur, "" = passage ignoré, sinon le mode à lancer."""
    if event == "workflow_dispatch":
        mode = (requested or "").strip()
        if mode not in MODES:
            return None, f"mode manuel inconnu: {mode!r} (attendu: {', '.join(MODES)})"
        return mode, f"lancement manuel: {mode}"
    if event == "schedule":
        entry = SCHEDULES.get((schedule or "").strip())
        if entry is None:
            return None, f"cron inconnu: {schedule!r} (absent de schedule_gate.SCHEDULES)"
        mode, offset = entry
        current = zurich_offset_hours(now_utc)
        if current != offset:
            return "", f"cron {schedule!r} prévu pour UTC+{offset}, Zurich est en UTC+{current}: ignoré"
        return mode, f"cron {schedule!r}: {mode} (Zurich UTC+{current})"
    return None, f"événement non pris en charge: {event!r}"


def dispatch_title(mode: str) -> str:
    """Nom d'un lancement manuel (run-name de radar.yml)."""
    return f"manuel {mode}"


def zurich_day_start_utc(now_utc: datetime) -> datetime:
    local = now_utc.astimezone(ZURICH)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def already_dispatched_today(mode: str, now_utc: datetime, runs: Iterable[Dict[str, Any]]) -> bool:
    """Vrai si un lancement manuel du même mode a réussi, ou n'est pas fini, depuis minuit à Zurich."""
    start = zurich_day_start_utc(now_utc)
    for run in runs:
        if run.get("display_title") != dispatch_title(mode):
            continue
        created = datetime.fromisoformat(str(run.get("created_at", "")).replace("Z", "+00:00"))
        if created < start:
            continue
        if run.get("status") != "completed" or run.get("conclusion") == "success":
            return True
    return False


def fetch_dispatch_runs(repo: str, token: str, since_utc: datetime) -> list:
    """Lancements manuels de radar.yml créés depuis since_utc (API GitHub, 100 au plus)."""
    url = (f"https://api.github.com/repos/{repo}/actions/workflows/radar.yml/runs"
           f"?event=workflow_dispatch&per_page=100&created=%3E%3D{since_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}")
    request = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response).get("workflow_runs", [])


def skip_duplicate(event: str, mode: str, now_utc: datetime) -> Tuple[bool, str]:
    """(ignorer, raison) pour un cron dont le mode a peut-être déjà tourné en manuel."""
    if event != "schedule" or not mode:
        return False, ""
    repo, token = os.getenv("GITHUB_REPOSITORY", ""), os.getenv("GITHUB_TOKEN", "")
    if not (repo and token):
        return False, "⚠️ anti-doublon inactif: GITHUB_REPOSITORY ou GITHUB_TOKEN absent"
    try:
        runs = fetch_dispatch_runs(repo, token, zurich_day_start_utc(now_utc))
    except Exception as e:  # réseau, droits, JSON: on lance quand même
        return False, f"⚠️ anti-doublon inactif ({type(e).__name__}): passage lancé"
    if already_dispatched_today(mode, now_utc, runs):
        return True, f"{mode} déjà lancé en manuel aujourd'hui (Zurich): cron ignoré"
    return False, ""


def main() -> int:
    now = datetime.now(timezone.utc)
    event = os.getenv("GITHUB_EVENT_NAME", "")
    mode, reason = resolve(event, os.getenv("SCHEDULE", ""), os.getenv("REQUESTED_MODE", ""), now)
    print(("❌ " if mode is None else "🗓️ ") + reason)
    if mode is None:
        return 1
    skip, why = skip_duplicate(event, mode, now)
    if why:
        print(("🗓️ " if skip else "") + why)
    if skip:
        mode = ""
    output = os.getenv("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"mode={mode}\nargs={MODES.get(mode, '')}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
