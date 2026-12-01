#!/usr/bin/env bash
# Déclenche le workflow radar.yml à l'heure (workflow_dispatch), depuis une tâche
# planifiée Windows: GitHub lance ses cron avec 8 à 10 h de retard, ou les saute.
# Les cron restent en relais; schedule_gate.py les ignore si ce lancement a réussi.
#
# Usage: trigger_radar.sh trends|ecommerce|weekly-report
# Tâches Windows (wsl.exe -d Ubuntu -e bash <chemin>/trigger_radar.sh <mode>):
#   Radar trends 07:07 tous les jours, Radar ecommerce 08:13 mardi et vendredi,
#   Radar weekly-report 19:07 dimanche. Journal: ~/.local/state/radar-trigger.log
set -u

REPO="yannick-marival/radar-opportunites"
LOG="${HOME}/.local/state/radar-trigger.log"
mode="${1:-}"

case "$mode" in
  trends|ecommerce|weekly-report) ;;
  *) echo "mode inconnu: '$mode' (attendu: trends, ecommerce, weekly-report)" >&2; exit 2 ;;
esac

mkdir -p "$(dirname "$LOG")"
log() { printf '%s %s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$mode" "$*" >> "$LOG"; }

# Au réveil du PC, le réseau peut manquer plusieurs minutes: 3 essais en 3 min
# n'ont pas suffi les 30.11 et 01.12.2026. On réessaie pendant environ 15 min.
ATTEMPTS="${RADAR_TRIGGER_ATTEMPTS:-15}"
DELAY="${RADAR_TRIGGER_DELAY:-60}"

for attempt in $(seq 1 "$ATTEMPTS"); do
  if out=$(gh workflow run radar.yml -R "$REPO" -f mode="$mode" 2>&1); then
    log "lancé (essai $attempt)"
    exit 0
  fi
  log "échec essai $attempt/$ATTEMPTS: $(printf '%s' "$out" | tr '\n' ' ' | cut -c1-300)"
  [ "$attempt" -lt "$ATTEMPTS" ] && sleep "$DELAY"
done
log "abandon après $ATTEMPTS essais"
exit 1
