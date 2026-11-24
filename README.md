# 🎯 Radar d'Opportunités

Repère sur **X (Twitter)**, **Reddit** et **Hacker News** deux types de demandes, les qualifie avec des LLM et prépare une réponse : **recommandation d'outil** (affiliation) ou **prestation**, seulement dans le profil défini par `USER_PROFILE` (Python, scraping, automatisations Zapier/Make/n8n, intégration Stripe, petits correctifs web). Une demande de monteur vidéo, de designer ou de rédacteur est routée en **recommandation d'outil** (Submagic, OpusClip, Descript, CapCut…), sans offre de service.

## ✨ Fonctionnalités

- 📡 **Collecte X via DuckDuckGo** (gratuit, sans Apify). TikTok et Instagram sont désactivés par config, le code est conservé (`ENABLED_PLATFORMS`).
- 👽 **Reddit via Apify** (SDK `apify-client`, Actor `APIFY_REDDIT_ACTOR_ID`, défaut `prodiger/reddit-scraper`). La recherche et les flux RSS anonymes de Reddit renvoient 404/429 (constaté le 2026-11-24) : l'Actor lit les listes `https://www.reddit.com/r/<sub>/new/` des subreddits de la niche, 20 posts par subreddit (`maxPostsPerSource`), sans commentaires (`includeComments: false`), avec **tous** les mots-clés de la niche, en minuscules, dans `filterKeywords` (posts écartés non facturés). **Un seul run par niche et par passage** (seulement si la rotation du passage contient une requête de la niche) : les listes `/new/` ne dépendent pas de la requête. Chaque post est revérifié localement : seul un post qui contient un mot-clé est envoyé au FILTER, avec ce mot-clé comme requête d'origine. Garde-fous : `max_total_charge_usd` (`APIFY_REDDIT_MAX_CHARGE_USD=0.25`), `timeout_secs` (`APIFY_REDDIT_TIMEOUT_SECS=180`), 140 éléments au plus (7 subreddits × 20). Coût constaté sur un run de test (1 subreddit, 3 posts) : 0,0465 $, surtout le démarrage de l'Actor. Sans `APIFY_API_TOKEN`, ou en cas d'erreur Apify (réseau, quota, run en échec), un avertissement est écrit et Reddit est ignoré : X et Hacker News continuent. Identifiant `reddit:<id>`, lien permalink, auteur jamais repris.
- 🟧 **Hacker News** (API publique Algolia, sans clé) : Ask HN et commentaires des 7 derniers jours (`search_by_date`, `tags=(ask_hn,comment)`), 30 résultats. Identifiant `hn:<objectID>`, lien `news.ycombinator.com/item?id=…`.
- Hacker News utilise les requêtes de la rotation de X. Texte : titre + corps, HTML retiré, 1500 caractères au maximum. Une erreur HTTP ou un délai dépassé est noté dans le log et la collecte continue.
- 🎯 **Deux niches** (`config.NICHES`), 33 mots-clés courts (1 à 2 mots, en anglais) en rotation pour X et Hacker News :
  - `automation_ai` « Automatisation IA & Scraping » : subreddits `n8n`, `Make`, `zapier`, `automation`, `webscraping`, `AI_Agents`, `nocode` ; mots-clés `automate`, `automation`, `workflow`, `scraper`, `scraping`, `api`, `webhook`, `ai agent`, `n8n`, `make`, `zapier`, `integration`, `hire`, `freelance`, `consultant`, `help with`, `looking for`.
  - `b2b_growth` « Acquisition B2B & Lead Gen » : subreddits `SaaS`, `Entrepreneur`, `smallbusiness`, `sales`, `leadgeneration`, `coldemail`, `agency` ; mots-clés `lead gen`, `leads`, `outreach`, `cold email`, `clients`, `crm`, `hubspot`, `apollo`, `clay`, `deliverability`, `agency`, `looking for`, `recommend`, `alternative`, `budget`, `pay for`.
  - Pré-filtre local (Reddit) : insensible à la casse, un seul mot-clé suffit, au début d'un mot (`api` trouve « APIs » mais pas « capital » ; `lead gen` trouve « lead generation »). Le FILTER puis le QUALIFIER jugent l'intention réelle : problème métier concret, budget ou recherche de prestataire ; les vendeurs et l'autopromotion sont rejetés.
- 🦆 **DuckDuckGo** : 30 résultats par requête, 7 derniers jours.
- 🤖 **Qualification en cascade** : FILTER `groq:openai/gpt-oss-20b` → QUALIFIER `groq:openai/gpt-oss-120b` → AUDITOR `groq:qwen/qwen3.8-27b` (voir `ARCHITECTURE_MULTI_FOURNISSEURS.md`).
- 💬 **Réponse générée** : réponse publique sans lien (1 ou 2 outils, ou offre d'aide pour une prestation du profil) + message privé, **tous deux dans la langue du post et en texte brut** (un brouillon contenant `**` ou ` ``` ` est refusé comme une réponse hors schéma). `monetization_type` vaut « Recommandation d'outil » ou « Prestation ».
- 🧾 **Brouillons honnêtes** : aucune expérience, équipe ou agence inventée. Un brouillon contenant « years of experience », « années d'expérience », « notre équipe », « our team » ou « agence », ou une recommandation d'outil qui offre un service (« I can help », « DM me »…), est refusé comme une réponse hors schéma (un nouvel essai, puis fournisseur suivant).
- 🗂️ **Posts déjà vus** : un post rejeté n'est pas requalifié au passage suivant (table `seen_posts`, avec une raison courte : 120 caractères, sans pseudo ni lien, affichée aussi dans le log).
- ⚖️ **Cohérence du QUALIFIER** : une non-opportunité doit être notée de 1 à 4. Une réponse incohérente est invalide (nouvel essai, puis fournisseur suivant). Si elle reste incohérente avec un score ≥ 6, le post est stocké « À vérifier » (raison visible dans le tableau de bord), jamais rejeté ; avec un score de 5, il n'est pas marqué vu et sera rejugé.
- ⭐ **Requêtes prioritaires** : l'état `priority_queries` (liste JSON de mots-clés) fait jouer ces requêtes en premier au passage suivant, une seule fois ; la rotation reprend ensuite là où elle était.
- 📢 **Alertes Telegram** : marquées envoyées seulement si Telegram répond OK ; une alerte en échec est renvoyée au plus 3 fois sur les passages suivants, puis abandonnée (logs).
- 📊 **CRM local** : tableau de bord Flask pour suivre les opportunités.

## 🚀 Démarrage

### 1. Installation

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configuration

```bash
cp .env.example .env
```

**Requis :**
- `GROQ_API_KEY` : https://console.groq.com (FILTER, QUALIFIER et AUDITOR)
- `GEMINI_API_KEY` : https://aistudio.google.com/apikey (seulement si un rôle utilise `gemini:…`)
- `TELEGRAM_BOT_TOKEN` : bot créé avec @BotFather
- `TELEGRAM_CHAT_ID` : votre ID (@userinfobot)

**Optionnel :**
- `FILTER_PROVIDERS`, `QUALIFIER_PROVIDERS`, `AUDITOR_PROVIDERS` : vides = modèles par défaut ci-dessus
- `DDG_BACKENDS` : moteurs interrogés par ddgs, **un par un et dans cet ordre**, résultats fusionnés (défaut : `yahoo,duckduckgo,brave,startpage,mojeek`, les seuls noms valides en ddgs 9.16 ; un nom inconnu est ignoré avec un log, jamais de repli sur « auto »/Wikipédia).
- `DDG_EMPTY_RETRIES=2`, `DDG_RETRY_PAUSE=5` : un passage à 0 résultat est rejoué jusqu'à 2 fois après 5 s. Yahoo, seul moteur qui renvoie des tweets, répond environ 1 fois sur 3 pour une même requête.
- `APIFY_API_TOKEN` (ou `APIFY_TOKEN`) : requis pour Reddit ; sans token, les sources Apify (Reddit, TikTok, Instagram) sont sautées et c'est écrit dans les logs
- `APIFY_REDDIT_ACTOR_ID=prodiger/reddit-scraper`, `APIFY_REDDIT_MAX_CHARGE_USD=0.25`, `APIFY_REDDIT_TIMEOUT_SECS=180` : Actor Reddit, plafond de facturation et durée d'un run
- `ENABLED_PLATFORMS=x,reddit,hn` : plateformes actives (`x`, `reddit`, `hn`, `tiktok`, `instagram`) ; vide = `x,reddit,hn`
- `MIN_SCORE=5` : score minimum pour une alerte Telegram (et pour l'AUDITOR)
- `MAX_QUERIES_PER_RUN=6` : requêtes par passage (rotation sur les 33)
- `MAX_COST_PER_RUN=1.0` : plafond de coût LLM par passage, calculé avec les tokens réels et les prix par modèle (`ARCHITECTURE_MULTI_FOURNISSEURS.md`). Un modèle sans prix connu est refusé au démarrage.
- `MAX_ALERT_RETRIES=3` : renvois maximum d'une alerte en échec
- `AUDIT_MIN_SCORE=5`, `AUDIT_MAX_GAP=4` : pas d'alerte Telegram si l'audit est < 5, si l'écart QUALIFIER/AUDITOR est de 4 points ou plus, ou si l'audit a échoué ; l'opportunité est stockée avec le statut **« À vérifier »** (filtre et compteur dans le tableau de bord)

### 3. Dry-run

```bash
python radar.py --dry-run
```

Données de démonstration, **aucun appel d'API** (ni DuckDuckGo, ni Apify, ni Hacker News, ni LLM, ni Telegram) et base SQLite temporaire : le vrai `leads.db` n'est ni lu ni modifié.

### 4. Vrai passage

```bash
python radar.py
```

1. Collecte X via DuckDuckGo (requêtes de la rotation)
2. FILTER → QUALIFIER → AUDITOR sur les posts jamais vus
3. Stockage dans `leads.db`
4. Alertes Telegram (et renvoi des alertes en échec des passages précédents)

Le rapport final indique le nombre de résultats DuckDuckGo et l'âge du tweet le plus récent.

### Diagnostic du FILTER (local uniquement)

```bash
python radar.py --explain
```

Vraie collecte (toutes les requêtes, sans rotation) et vrai FILTER, puis pour chaque post : âge, 200 premiers caractères et verdict avec une justification d'une ligne demandée au modèle. Rien n'est écrit (ni `leads.db`, ni `seen_posts`, ni rotation), rien n'est envoyé sur Telegram, ni pseudo ni lien n'est affiché. Refusé en CI / GitHub Actions.

### 5. Tableau de bord

```bash
python dashboard.py
```

👉 http://127.0.0.1:5000

## ☁️ GitHub Actions

Le workflow `.github/workflows/radar.yml` est en **déclenchement manuel uniquement** (`workflow_dispatch`) tant que ses défauts connus ne sont pas corrigés (voir le commentaire en tête du fichier).

Secrets : `GROQ_API_KEY`, `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DB_ENCRYPTION_KEY`, optionnellement `APIFY_TOKEN`. Variables : `FILTER_PROVIDERS`, `QUALIFIER_PROVIDERS`, `AUDITOR_PROVIDERS`, `MAX_COST_PER_RUN`.

## 🔧 Structure

```
radar-opportunites/
├── config.py              # Niche, requêtes, plateformes, paramètres
├── llm_client.py          # Client multi-fournisseurs (FILTER/QUALIFIER/AUDITOR)
├── ai_qualifier.py        # Cascade de qualification, posts déjà vus
├── scrapers.py            # Collecte X (DuckDuckGo, Apify), TikTok/Instagram conservés
├── database.py            # SQLite (WAL), opportunités, seen_posts, alertes
├── notifier.py            # Alertes Telegram
├── radar.py               # Orchestrateur
├── dashboard.py           # CRM Flask
├── tests/                 # Tests (base temporaire, réseau bloqué) + mutation_check.py
└── .github/workflows/radar.yml
```

## 🧪 Tests

```bash
python -m pytest -q tests          # tests (n'écrivent jamais dans leads.db)
python tests/mutation_check.py     # contrôle par mutation (copies temporaires, MUTATION_JOBS=3 en parallèle)
```

## 💡 Conseils

- ❌ Pas de lien dans la réponse publique ; un lien d'affiliation éventuel seulement en privé.
- ✅ Recommandez honnêtement l'outil qui répond au besoin exprimé.
- Ajustez `MIN_SCORE` selon votre sélectivité, les requêtes dans `config.py`.

## ❓ Dépannage

- **« Apify: aucun token »** : normal en mode X via DuckDuckGo.
- **« Gemini échec (402) »** : crédits prépayés Gemini épuisés, à recharger dans AI Studio. Les posts concernés ne sont pas marqués vus et seront requalifiés au passage suivant.
- **« Aucune opportunité »** : normal au début, le FILTER rejette la plupart des résultats.
- **Le tableau de bord est vide** : lancez d'abord un vrai passage (le dry-run n'écrit pas dans `leads.db`).

## 📄 Licence

Usage personnel/commercial. Respectez les conditions d'utilisation de X.
