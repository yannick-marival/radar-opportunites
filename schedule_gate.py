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
"""
import os
import sys
from datetime import datetime, timezone
from typing import Optional, Tuple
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


def main() -> int:
    mode, reason = resolve(os.getenv("GITHUB_EVENT_NAME", ""), os.getenv("SCHEDULE", ""),
                           os.getenv("REQUESTED_MODE", ""), datetime.now(timezone.utc))
    print(("❌ " if mode is None else "🗓️ ") + reason)
    if mode is None:
        return 1
    output = os.getenv("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            f.write(f"mode={mode}\nargs={MODES.get(mode, '')}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
