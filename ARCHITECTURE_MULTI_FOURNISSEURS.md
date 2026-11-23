# Architecture Multi-Fournisseurs LLM

## Vue d'ensemble

Chaque post X jamais vu passe par une cascade à 3 rôles :

```
📥 POST X (jamais vu, texte ≥ 15 caractères)
     ↓
🔍 FILTER     groq:openai/gpt-oss-20b     oui / non : demande d'outil ?
     ↓ oui
🤖 QUALIFIER  gemini:gemini-2.5-flash     JSON validé strictement (schéma imposé)
     ↓ is_opportunity et score ≥ 5
👁️ AUDITOR    groq:qwen/qwen3.8-27b       second score, seulement si score ≥ MIN_SCORE
     ↓
✅ Opportunité stockée, alerte Telegram si score ≥ MIN_SCORE
```

Modèles vérifiés auprès des API le 2026-11-23 (Groq liste `openai/gpt-oss-20b` et `qwen/qwen3.8-27b` ; `qwen/qwen3.6-27b` n'est plus listé ; Gemini liste `models/gemini-2.5-flash`).

---

## Les 3 rôles

### 1. FILTER : pré-filtrage
- **Défaut** : `groq:openai/gpt-oss-20b`
- **Question** : l'auteur demande-t-il une recommandation d'outil ou de logiciel (alternative, outil pour une tâche, outil actuel trop cher) ? Autopromotion, annonce de produit, offre d'emploi ou recherche d'un prestataire = non.
- **Sortie** : `oui` / `non`

### 2. QUALIFIER : qualification
- **Défaut** : `gemini:gemini-2.5-flash`, via le SDK `google-genai` (`genai.Client`) avec `system_instruction` et `response_schema` = modèle pydantic `Qualification`.
- **Validation stricte** pour tous les fournisseurs (aucune conversion de type : un score `"7"` en chaîne est refusé). Une réponse invalide a droit à **un seul nouvel essai**, puis on passe au fournisseur suivant de la liste.
- **Champs** : `is_opportunity` (bool), `score` (entier 1-10), `niche`, `monetization_type` (« Recommandation d'outil »), `estimated_value` (commission plausible), `summary` (français), `suggested_reply` (langue du post, recommande 1 à 3 outils, sans lien ni prestation), `dm_closing_script` (message privé optionnel, comparatif d'outils, sans vente de service ni demande de budget).

### 3. AUDITOR : second avis
- **Défaut** : `groq:qwen/qwen3.8-27b` (famille différente du QUALIFIER)
- **Déclenché** seulement si `score >= MIN_SCORE` (défaut 7)
- **Sortie** : un nombre de 1 à 10. Les blocs `<think>...</think>` des modèles à raisonnement sont retirés avant lecture.
- **Confiance** : `high` si l'écart avec le QUALIFIER est ≤ 1, sinon `low`.

---

## Configuration (`.env`)

```bash
# Vides ou absents = valeurs par défaut ci-dessus
FILTER_PROVIDERS=groq:openai/gpt-oss-20b
QUALIFIER_PROVIDERS=gemini:gemini-2.5-flash
AUDITOR_PROVIDERS=groq:qwen/qwen3.8-27b

GROQ_API_KEY=...
GEMINI_API_KEY=...
DEEPSEEK_API_KEY=...      # seulement si un rôle utilise deepseek:deepseek-chat

MAX_COST_PER_RUN=1.0
MIN_SCORE=7
```

Chaque rôle accepte une cascade `fournisseur:modèle,fournisseur:modèle` : si le premier échoue (erreur réseau/API, ou deux réponses invalides pour le QUALIFIER), le suivant est essayé. Fournisseurs reconnus : `groq`, `gemini`, `deepseek`.

---

## Comportement en cas d'échec (fail closed)

| Situation | Effet |
|---|---|
| FILTER en erreur sur tous les fournisseurs | Post rejeté pour ce passage, **non** marqué vu : requalifié au passage suivant |
| QUALIFIER en erreur ou hors schéma (après le nouvel essai) | Idem |
| AUDITOR en erreur | Pas bloquant : `audit_score` = score du QUALIFIER, `confidence = unknown` |
| Plafond `MAX_COST_PER_RUN` atteint | FILTER et QUALIFIER refusent (post retraité plus tard), AUDITOR renvoie le score d'origine |
| Gemini 402/429 | 429 : attente puis nouvel essai ; 402 (crédits épuisés) : échec immédiat |

Seules les décisions définitives (texte trop court, rejet FILTER, rejet QUALIFIER, retenu) sont enregistrées dans `seen_posts`.

### Limite connue du plafond de coût
`MAX_COST_PER_RUN` est bien lu, mais le coût de chaque appel est calculé avec `cost_per_1k_tokens`, qui vaut **0** pour Groq et pour Gemini dans `llm_client.py` (seul DeepSeek a un tarif). Tant que ces tarifs ne sont pas renseignés, le plafond ne se déclenche jamais avec la configuration par défaut.

---

## Règles NLPD

Envoyé aux fournisseurs : le texte du post, la plateforme (X) et la niche. **Jamais** le pseudo de l'auteur, l'identifiant du post ni les métadonnées de compte. `seen_posts` ne stocke que l'identifiant et le verdict, purgés après 90 jours comme les opportunités « Nouveau » et « Perdu ».

---

## Logs d'un passage

```
ℹ️ Apify: aucun token (APIFY_TOKEN / APIFY_API_TOKEN), sources Apify ignorées. X est collecté via DuckDuckGo.
  🔍 Requête: 'alternative to'
  ✅ X (DuckDuckGo): 15 résultats, 11 tweets retenus (4 sans /status/ ignorés), plus récent: il y a 2 h 10 min (...)
  🔍 Filter (groq/openai/gpt-oss-20b): ✅ Opportunité
  🤖 Qualifier (gemini/gemini-2.5-flash): Score 8/10
  👁️ Auditor (groq/qwen/qwen3.8-27b): 8/10 (confiance: high)
...
🦆 Résultats DuckDuckGo: 90 (sur 6 requête(s))
🕒 Tweet le plus récent: il y a 2 h 10 min (2026-11-23 06:02 UTC)
📢 Notifications envoyées: 2
🔁 Alertes renvoyées avec succès: 0
```

---

## Vérifier les rôles à la main

```bash
python llm_client.py      # FILTER, QUALIFIER puis AUDITOR sur un post d'exemple (appels réels)
python radar.py --dry-run # pipeline complet, aucun appel d'API
```
