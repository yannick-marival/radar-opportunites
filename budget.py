"""
Gouvernance financière: coût réel de chaque passage et coupe-circuit hebdomadaire.

- Chaque passage réel (radar, --ecommerce) enregistre une ligne dans la table
  run_costs de leads.db: date (UTC), mode, coût Apify, coût LLM, éléments analysés,
  alertes envoyées. Aucun pseudo, aucun texte de post.
- Coût Apify d'un run: champ usageTotalUsd renvoyé par l'API Apify. S'il manque,
  le plafond du run (max_total_charge_usd) est compté: on surestime plutôt que de
  sous-estimer (fail closed).
- Coupe-circuit: avant chaque run Apify payant, si la dépense des 7 derniers jours
  (runs enregistrés + runs déjà lancés pendant ce passage) atteint WEEKLY_MAX_BUDGET_USD,
  ou la dépasserait avec le plafond du run à venir, le run est sauté. Les anciens runs
  sans plafond (X, TikTok et Instagram du radar principal) ne sont sautés qu'une fois
  le budget atteint. Les sources gratuites (Hacker News,
  DuckDuckGo) et l'analyse LLM continuent.
"""
from typing import Any, Dict, Optional

import config
import database

# Coût Apify des runs lancés pendant le passage en cours (pas encore dans run_costs)
SESSION: Dict[str, float] = {"apify_usd": 0.0}


def reset_session() -> None:
    SESSION["apify_usd"] = 0.0


def apify_run_cost(run: Optional[Dict[str, Any]], cap_usd: Optional[float]) -> float:
    """Coût réel d'un run Apify (usageTotalUsd), sinon son plafond, sinon 0."""
    value = (run or {}).get("usageTotalUsd")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
        return float(value)
    return float(cap_usd or 0.0)


def add_apify_cost(run: Optional[Dict[str, Any]], cap_usd: Optional[float], label: str) -> float:
    """Ajoute le coût du run au passage en cours et le retourne."""
    cost = apify_run_cost(run, cap_usd)
    if (run or {}).get("usageTotalUsd") is None:
        print(f"  ⚠️ {label}: coût réel non renvoyé par Apify, "
              + (f"plafond de {cap_usd} $ compté" if cap_usd else "run sans plafond, rien compté"))
    SESSION["apify_usd"] += cost
    return cost


def weekly_spent() -> float:
    """Dépense des 7 derniers jours: runs enregistrés + runs Apify du passage en cours."""
    return database.costs_since_days(7) + SESSION["apify_usd"]


def apify_blocked(planned_usd: float, label: str) -> bool:
    """True (et message) si le run Apify à venir ferait dépasser le budget hebdomadaire."""
    spent = weekly_spent()
    limit = config.WEEKLY_MAX_BUDGET_USD
    if spent < limit and spent + planned_usd <= limit:
        return False
    print(f"  🛑 {label}: coupe-circuit budgétaire, {spent:.2f} $ dépensés sur 7 jours + {planned_usd:.2f} $ "
          f"de plafond pour ce run > budget de {limit:.2f} $ (WEEKLY_MAX_BUDGET_USD), run Apify sauté")
    return True


def record_run(mode: str, llm_cost_usd: float, items_analyzed: int, alerts_sent: int) -> None:
    """Enregistre le passage (coût Apify du passage en cours) puis remet le compteur à zéro."""
    database.record_run_cost(mode, SESSION["apify_usd"], llm_cost_usd, items_analyzed, alerts_sent)
    reset_session()
