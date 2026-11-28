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

# Le réseau peut manquer quelques secondes au réveil du PC: 3 essais.
for attempt in 1 2 3; do
  if out=$(gh workflow run radar.yml -R "$REPO" -f mode="$mode" 2>&1); then
    log "lancé (essai $attempt)"
    exit 0
  fi
  log "échec essai $attempt: $(printf '%s' "$out" | tr '\n' ' ' | cut -c1-300)"
  [ "$attempt" -lt 3 ] && sleep 60
done
exit 1
