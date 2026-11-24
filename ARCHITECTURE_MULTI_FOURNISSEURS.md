# Architecture Multi-Fournisseurs LLM

## Vue d'ensemble

Chaque post jamais vu (X, Reddit ou Hacker News) passe par une cascade à 3 rôles :

```
📥 POST X (ddgs) / Reddit (Actor Apify, /new/, mots-clés) / HN (Algolia)
     (jamais vu, texte ≥ 15 caractères, 1500 au maximum)
     ↓
🔍 FILTER     groq:openai/gpt-oss-20b     oui / non : demande d'outil ou de prestation ?
     ↓ oui
🤖 QUALIFIER  groq:openai/gpt-oss-120b    JSON validé strictement (schéma imposé)
     ↓ is_opportunity et score ≥ 5
👁️ AUDITOR    groq:qwen/qwen3.8-27b       second score, seulement si score ≥ MIN_SCORE
     ↓
✅ Opportunité stockée, alerte Telegram si score ≥ MIN_SCORE ET audit ≥ 5 ET écart < 4
   (sinon statut « À vérifier », sans alerte)
```

Modèles vérifiés auprès des API le 2026-11-23 (Groq liste `openai/gpt-oss-20b` et `qwen/qwen3.8-27b` ; `qwen/qwen3.6-27b` n'est plus listé ; Gemini liste `models/gemini-2.5-flash`).

---

## Les 3 rôles

### 1. FILTER : pré-filtrage
- **Défaut** : `groq:openai/gpt-oss-20b`
- **Question** : l'auteur demande-t-il une recommandation d'outil ou de logiciel, ou cherche-t-il un prestataire, un freelance, un dépannage urgent ou une création sur mesure (script Python, scraper, automatisation, Stripe, site web, montage vidéo, design, rédaction) ? Autopromotion, annonce de produit, offre d'emploi salarié classique ou blague = non. Réponse : « oui » ou « non », un tiret et une raison courte, gardée dans `seen_posts` en cas de rejet.
- **Réponse vide ou autre que oui/non** : erreur (fournisseur suivant, puis post non marqué vu et retraité au passage suivant), jamais un « non ».
- **Sortie** : `oui` / `non`

### 2. QUALIFIER : qualification
- **Défaut** : `groq:openai/gpt-oss-120b` (`response_format` = `json_object`), depuis que le compte Gemini est en 402. `gemini:gemini-2.5-flash` reste utilisable via `QUALIFIER_PROVIDERS`, par le SDK `google-genai` (`genai.Client`) avec `system_instruction` et `response_schema` = modèle pydantic `Qualification`.
- **Validation stricte** pour tous les fournisseurs (aucune conversion de type : un score `"7"` en chaîne est refusé). Une réponse invalide a droit à **un seul nouvel essai**, puis on passe au fournisseur suivant de la liste.
- **Champs** : `is_opportunity` (bool), `score` (entier 1-10), `niche` (`automation_ai` ou `b2b_growth`), `monetization_type` (exactement « Recommandation d'outil » ou « Prestation »), `estimated_value` (commission plausible, ou fourchette de prix pour une prestation), `summary` (français), `suggested_reply` (langue du post, sans lien : 1 ou 2 outils, ou offre d'aide sur une prestation du profil `USER_PROFILE` ; monteur vidéo, designer ou rédacteur → recommandation d'outil), `dm_closing_script` (message privé : comparatif d'outils, ou proposition d'en discuter avec délai et budget).

- **Contrôle d'honnêteté** (validateur de `Qualification`) : `suggested_reply` et `dm_closing_script` refusés s'ils contiennent « years of experience », « années d'expérience », « notre équipe », « our team » ou « agence », du Markdown (`**` ou ` ``` `), ou, pour une recommandation d'outil, une offre de service. Le refus compte comme une réponse hors schéma.
- **Langue et format** (prompt) : `suggested_reply` et `dm_closing_script` impérativement dans la langue du post, en texte brut (aucun Markdown).

- **Priorité** (prompt) : problème métier concret, budget ou recherche de prestataire ; vendeurs, agences et autopromotion rejetés. Demandes `b2b_growth` (leads, cold email, CRM) hors profil : recommandation d'outil (HubSpot, Apollo, Clay, Instantly, lemlist), sauf automatisation ou intégration technique (« Prestation »).

### 3. AUDITOR : second avis
- **Défaut** : `groq:qwen/qwen3.8-27b` (famille différente du QUALIFIER)
- **Déclenché** seulement si `score >= MIN_SCORE` (défaut 5)
- **Sortie** : un nombre de 1 à 10. Les blocs `<think>...</think>` des modèles à raisonnement sont retirés avant lecture.
- **Confiance** : `high` si l'écart avec le QUALIFIER est ≤ 1, sinon `low`.

---

## Pipeline e-commerce (`radar.py --ecommerce`)

Même client LLM et même rôle QUALIFIER (`groq:openai/gpt-oss-120b` par défaut), autre prompt et autre schéma (`product_system_prompt`, `ProductQualification`) : note de rentabilité de 1 à 10 (preuve d'achat, valeur perçue, risques e-commerce), champs `product_name`, `demand_proof`, `margin_potential`, `marketing_angle`, `search_keywords` (3), `video_hook`, `risks`. Validation stricte, Markdown refusé, un seul nouvel essai par fournisseur, plafond `MAX_COST_PER_RUN`. Le FILTER et l'AUDITOR ne sont pas utilisés : le pré-filtre Python (2 signaux d'achat au moins) les remplace. Fiche Telegram si score ≥ 8 (voir README).

---

## Configuration (`.env`)

```bash
# Vides ou absents = valeurs par défaut ci-dessus
FILTER_PROVIDERS=groq:openai/gpt-oss-20b
QUALIFIER_PROVIDERS=groq:openai/gpt-oss-120b
AUDITOR_PROVIDERS=groq:qwen/qwen3.8-27b

GROQ_API_KEY=...
GEMINI_API_KEY=...       # seulement si un rôle utilise gemini:...
DEEPSEEK_API_KEY=...      # seulement si un rôle utilise deepseek:deepseek-chat

MAX_COST_PER_RUN=1.0
MIN_SCORE=5
```

Chaque rôle accepte une cascade `fournisseur:modèle,fournisseur:modèle` : si le premier échoue (erreur réseau/API, ou deux réponses invalides pour le QUALIFIER), le suivant est essayé. Fournisseurs reconnus : `groq`, `gemini`, `deepseek`.

---

## Comportement en cas d'échec (fail closed)

| Situation | Effet |
|---|---|
| FILTER en erreur sur tous les fournisseurs | Post rejeté pour ce passage, **non** marqué vu : requalifié au passage suivant |
| QUALIFIER en erreur ou hors schéma (après le nouvel essai) | Idem |
| AUDITOR en erreur | `audit_score` = score du QUALIFIER, `confidence = unknown` : opportunité stockée « À vérifier », pas d'alerte |
| Plafond `MAX_COST_PER_RUN` atteint | FILTER et QUALIFIER refusent (post retraité plus tard), AUDITOR renvoie le score d'origine |
| Gemini 402/429 | 429 : attente puis nouvel essai ; 402 (crédits épuisés) : échec immédiat |

Seules les décisions définitives (texte trop court, rejet FILTER, rejet QUALIFIER, « À vérifier », retenu) sont enregistrées dans `seen_posts`, avec une raison courte. Le QUALIFIER doit noter une non-opportunité de 1 à 4 ; une réponse incohérente est invalide, et si elle le reste à chaque essai avec un score ≥ 6 le post est stocké « À vérifier » au lieu d'être rejeté.

### Plafond de coût
Chaque appel est compté avec les tokens réels renvoyés par l'API et les prix de `MODEL_PRICES_PER_M` (`llm_client.py`), en $ par million de tokens, relevés le 2026-11-23 :

| Modèle | Entrée | Sortie |
|---|---|---|
| `groq:openai/gpt-oss-20b` | 0,075 | 0,30 |
| `groq:openai/gpt-oss-120b` (QUALIFIER par défaut) | 0,15 | 0,60 |
| `groq:qwen/qwen3.8-27b` (preview chez Groq) | 0,80 | 4,00 |
| `gemini:gemini-2.5-flash` (compté même sur l'offre gratuite) | 0,30 | 2,50 |

- Gemini : `thoughts_token_count` (réflexion) est compté comme de la sortie.
- Groq : `completion_tokens` inclut déjà les tokens de raisonnement ; si `total_tokens` dépasse entrée + sortie, l'écart est compté en sortie.
- Sans `usage` dans la réponse : estimation prudente (1 token pour 3 caractères), jamais 0.
- Un modèle ou fournisseur absent de la table est **refusé au démarrage** (`UnpricedModelError`, code de sortie 1), y compris en dry-run. DeepSeek n'a pas de prix renseigné : il faut l'ajouter à la table avant de l'utiliser.
- Le plafond est vérifié avant chaque appel (y compris le nouvel essai du QUALIFIER).

---

## Règles NLPD

Envoyé aux fournisseurs : le texte du post, la plateforme (X) et la niche. **Jamais** le pseudo de l'auteur, l'identifiant du post ni les métadonnées de compte. `seen_posts` ne stocke que l'identifiant, le verdict et une raison courte (sans pseudo ni lien), purgés après 90 jours comme les opportunités « Nouveau », « À vérifier » et « Perdu ».

---

## Logs d'un passage

```
ℹ️ Apify: aucun token (APIFY_TOKEN / APIFY_API_TOKEN), sources Apify ignorées. X est collecté via DuckDuckGo.
  🔍 Requête: 'alternative to'
  ✅ X (DuckDuckGo): 15 résultats, 11 tweets retenus (4 sans /status/ ignorés), plus récent: il y a 2 h 10 min (...)
  🔍 Filter (groq/openai/gpt-oss-20b): ✅ Opportunité
  🤖 Qualifier (groq/openai/gpt-oss-120b): Score 8/10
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
