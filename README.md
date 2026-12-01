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

### Pipeline e-commerce : produits viraux TikTok

```bash
python radar.py --test-telegram        # fiche de démonstration sur Telegram (ni Apify, ni leads.db)
python radar.py --ecommerce --dry-run  # démo complète, aucun appel d'API, base temporaire
python radar.py --ecommerce            # vrai passage (Apify TikTok + Groq + Telegram)
```

Pipeline séparé du radar freelance (`ecommerce.py`, `ecommerce_telegram.py`, table `ecommerce_products`) :

1. **Collecte** : un seul run de l'Actor `APIFY_TIKTOK_ACTOR_ID` (défaut `clockworks/tiktok-scraper`) en **recherche de vidéos récentes** : `searchQueries` = `ECOMMERCE_SEARCH_QUERIES` (défaut `tiktok made me buy it`, `cool gadgets you need`, `didnt know i needed`, `problem solving products`, identique à la variable GitHub de production depuis le 2026-11-27 : 4 recherches sans compilation, pour rester sous le plafond de 0,50 $ ; `amazon finds` ou `genius gadgets` ramenaient surtout des compilations, notées 2/10 les 24 et 27.11.2026), `searchSection: "/video"`, `videoSearchDateFilter` = `ECOMMERCE_SEARCH_DATE_FILTER` (défaut `PAST_MONTH` depuis le 2026-12-01, avant `PAST_WEEK` ; valeurs du schéma : `ALL_TIME`, `PAST_24_HOURS`, `PAST_WEEK`, `PAST_MONTH`, `LAST_3_MONTHS`, `LAST_6_MONTHS`). Les hashtags ne sont plus utilisés : ils n'ont ni tri ni filtre de date et renvoyaient surtout des vidéos de 2022. `ECOMMERCE_RESULTS_PER_QUERY` vidéos par recherche (défaut 10) et `ECOMMERCE_MAX_COMMENTS` commentaires par vidéo (défaut 5, `commentsPerPost`), aucun téléchargement (vidéos, couvertures, sous-titres). Les commentaires sont lus dans le dataset `commentsDatasetUrl` (nom réel du champ ; le schéma écrit `commentsDatasetURL`, accepté aussi) et rattachés à leur vidéo par `videoWebUrl`.
   **Coût** : facturation par événement (relevée sur un vrai run le 2026-11-24) : 0,0037 $ par vidéo, 0,00125 $ par commentaire, 0,0013 $ par filtre de date, 0,001 $ par démarrage. Avec les valeurs par défaut, le coût maximal estimé est de **0,45 $** (affiché avant chaque run). Le plafond de facturation est de **0,50 $ par run** (`max_total_charge_usd`, variable `APIFY_ECOM_MAX_COST_USD`, défaut `0.50`, minimum imposé par l'API Apify pour cet Actor ; une valeur plus basse saute la collecte avec un avertissement). Apify arrête le run au plafond : si l'estimation le dépasse, un avertissement le signale (exemple : 30 vidéos × 4 recherches = 0,60 $ sans aucun commentaire). Sans `APIFY_API_TOKEN` ou en cas d'erreur Apify : avertissement, rien n'est analysé. Run arrêté au délai (`TIMED-OUT`, `ECOMMERCE_TIMEOUT_SECS`, défaut 300 s) : les vidéos et commentaires déjà récupérés (donc déjà facturés) sont lus et analysés, avec un avertissement ; statut `FAILED` ou `ABORTED` : rien n'est lu. Constaté le 2026-11-24 : TikTok peut bloquer certaines recherches de l'Actor (« Please login your account first ») jusqu'au délai, seules les autres recherches rendent alors des vidéos.
2. **Pré-filtre Python, avant tout appel IA** : vidéo déjà vue ou déjà stockée dans `leads.db` → ignorée ; vidéo de plus de **30 jours** (date `createTimeISO` ; 7 jours jusqu'au 2026-12-01) → ignorée, une vidéo **sans date** est gardée et comptée à part ; **compilation multi-produits** (légende avec un nombre ≥ 3 suivi d'au plus 3 mots puis `finds`, `must-haves`, `products`, `gadgets`, `items`, `things`, `essentials` ou `deals`, comme « 20 Amazon finds » ou « Top 5 kitchen gadgets », sauf épisode de série du type « Day 4 », « part 3 » ; ou légende contenant `storefront` ou `promo code(s)`) → ignorée ; **pub déguisée** (légende avec `#ad`, `#sponsored`, `paid partnership` ou `commission earned`, mots entiers : `#adhd` ou `#adorable` restent ; `ECOMMERCE_SPONSOR_MARKERS`), en plus des vidéos marquées `isAd` / `isSponsored` par l'Actor → ignorée ; moins de **`ECOMMERCE_MIN_BUY_SIGNALS` occurrence(s)** (défaut **1** : avec 5 commentaires par vidéo, en exiger 2 écartait 22 vidéos récentes sur 36 ; **en production, la variable GitHub vaut 0 depuis le 2026-11-27** : aucun signal n'est exigé ici, le pré-tri viral fait le tri juste après) de signaux d'achat **dans les commentaires seulement** (la légende est écrite par le créateur : « link in bio », « prices » n'y sont pas une preuve de demande ; les réponses du créateur dans ses propres commentaires sont aussi écartées, en comparant les pseudos en mémoire sans jamais les stocker) (`link`, `where to buy`, `buy`, `price`, `amazon`, `lien`, `acheter`, `prix`, `need this`, `want`, et les formulations d'acheteurs TikTok `how much`, `ordered`, `worth it`, `need`, `shop`, `store`, `drop the link`, `got mine` ; mots entiers, insensible à la casse, pluriels compris) → ignorée. Le filtre de date côté Actor (`oldestPostDateUnified`) est une option facturée documentée pour les profils : il n'est pas utilisé, les vidéos anciennes sont écartées en Python.
   **Score de vélocité** (gratuit, sur `diggCount` et `commentCount` de l'Actor) : une vidéo de **moins de 72 h**, à **plus de 1,5 %** de commentaires par like et entre **2 000 et 50 000 likes** est une tendance naissante (avant saturation) : elle passe en tête de l'analyse, puis les autres par taux de commentaires décroissant. Sans commentaire compté (`commentCount` 0 ou absent), le signal de repli est le ratio **partages / likes > 15 %** (`shareCount`), puis **vues / âge ≥ 1 000 vues par heure** si les partages manquent aussi. La vélocité trie, elle ne remplace pas le minimum de signaux d'achat.
   **Pré-tri viral** (`viral_object_detector.py`, gratuit, juste avant le QUALIFIER : une vidéo écartée ne coûte aucun token) : rejet si l'âge est connu et dépasse **720 h** (30 jours ; un âge absent, négatif ou invalide est gardé, sans signal de vitesse), si la légende parle d'actualité, de sport, de concert, de prank, de mème, de politique ou de guerre (`NOISE_PATTERNS`, mots entiers), ou si la vidéo a **≥ 50 000 vues sans aucun partage, enregistrement ni commentaire** (bots). Sinon, candidate si elle est **virale** (≥ 400 likes/h et propagation ≥ 12 %), **Early-Bird** (20 à 399 likes/h et propagation ≥ 15 %), si **au moins 1 commentaire pose une question d'acheteur ou dit en vouloir** (lien, prix, où acheter, « need it », « ordered », « got mine », « j'en veux »…) ou si elle a **au moins 5 % de partages par like**. Seuils assouplis le 2026-12-01 (avant : 120 h, Early-Bird 50 likes/h et 25 %, partages 8 %) : le run 46625316050 n'envoyait que 2 vidéos sur 24 au QUALIFIER. Propagation = (partages + enregistrements + commentaires) / likes. Confiance **Élevée** (vitesse + questions d'acheteurs) ou **Moyenne**, affichée sur la fiche (`🎯 Confiance`) ; score mathématique sur 10 (bonus si Temu, Amazon, AliExpress, Shein ou TikTok Shop est cité).
3. **Analyse de rentabilité et de risques** (QUALIFIER, défaut `groq:openai/gpt-oss-120b`) : note de 1 à 10 selon la preuve d'achat en commentaires, la valeur perçue (effet wahou, problème résolu) et l'absence de risque. Contrefaçons et marques protégées, produits médicaux et compléments, cosmétiques, gadgets électriques dangereux et objets très fragiles : note de 1 à 3. JSON strict, texte brut (un `**` ou ` ``` ` est refusé : un nouvel essai, puis fournisseur suivant) : `score`, `product_name`, `demand_proof`, `margin_potential` (« Faible », « Moyen » ou « Élevé » + fourchette prudente), `marketing_angle`, `search_keywords` (exactement 3, en anglais), `video_hook` (anglais), `risks`, `category` (facultative, sert aux liens d'affiliation), `opportunity_type` (`E-commerce Physique` ou `Affiliation Rapide`) et la **fiche de monétisation** décrite plus bas. Au moins `ECOMMERCE_LLM_MIN_INTERVAL_SECS` secondes (défaut 4) entre deux analyses, et sur une erreur 429 de Groq, attente du délai demandé par l'en-tête `Retry-After` (plafonné à 60 s ; sinon 2 s puis 4 s). **Apprentissage** : les 5 derniers produits marqués « ❌ Rejeter » sur Telegram sont ajoutés au prompt comme exemples négatifs (un produit très proche est noté 4 au maximum). Un échec n'est pas marqué vu : la vidéo est réessayée au passage suivant.
   **Garde-fou marge (CFO)** (`guardrails.check_margin`) : note plafonnée à **6/10** (donc pas de fiche) si le prix estimé de `unit_economics` est **inférieur à 10 $** (gadget dont la commission fait quelques centimes) ou si la disponibilité EU/CH n'est pas vérifiée (« Inconnu » ou vide ; « US uniquement » est déjà plafonné). La fiche affiche aussi le **modèle** : « 🏪 Potentiel Boutique » si la marge nette prudente (`net_margin_chf`) dépasse **12 CHF** et que le marché CH/FR est vierge (`ch_fr_market_untapped`), sinon « ⚡ Affiliation rapide ».
4. **Fiche Telegram** (`ecommerce_telegram.py`, API HTTP officielle via `urllib`, aucune dépendance) seulement si **score ≥ `ECOMMERCE_ALERT_SCORE`** (défaut **7**) et jamais notifiée (colonne `notified_at`, remplie seulement si Telegram répond OK). La fiche contient la vidéo source et des liens de recherche encodés vers AliExpress (`/wholesale?SearchText=…`) et Amazon (`/s?k=…`) pour chaque mot-clé. Token ou chat_id absent, erreur réseau ou refus : avertissement, sans plantage ; HTTP 403 = envoyez `/start` à votre bot. Espaces et guillemets autour des valeurs du `.env` sont tolérés ; le token n'apparaît jamais dans les logs.
5. **Lien affilié prêt à partager** (`affiliate_matcher.py`) : le nom, la catégorie et les mots-clés du produit sont comparés, en minuscules et mot entier (« car » trouve « cars », pas « card »), aux règles de `affiliates.json` ; la première règle qui correspond donne l'URL et le label, sinon `default_showcase`. Le bloc donne deux appels à l'action à copier : « Link in bio » pour TikTok / Reels, réponse utile puis lien vitrine pour Reddit / X, jamais de lien Amazon brut en DM ou en commentaire. Les liens de recherche AliExpress / Amazon restent dans la fiche. `affiliates.json` contient vos liens personnels : il est **ignoré par git**. Pour démarrer : `cp affiliates.example.json affiliates.json`, puis remplacez les URL. Sans `affiliates.json`, le modèle est utilisé et ses liens sont signalés « lien de démonstration » ; sans aucun des deux, pas de bloc affilié, sans plantage.
6. **Boutons « ✅ Pépite » / « ❌ Rejeter » / « 📤 Publié »** sous chaque fiche. « 📤 Publié » enregistre `published_at` (le premier clic fait foi, le verdict n'est pas touché) : `--weekly-report` affiche le ratio **fiches publiées / fiches envoyées** de la semaine. La vitrine Beacons de la fiche est donnée en **trois liens, « TikTok · YouTube · Instagram »** (`STOREFRONT_UTM_SOURCES` dans `config.py`), chacun avec ses paramètres UTM (`utm_source=tiktok`, `utm_source=youtube` ou `utm_source=instagram`, puis `utm_medium=video&utm_campaign=radar-<id>`) : Beacons distingue ainsi les clics venus de TikTok, de la chaîne YouTube et d'Instagram, et les relie à la fiche. Un lien affilié Amazon ou AliExpress reste un seul lien, tel quel. Sur YouTube, les liens de la description d'un Short ne sont pas cliquables : mettez le lien YouTube dans la section « Liens » de la chaîne ; sur Instagram, seul le lien de la bio est cliquable (pas celui de la légende d'un Reel) : mettez-y le lien Instagram. Le cta « lien dans ma bio » reste valable partout. Au début de chaque passage `--ecommerce`, **un seul appel `getUpdates`** (API Bot gratuite, long polling d'1 s) lit les clics depuis le passage précédent et enregistre `feedback = 'approved' | 'rejected'` dans `leads.db` (le dernier clic l'emporte ; seuls les clics venant de `TELEGRAM_CHAT_ID` comptent ; l'offset est gardé dans la table `state`). Aucun appel en `--dry-run`. Limites : Telegram ne garde les clics que **24 h** (lancez le pipeline au moins une fois par jour pour ne pas en perdre) ; le bouton tourne quelques secondes après le clic, puisque le clic n'est lu qu'au passage suivant ; `getUpdates` est impossible si un webhook est actif sur le bot (HTTP 409, expliqué dans le log).

NLPD : ni pseudo d'auteur ni pseudo de commentateur n'est envoyé au LLM ni stocké ; le texte des commentaires est envoyé au LLM mais jamais stocké ; le lien de la vidéo (qui contient le pseudo de l'auteur) est stocké et envoyé sur Telegram. Purge après 90 jours.

### Pipeline gratuit de tendances : Reddit, Hacker News, Product Hunt, Google News, Google Trends, indice CH/FR

```bash
python radar.py --trends            # vrai passage (Reddit OAuth, Hacker News, Product Hunt, Google News, Google Trends, Google Suggest, LLM, Telegram)
python radar.py --trends --dry-run  # démo complète, aucun appel, base temporaire
```

1. **Collecte gratuite, sans Apify** (`trends.py`) :
   - **Reddit, API officielle OAuth** : listes `hot` et `new` de `TRENDS_PRODUCT_SUBS` (produits physiques, défaut `BuyItForLife`, `ShutUpAndTakeMyMoney`, `GoodValue`, `amazonfinds`) et de `TRENDS_SAAS_SUBS` (frustrations et idées d'outils, défaut `SomebodyMakeThis`, `microsaas`, `SaaS`, `Entrepreneur`), 25 posts par liste, 1 s entre deux requêtes, User-Agent dédié. Il faut une appli Reddit de type **« script »** (reddit.com/prefs/apps) et ses identifiants dans `.env` : `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET` (jeton « application only », lecture seule). Le JSON public sans compte est refusé (HTTP 403, constaté le 2026-11-25). **Repli** : identifiants absents, jeton refusé (par ex. panne « max clients have been reached ») ou première erreur sur une liste → avertissement, Reddit ignoré pour ce passage, Hacker News et l'indice Google Suggest continuent. Le secret n'apparaît jamais dans le log. Les conditions de Reddit réservent l'accès gratuit à un usage non commercial : à vous d'en juger.
   - **Reddit, repli payant via Apify (désactivé par défaut)** : la création d'appli Reddit peut être refusée (« max clients have been reached », constaté le 2026-11-28). Avec la variable `TRENDS_REDDIT_VIA_APIFY=true` et **sans** identifiants OAuth, `--trends` lit les listes `/hot/` des mêmes subreddits en **un seul run** de l'Actor `APIFY_REDDIT_ACTOR_ID` : `TRENDS_APIFY_REDDIT_POSTS_PER_SUB` (défaut 15) posts par subreddit, sans commentaires ni filtre de mots-clés, plafond `TRENDS_APIFY_REDDIT_MAX_CHARGE_USD` (défaut 0,15 $) par run et coupe-circuit `WEEKLY_MAX_BUDGET_USD`. Posts épinglés, NSFW et commentaires écartés, auteur jamais repris ; mêmes seuils de pré-filtre que l'API officielle. Sans token Apify, budget dépassé ou erreur : avertissement, Reddit ignoré pour ce passage. Les identifiants OAuth, s'ils existent, restent prioritaires. **Coût réel constaté le 2026-11-28 : environ 0,009 $ par post** (17 posts pour 0,15 $, plafond atteint en 3 s, run arrêté par Apify), bien au-dessus du prix affiché par l'Actor : à 120 posts par jour, plus de 7 $ par semaine. Repli désactivé en production depuis (`TRENDS_REDDIT_VIA_APIFY=false`).
   - **X (Twitter) via Apify, payant (désactivé par défaut)** : avec `TRENDS_X_VIA_APIFY=true`, un run de l'Actor X (`APIFY_ACTORS["x_twitter"]`, payé au tweet, environ 0,14 $ / 1 000 tweets d'après sa page) par famille : produits viraux (`TRENDS_X_PRODUCT_QUERIES`, défaut « tiktok made me buy it », « best purchase this year », « where can I buy ») et idées d'outils (`TRENDS_X_SAAS_QUERIES`, défaut « someone should build », « is there an app that », « I would pay for a tool »). Recherche en phrase exacte, anglais, sans réponses ni retweets, au moins **20** likes pour les produits viraux (abaissé de 50 : aucun tweet le 2026-11-29) et **10** pour les idées d'outils (aucun tweet à 50 le 2026-11-28), moins de 72 h ; `TRENDS_X_ITEMS_PER_QUERY` (défaut et minimum de l'Actor : 20) tweets par requête ; plafond `TRENDS_X_MAX_CHARGE_USD` (défaut 0,06 $) par passage, partagé entre les deux runs, et coupe-circuit `WEEKLY_MAX_BUDGET_USD`. Pré-filtre X : **≥ 20 likes (10 pour les idées d'outils) ou ≥ 10 réponses**. Coût constaté le 2026-11-28 : 0,00 $ pour 19 tweets.
      - **Mention affiliée dans la voix off** : pour une « Affiliation Rapide », une voix off qui ne signale pas le lien affilié reçoit « Lien affilié dans ma bio. » à la fin (comme « (lien affilié) » pour le cta).
   - **Runs Apify de `--trends` arrêtés** (`ABORTED` par le plafond de facturation, ou `TIMED-OUT`) : les éléments déjà collectés, donc facturés, sont gardés au lieu d'être jetés. Auteur jamais repris.
   - **Hacker News, API officielle Firebase — en pause par défaut depuis le 2026-11-30** (`TRENDS_HACKER_NEWS=true`, variable GitHub, pour réactiver : aucune opportunité ≥ 7/10, chaque post retenu prenait un appel LLM et une place du plafond d'analyses) (`hacker-news.firebaseio.com/v0`) : `showstories` (nouveaux outils) et `askstories` (demandes), 30 premiers items de chaque liste.
   - **Product Hunt, flux Atom public — en pause par défaut depuis le 2026-11-30** (`TRENDS_PRODUCT_HUNT=true` pour réactiver, même raison) (`www.producthunt.com/feed`, sans clé) : nouveaux produits et outils lancés, environ 50 par flux. Famille « saas ». Nom du produit et accroche seulement, l'auteur n'est jamais lu.
   - **Google News US, flux RSS de recherche** (`news.google.com/rss/search`, `hl=en-US`, `gl=US`) : une recherche par entrée de `TRENDS_GNEWS_QUERIES` (défaut : une seule recherche, `"sold out" gadget OR "viral on TikTok" product OR "everyone is buying"`, ciblée sur les ruptures de stock et la viralité ; les virgules séparent plusieurs recherches), limitée aux 3 derniers jours (`when:3d`), 1 s entre deux recherches. Famille « produit ». Titre de l'article et nom du média seulement ; pas de recherche de prix (un titre d'article ne nomme pas un produit précis). Chaque article retenu passe ensuite par l'indice Google Suggest CH/FR. **Attention** : Google réserve ce flux à un usage personnel et non commercial dans un lecteur de flux ; à vous d'en juger.
   - **Sujets Google Trends sans produit écartés avant le LLM** (`trends.gtrends_noise`, depuis le 2026-11-30 ; gratuit) : météo, décès ou accident, politique ou justice, finance, sport, reconnus par mots entiers (FR, DE, EN, ES, IT) dans le titre, puis dans les titres d'actualité. Un signal commercial (deals, prix, soldes, Black Friday, review…) dans le titre ou l'actualité, ou une sortie produit dans le titre, garde toujours le sujet ; sans mot connu, le LLM tranche. Le log compte les sujets écartés par raison (« 🚫 Google Trends sans produit… »). Rien n'est stocké : un sujet écarté est rejugé gratuitement au passage suivant. Constaté le 2026-11-30 : 16 sujets écartés sur 20 (CH et US).
   - **Google Trends, flux RSS officiel des recherches en forte hausse** (`trends.google.com/trending/rss?geo=XX`, sans clé) : un flux par pays de `TRENDS_GTRENDS_GEOS` (défaut `CH,US`), environ 10 sujets chacun, avec un volume approximatif (« 2000+ ») et des titres d'actualité liés (3 au plus, avec le nom du média ; les images ne sont pas lues). Famille « evenement » : pour un événement culturel, un jeu vidéo, une sortie ou un événement commercial ou saisonnier (ex. sortie d'un jeu très attendu, Black Friday), le QUALIFIER cherche les **produits dérivés légaux, accessoires hardware compatibles ou logiciels** à promouvoir en affiliation immédiate. Contrefaçon, produit non officiel reprenant une marque, piratage, clé de jeu hors circuit officiel, triche ou streaming illégal : note 1 à 3. Personne, fait divers, politique, action boursière ou sport sans produit : note 1 à 3 (c'est la majorité des sujets). Le kit de lancement (3 scripts vidéo dans `launches/`) n'est écrit que si la note atteint `LAUNCH_MIN_SCORE`. Un sujet n'est analysé qu'une fois par pays, même s'il reste en tête plusieurs jours. Pas de recherche de prix.
   - **Repli des flux RSS** : une erreur HTTP, réseau ou un XML invalide donne un avertissement, le flux est ignoré pour ce passage et le reste continue. Pour Google News, la première erreur abandonne les recherches suivantes ; pour Google Trends, un pays en erreur est ignoré et les autres continuent. Un flux de plus de 2 Mo ou avec DTD est refusé.
2. **Pré-filtre Python, avant tout appel IA** : moins de **72 h**, jamais vu par `--trends` (clés `trends:` dans `seen_posts`, indépendantes du radar principal) ; Reddit : score **≥ 40** ou **≥ 12 commentaires** ; Hacker News : score **≥ 30**. Les plus engageants d'abord (points + 3 × commentaires), au plus `TRENDS_MAX_ANALYSES` (défaut 10) analyses par passage. Les flux RSS n'ont ni votes ni commentaires : ils échappent au seuil d'engagement, et les `TRENDS_RSS_MAX_PER_SOURCE` (défaut 5) articles les plus récents de chaque flux (pour Google Trends : les sujets les plus recherchés de chaque pays) sont analysés **en plus**, soit 30 analyses au plus par passage avec les réglages par défaut. Analyses espacées comme `--ecommerce` (`ECOMMERCE_LLM_MIN_INTERVAL_SECS`).
3. **Qualification courte** (`LLMClient.qualify_trend`, QUALIFIER) en JSON strict, texte brut : `score`, `opportunity_type` (`E-commerce Physique`, `Affiliation Rapide` ou `Micro-SaaS / Outil IA`), `name`, `keyword` (anglais), `keyword_fr` (français), `demand_signal`, `risks`. et la **fiche de monétisation** ci-dessous. Réponse invalide : un seul nouvel essai, puis fournisseur suivant ; échec : post non marqué vu.
4. **Indice d'arbitrage US vs CH/FR** : nombre de suggestions Google (endpoint public `suggestqueries`, **non documenté**, 10 au plus) du mot-clé anglais aux États-Unis (`gl=us`, `hl=en`) et du mot-clé **français** en Suisse (`gl=ch`) et en France (`gl=fr`). Un mot anglais donne les mêmes suggestions partout (vérifié le 2026-11-25), d'où le mot-clé français. Classement : aucune suggestion US → « Pas de demande US mesurable » ; aucune en CH/FR → « Vierge en CH/FR (indice) » ; moins de la moitié des US → « Émergent en CH/FR (indice) » ; sinon « Déjà recherché en CH/FR ». **Ce n'est pas un volume de recherche**, seulement un indice grossier ; au premier refus, « Indice indisponible » pour le reste du passage.
5. **Stockage** (table `trends`, sans pseudo, purge après 90 jours) puis **fiche Telegram** si score ≥ `TRENDS_ALERT_SCORE` (défaut 7), une seule fois. Le passage est enregistré dans `run_costs` (mode `trends`, coût LLM seulement) et ses tendances comptent dans `--weekly-report`.

### Fiabilité des fiches (--ecommerce et --trends)

Sans appel LLM supplémentaire :

- **Liens de vérification en 1 clic** sur chaque fiche notée ≥ `VERIFY_LINKS_MIN_SCORE` (défaut **7**), URL encodées : **Meta Ad Library** filtrée sur la Suisse et les pubs actives (la concurrence paie-t-elle déjà des pubs ?), **Google Trends** `geo=CH` (la demande suisse) et **AliExpress** (le prix fournisseur). Fiche tendance : mot-clé français pour la Suisse, anglais pour AliExpress. Fiche produit : premier mot-clé de recherche (anglais).
- **Prix réels constatés** (`price_probe.py`) : avant chaque analyse produit, une recherche DuckDuckGo gratuite (ddgs, moteurs de `DDG_BACKENDS`, premier qui répond) part de la légende TikTok (hashtags, mentions et liens retirés, 8 premiers mots + `price`) ou du titre de la tendance (familles « produit » seulement, jamais pour un outil logiciel). Les prix en CHF, EUR et USD visibles dans les titres et extraits des 10 premiers résultats (8 au plus, avec le site d'origine) sont ajoutés au texte envoyé au QUALIFIER, marqués **non vérifiés** (ils peuvent concerner une variante ou un autre produit), avec la consigne d'écrire « prix constaté » ou « estimation » dans `unit_economics`. Aucun résultat ou moteur en échec : l'analyse continue comme avant. Quelques secondes de plus par analyse ; `PRICE_LOOKUP=false` pour désactiver. Jamais en `--dry-run`.
- **Note publiée calculée en code** (`scoring.py`, depuis le 2026-11-30) pour les fiches produit (« Affiliation Rapide », « E-commerce Physique » ; les idées Micro-SaaS gardent la note IA) : la note IA n'entre plus que pour 30 % du critère demande. Six critères notés de 1 à 10 : **marge** nette par vente, borne basse de la fourchette de `unit_economics` (**30 %**), **demande** : volume de la source, intention d'achat, note IA (**25 %**), **concurrence** FR/CH/BE (**15 %**), **panier** : < 30 → 2, 30-60 → 5, 60-100 → 7, 100-150 → 9, > 150 → 7 (**10 %**), **facilité EU/CH** (**10 %**), **durée de vie** (**10 %**). Plafonds durs : marge < 4 CHF ou illisible → **5/10** max ; demande < 5 → **6/10** max. Disponibilité « US uniquement » ou non vérifiée : produit éliminé (**1/10**). Le LLM donne en option `competition_fr_ch_be` et `lifespan` ; sans réponse, des heuristiques prudentes prennent le relais (concurrence 4, durée 5, panier 2). Chaque calcul écrit une ligne `SCORE_JSON {...}` dans le log (six notes, marge, prix, note IA, plafond). Les garde-fous ci-dessous s'appliquent ensuite.
- **Garde-fous en code** (`guardrails.py`), appliqués après l'analyse IA et avant le stockage, donc avant le kit de lancement et l'envoi Telegram ; ils ne dépendent pas du LLM :
  - **Marque ou licence protégée** (`PROTECTED_BRANDS`, défaut : Disney, Marvel, Spider-Man, Nintendo, Pokémon, Apple, iPhone, Lego, Barbie, GTA, Nike, NBA, FIFA, et depuis le 2026-11-28 clubs et ligues de foot : UEFA, Bundesliga, FC Bayern, HSV, PSG, Real Madrid…) dans **n'importe quel texte de la fiche** (nom, mots-clés, disponibilité, texte écran, voix off, légende, script ; une marque citée seulement dans la voix off avait échappé au contrôle) : note plafonnée à **6/10** (jamais envoyée, pas de kit) et risque « revendeur officiel ou programme d'affiliation de la marque uniquement ». Sans casse ni accents, tirets et espaces ignorés (« Spider-Man », « spider man », « spiderman »), mot entier seulement. Une vraie affiliation officielle (ex. programme Amazon sur un produit sous licence) est donc écartée elle aussi : c'est voulu.
  - **Sujet Google Trends qui ressemble à un nom de personne** (2 à 4 mots faits de lettres seulement, sauf événements commerciaux comme Black Friday, Cyber Monday, Noël, soldes) **sans sortie produit explicite** (release, launch, pre-order, now available, collection, merch, edition, sortie, lancement, précommande, disponible, erscheint… dans le sujet ou les titres d'actualité liés) : note plafonnée à **6/10**. C'est une heuristique : un produit au nom de deux mots peut être pris pour une personne, ce qui ne coûte qu'un plafond.
  - **Prix estimé au-dessus de 150 $** (`IMPULSE_PRICE_MAX_USD`) en « Affiliation Rapide » : frein affiché dans la ligne Risques, les achats impulsifs TikTok se faisant surtout entre 15 et 80 $. Le prix estimé est le montant le plus élevé du texte `unit_economics` ; CHF, EUR et USD comparés tels quels (ordre de grandeur).
  - **Disponible aux États-Unis uniquement** (`availability_eu` = « US uniquement » : précommande, édition limitée ou vente réservée aux États-Unis, non affiliable depuis l'Europe) : note plafonnée à **6/10** (`GUARD_US_ONLY_MAX_SCORE`).
  - **Gain minime par vente** (fiches « Affiliation Rapide » et « E-commerce Physique », `--trends` et `--ecommerce`) : gain estimé par vente (borne haute des montants qui suivent le dernier « soit » ou « marge » de `unit_economics`, pourcentages ignorés) sous `GUARD_MIN_GAIN_PER_SALE` (défaut **2**, CHF, EUR et USD comparés tels quels) : note plafonnée à **6/10** et raison ajoutée aux risques. Gain non écrit ou « Inconnu » : rien n'est plafonné. Ajouté le 2026-11-28 après un CD noté 7/10 pour 0,6-1 CHF par vente.
  - **Une seule ligne Risques** sur la fiche : tous les freins séparés par « · » (risques du modèle, marque protégée, prix, disponibilité). « ✅ Risques : Aucun blocage » seulement si rien ne bloque **et** que le produit est déclaré « Achetable EU/CH » ; disponibilité inconnue = frein « disponibilité EU/CH non vérifiée ».

### Pack de publication et voix off MP3 (--ecommerce et --trends)

Fiche Telegram courte, lisible sur mobile : nom exact (marque d'origine si la source la montre, sinon nom générique), note, type, disponibilité EU/CH, gain estimé, ligne Risques, « Pourquoi maintenant », puis le **pack vidéo prêt à publier** (en `<code>`, copie d'un toucher) :

- `screen_text` : texte écran des 3 premières secondes (6 mots au plus, coupé en code) ;
- `voice_over` : voix off de 15 s (35 à 45 mots), à lire telle quelle ;
- `post_caption` : légende avec 3 à 5 hashtags, `#pub` ajouté en code s'il manque ;
- **vitrine** : le lien trouvé dans `affiliates.json`, sinon `DEFAULT_STOREFRONT_URL` (les liens de démonstration de `affiliates.example.json` ne sont jamais affichés).

Suivent la source, une ligne « Vérifier en 1 clic », une ligne « Publier » (CapCut, TikTok Studio, YouTube Studio, Instagram) et le kit éventuel. Les champs du pack sont facultatifs dans le schéma : une ancienne fiche (ou un oubli du modèle) se rabat sur le script (`script_hook`, `script_cta`). Aucune URL ni Markdown accepté dans le pack.

**Voix off MP3** : après chaque fiche notée ≥ `VOICE_OVER_MIN_SCORE` (7) et envoyée, la voix off est synthétisée gratuitement avec **edge-tts** (voix `TTS_VOICE`, défaut `fr-FR-HenriNeural`, sans clé ni compte ; seul le texte de la voix off part vers le service de lecture à voix haute de Microsoft Edge) et envoyée en pièce jointe audio (`sendAudio`), prête à importer dans CapCut. Bibliothèque absente, réseau coupé ou délai dépassé (`TTS_TIMEOUT_SECS`, 60 s) : la fiche part sans audio, une ligne dans le log. `VOICE_OVER_AUDIO=false` pour désactiver. `--test-telegram` envoie aussi la voix off de la fiche de démonstration.

### Fiche de monétisation (--ecommerce et --trends)

Chaque analyse du QUALIFIER, produit TikTok comme tendance, ajoute en JSON strict :

- `unit_economics` : prix de vente ou abonnement estimé (CHF ou USD), coût fournisseur ou d'infrastructure, **marge nette unitaire prudente** ; « Inconnu: … » si le modèle ne peut pas estimer ;
- `arbitrage_ch_fr` : potentiel en Suisse romande et en France, **hypothèse prudente sans chiffre inventé** (pour `--trends`, l'indice Google Suggest reste la seule mesure) ;
- `monetization_action_plan` : une action faisable **en 48 h avec 0 CHF**, sans promesse de gain ;
- `ready_to_post_script` : script TikTok / Reels de **15 s** en français, `{hook, demonstration, cta}`, stocké aplati (`script_hook`, `script_demo`, `script_cta`).

Garde-fous du schéma : texte brut (pas de `**` ni de ` ``` `), **aucune URL dans le script** (le lien vient de `affiliate_matcher`, jamais du LLM), et pour une `Affiliation Rapide` le `cta` doit **signaler le lien affilié** (« affilié », `#pub`, `#ad`, « publicité » ou « partenariat ») : la publicité doit être identifiable. Une réponse qui ne respecte pas ces règles est refusée (un nouvel essai, puis fournisseur suivant).

La fiche Telegram affiche le type et le gain estimé (`unit_economics`) ; le script sert de repli au pack vidéo (voir plus haut) et reste complet dans le kit de lancement. Le lien vitrine vient de `affiliate_matcher` (nom, type et mots-clés ; sinon `default_showcase`, sinon `DEFAULT_STOREFRONT_URL`). Les lignes analysées avant ce lot ont ces colonnes vides : la fiche les omet.

### Usine de lancement : kits prêts à déployer dans launches/

Pour chaque opportunité nouvellement stockée et notée ≥ `LAUNCH_MIN_SCORE` (défaut **7**), en `--ecommerce` comme en `--trends`, `launchpad.py` demande au QUALIFIER les **textes** d'un kit (un appel de plus, espacé de `ECOMMERCE_LLM_MIN_INTERVAL_SECS`, compté dans le coût LLM et le plafond `MAX_COST_PER_RUN`), puis écrit les fichiers dans `launches/` (`LAUNCHES_DIR`, **ignoré par git**) :

| `opportunity_type` | Fichiers |
|---|---|
| `Affiliation Rapide` | `<date>_<slug>_affiliation.md` : 3 scripts TikTok / Reels de 15 s, 1 post X / Threads, description, hashtags FR et EN, votre lien affilié (`affiliate_matcher`) et un lien de recherche Amazon à ajouter à votre vitrine Beacons |
| `E-commerce Physique` | `<date>_<slug>_shop.html` : page de vente mono-produit responsive (promesse, problème, bénéfices, démonstration, FAQ, bouton d'achat) ; `<date>_<slug>_ads.md` : 3 publicités Meta / TikTok Ads (angles Douleur, Statut, Urgence) |
| `Micro-SaaS / Outil IA` | `<date>_<slug>_mvp_prompt.md` : cahier des charges à coller dans Claude Code (`claude "$(cat launches/…_mvp_prompt.md)"`) ; `<date>_<slug>_waitlist.html` : page de liste d'attente |

- **Le LLM n'écrit que du texte**, validé strictement ; les pages HTML et les fichiers Markdown sont construits par Python à partir de modèles fixes, **tout le texte échappé**. Les liens viennent de `affiliate_matcher`, jamais du LLM : une URL dans un texte fait refuser le kit.
- **Pas de preuve sociale inventée ni de fausse urgence** (publicité trompeuse, LCD) : avis, témoignages, étoiles, « clients satisfaits », « best-seller », « stock limité », « dernières pièces », compte à rebours… font refuser le kit (liste `FORBIDDEN_CLAIMS`, heuristique). La page de vente garde un encadré « Avis clients » **vide**, à remplir uniquement avec de vrais avis. L'angle « Urgence » parle du problème quotidien, jamais d'un stock.
- **Affiliation** : chaque appel à l'action et le post X doivent signaler le lien affilié (`#pub`, « lien affilié »…). Le bouton d'achat pointe vers votre lien affilié (`rel="sponsored"`) avec une mention de commission ; sans lien sûr (`http(s)`), un `#` et une consigne pour le remplacer.
- **Liste d'attente** : le formulaire a `action="#"` et **n'envoie rien** tant que vous n'y mettez pas l'adresse de votre service de formulaire (Tally, Formspree…). Une mention de confidentialité (nLPD) est incluse, avec le responsable du traitement **à compléter**.
- Un fichier existant n'est **jamais écrasé** (`-2`, `-3`… ajoutés au nom). Échec de génération ou d'écriture : avertissement, pas de kit, la fiche Telegram part quand même.
- La fiche Telegram liste les fichiers générés (colonne `launch_kit`) avec la commande pour démarrer. En `--dry-run`, des kits de démonstration sont écrits dans un dossier temporaire supprimé à la fin.

### Budget hebdomadaire et bilan du dimanche

```bash
python radar.py --weekly-report            # bilan des 7 derniers jours envoyé sur Telegram
python radar.py --weekly-report --dry-run  # bilan affiché, rien envoyé, leads.db ouvert en lecture seule
```

- **Comptabilité** (`budget.py`, table `run_costs` de `leads.db`) : chaque passage réel du radar et de `--ecommerce` enregistre une ligne : date (UTC), mode, coût Apify, coût LLM, éléments analysés, alertes envoyées. Ni pseudo, ni texte de post. Le coût Apify est le champ `usageTotalUsd` renvoyé par l'API Apify pour chaque run ; s'il manque, le **plafond du run** est compté (on surestime plutôt que de sous-estimer). Un run lancé est compté quel que soit son statut (`TIMED-OUT`, `FAILED`), et le passage est enregistré même s'il plante ensuite. Les `--dry-run` n'enregistrent rien.
- **Coupe-circuit** : `WEEKLY_MAX_BUDGET_USD` (défaut **2.0** $) sur 7 jours glissants, **tous modes confondus**. Avant chaque run Apify payant (TikTok de `--ecommerce`, Reddit et X du radar), si la dépense des 7 jours (passages enregistrés + runs déjà lancés pendant ce passage) **atteint** le budget, ou le **dépasserait avec le plafond du run à venir** (0,50 $ pour TikTok, 0,25 $ par niche pour Reddit), le run est sauté avec un message `🛑`. Hacker News, DuckDuckGo et l'analyse LLM continuent. Les anciens collecteurs sans plafond (X, TikTok et Instagram via Apify dans le radar principal) ne sont sautés qu'une fois le budget atteint. Le budget est partagé : un radar principal qui lance Reddit via Apify sur plusieurs niches peut bloquer le run TikTok de `--ecommerce`.
- **Coût par source** (table `source_costs`) : chaque passage `--trends` et `--ecommerce` enregistre aussi sa part par source. Apify : le run Reddit et les runs X de `--trends` ; tout `--ecommerce` va à **TikTok**. LLM de `--trends` : le coût de chaque post (analyse et kit de lancement) va à sa source (Reddit, X, Hacker News, Product Hunt, Google News, Google Trends). Le reste éventuel est noté « non attribué ».
- **Bilan** (`weekly_report.py`) : dépenses de la semaine (total, Apify, LLM, détail par mode), budget consommé, **décompte par source** (`--trends` et `--ecommerce` : éléments stockés, notés ≥ `WEEKLY_REPORT_MIN_SCORE`, fiches envoyées, coût et coût par élément noté ≥ seuil, les sources les plus chères d'abord), **coût par opportunité** notée ≥ `WEEKLY_REPORT_MIN_SCORE` (défaut **7**, radar, e-commerce et `--trends` confondus) et **Top 3** (meilleur score d'abord ; à score égal, la plus récente), avec un lien vers chaque source. Message HTML échappé ; seuls les liens `http(s)` sont gardés.

### 5. Tableau de bord

```bash
python dashboard.py
```

👉 http://127.0.0.1:5000

## ☁️ GitHub Actions

Le workflow `.github/workflows/radar.yml` tourne seul, à l'heure de Lausanne (Europe/Zurich) :

| Mode | Quand |
|---|---|
| `--trends` (gratuit) | tous les jours à 07:07 |
| `--ecommerce` (Apify, plafonné) | mardi et vendredi à 08:13 |
| `--weekly-report` | dimanche à 19:07 |

On peut aussi le lancer à la main (onglet Actions, « Run workflow ») en choisissant le mode : `trends`, `ecommerce`, `weekly-report` ou `radar` (le radar historique, qui n'est plus planifié).

GitHub n'accepte les horaires qu'en UTC. Chaque créneau est donc déclaré deux fois, une fois pour l'heure d'hiver et une fois pour l'heure d'été. `schedule_gate.py` garde celui qui correspond au jour et ignore l'autre, même si GitHub lance le cron en retard (ce qui arrive souvent, parfois de 30 minutes ou plus). Les minutes sont volontairement décalées de l'heure pile : GitHub saute ou retarde beaucoup plus souvent les cron à :00 (le 27.11.2026, aucun passage du matin n'a été lancé, et ceux du 26.11 sont partis avec 8 à 9 h de retard). La liste des cron du workflow doit rester identique à `schedule_gate.SCHEDULES` : un test le vérifie.

**Déclenchement à l'heure (depuis le 2026-11-28)** : même décalés, les cron partent avec 8 à 10 h de retard (14:40 et 15:59 UTC les 26 et 27.11.2026, rien le 28 au matin). Trois tâches planifiées Windows sur le PC (`Radar trends` 07:07 tous les jours, `Radar ecommerce` 08:13 mardi et vendredi, `Radar weekly-report` 19:07 dimanche, avec réveil du PC et rattrapage au démarrage) lancent `trigger_radar.sh <mode>` dans WSL, qui fait `gh workflow run radar.yml -f mode=<mode>` avec la connexion `gh` locale (15 essais espacés d'une minute, car le réseau met parfois plus de 3 minutes à revenir au réveil du PC ; journal `~/.local/state/radar-trigger.log`). Les cron GitHub restent en relais : un lancement manuel s'appelle `manuel <mode>` (`run-name`), et `schedule_gate.py` ignore un cron si le même mode a réussi ou tourne encore en manuel depuis minuit à Zurich (droit `actions: read`). Si l'API GitHub ne répond pas, le cron tourne quand même. Conséquence : un lancement manuel fait à la main pour tester remplace aussi le cron du jour pour ce mode.

**Base de données** : `leads.db` n'est jamais commitée sur `main` ni publiée en artefact. Elle est chiffrée (Fernet, clé `DB_ENCRYPTION_KEY`) et conservée sur une branche dédiée `data`, créée au premier passage. Chaque passage la restaure, puis la sauvegarde avec un push normal, jamais forcé. Elle est sauvegardée même si le passage échoue, pour que les dépenses Apify déjà engagées restent comptées par le coupe-circuit hebdomadaire. Sans `DB_ENCRYPTION_KEY`, le passage est refusé : sans base persistante, ni le coupe-circuit ni le suivi des posts déjà vus ne fonctionneraient.

**Kits de lancement** : le dossier `launches/` des passages `--trends` et `--ecommerce` est publié en artefact `launches-<numéro>`, gardé 14 jours.

Les actions GitHub sont épinglées sur un commit précis, pas sur une étiquette qu'on peut déplacer.

Secrets : `GROQ_API_KEY`, `GEMINI_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DB_ENCRYPTION_KEY` (obligatoire), `APIFY_TOKEN` (pour `--ecommerce`), `REDDIT_CLIENT_ID` et `REDDIT_CLIENT_SECRET` (facultatifs : sans eux, `--trends` se contente de Hacker News et Google Suggest), optionnellement `DEEPSEEK_API_KEY`, `USE_APIFY_X`, `MIN_SCORE`. Variables : `FILTER_PROVIDERS`, `QUALIFIER_PROVIDERS`, `AUDITOR_PROVIDERS`, `MAX_COST_PER_RUN`, `WEEKLY_MAX_BUDGET_USD`, `APIFY_ECOM_MAX_COST_USD`, `ECOMMERCE_RESULTS_PER_QUERY` (vidéos par recherche TikTok, défaut 10 ; 6 en production depuis le 2026-11-28 pour ménager le crédit Apify), `ECOMMERCE_SEARCH_QUERIES`, `ECOMMERCE_MIN_BUY_SIGNALS`, `LAUNCH_MIN_SCORE`, `TRENDS_REDDIT_VIA_APIFY`, `TRENDS_X_VIA_APIFY` (vides = valeurs par défaut de `config.py`).

Pour créer la clé : `python encrypt_db.py generate`, puis la coller dans le secret `DB_ENCRYPTION_KEY`. Pour récupérer la base en local : `git fetch origin data && git show origin/data:leads.db.encrypted > leads.db.encrypted && DB_ENCRYPTION_KEY=... python encrypt_db.py decrypt` (attention, cela remplace le `leads.db` local).

GitHub suspend les workflows planifiés d'un dépôt sans activité depuis 60 jours : il faut alors les réactiver dans l'onglet Actions.

## 🔧 Structure

```
radar-opportunites/
├── config.py              # Niche, requêtes, plateformes, paramètres
├── llm_client.py          # Client multi-fournisseurs (FILTER/QUALIFIER/AUDITOR)
├── ai_qualifier.py        # Cascade de qualification, posts déjà vus
├── scrapers.py            # Collecte X (DuckDuckGo, Apify), TikTok/Instagram conservés
├── database.py            # SQLite (WAL), opportunités, seen_posts, alertes
├── notifier.py            # Alertes Telegram
├── ecommerce.py           # Pipeline produits viraux TikTok (--ecommerce)
├── ecommerce_telegram.py  # Fiches produit Telegram (--test-telegram), feedback getUpdates
├── affiliate_matcher.py   # Liens d'affiliation (affiliates.json, ignoré par git)
├── budget.py              # Coût des passages (run_costs) et coupe-circuit hebdomadaire Apify
├── weekly_report.py       # Bilan hebdomadaire Telegram (--weekly-report)
├── trends.py              # Tendances gratuites (--trends): Reddit OAuth, Hacker News, Product Hunt, Google News, Google Trends, Google Suggest
├── launchpad.py           # Kits de lancement (launches/, ignoré par git)
├── price_probe.py         # Prix réels constatés (DuckDuckGo) pour unit_economics
├── scoring.py             # Note publiée calculée en code: six critères pondérés, plafonds marge et demande
├── guardrails.py          # Garde-fous en code: marques protégées, noms de personnes, prix > 150 $, US uniquement
├── voice_audio.py         # Voix off MP3 gratuite (edge-tts) jointe aux fiches >= 7/10
├── schedule_gate.py       # Aiguillage du workflow GitHub Actions (heure de Zurich)
├── trigger_radar.sh       # Déclenchement à l'heure depuis les tâches planifiées Windows
├── encrypt_db.py          # Chiffrement de leads.db pour la branche data
├── affiliates.example.json # Modèle de règles d'affiliation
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
