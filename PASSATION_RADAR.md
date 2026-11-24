# Dossier de passation technique — « Radar d'opportunités »

- Rédigé le 2026-11-24 par Claude Code (modèle Opus 5.5), à partir du dépôt, de l'historique git, des journaux de run et de la mémoire de session (plugin claude-mem) du projet.
- État de référence : commit `f62a935` sur `main` (poussé sur `origin`), plus ce fichier, non commité.
- Légende : **[FAIT]** constaté dans le code, les logs, la base ou une sortie de commande. **[PRÉVU]** demandé ou annoncé, pas réalisé. **[INCONNU]** non vérifiable avec les éléments disponibles. **[DÉCISION À TRANCHER]** choix ouvert. « NON RENSEIGNÉ » : information absente de nos échanges.
- Note : la consigne de rédaction reçue était tronquée à la section 13 (« ce qui a été validé ou »). J'ai interprété la fin comme « … ou non ».
- Toutes les heures sont en UTC, sauf mention contraire. Le poste de l'utilisateur est en UTC+1 : le log local « 15:26 » correspond à 14:26 UTC.

---

## 1. Objectif du projet

**Problème visé** [FAIT, d'après le prompt du QUALIFIER (`llm_client.py`, `qualifier_system_prompt`) et les messages de l'utilisateur] : repérer sur X (Twitter) des posts publics où quelqu'un :
- (a) demande une recommandation d'outil ou de logiciel, à monétiser par affiliation ;
- (b) cherche un prestataire pour un travail dans le profil de l'utilisateur, à monétiser par une prestation facturée.

Pour chaque post, le radar qualifie la demande par LLM, prépare un brouillon de réponse publique et un message privé, alerte sur Telegram et suit le lead dans un petit CRM local.

**Utilisateur cible** [FAIT] : une seule personne, propriétaire du dépôt. C'est un freelance qui « travaille SEUL et cherche son premier client » (texte du prompt). Profil déclaré (`config.USER_PROFILE`) : « Python, scraping, automatisations (Zapier, Make, n8n), intégration Stripe, petits correctifs web ». Shopify est explicitement hors profil (décision de l'utilisateur du 2026-11-24). Les montants sont en CHF et la loi visée est la NLPD : l'utilisateur est très probablement en Suisse [INCONNU, déduit, non déclaré].

**Résultat attendu** [FAIT] : des alertes Telegram sur de vraies demandes, avec des brouillons honnêtes (aucune expérience inventée), que l'utilisateur envoie lui-même à la main. Aucun envoi automatique sur X n'existe ni n'est prévu dans le code.

**Critère de succès mesurable** : **NON RENSEIGNÉ.** Il n'existe aucun chiffre cible (leads par semaine, taux de conversion, revenu). Les seuls repères énoncés :
- l'objectif « premier dollar », dans le prompt du QUALIFIER ;
- la phrase du conseiller : « On en reparlera [de l'API X payante] quand le radar aura rapporté ses premiers francs ».

Le tableau de bord mesure déjà `revenue` et le « taux de conversion » ; au 2026-11-24, revenu total 0,0 CHF et conversion 0 %. **[DÉCISION À TRANCHER]** : fixer un critère chiffré.

**Organisation du travail** [FAIT] : les messages de l'utilisateur contiennent souvent des blocs rédigés par un conseiller externe (« Colle ce message dans Claude Code », « Colle ce bloc à Claude Code »). L'identité de ce conseiller est NON RENSEIGNÉE ; c'est probablement un autre assistant conversationnel [INCONNU]. Le circuit est le suivant :
1. le conseiller propose un lot ;
2. l'utilisateur le colle dans Claude Code ;
3. Claude Code exécute, teste, pousse et rend un rapport chiffré ;
4. l'utilisateur rapporte ce rapport au conseiller.

---

## 2. Périmètre

### DANS le projet [FAIT]
- La collecte X via la recherche web `ddgs` (DuckDuckGo et autres moteurs), requête `site:x.com <mot-clé>`, sur les 7 derniers jours, 30 résultats au maximum par requête.
- Deux niches et 24 requêtes FR/EN en rotation, 6 par passage, avec un mécanisme de requêtes prioritaires jouées une seule fois.
- Une cascade LLM FILTER → QUALIFIER → AUDITOR, avec un plafond de coût par passage.
- Le stockage SQLite (`leads.db`) : opportunités, posts déjà vus (avec la raison du verdict), état de la rotation.
- Les alertes Telegram, avec un garde-fou d'audit et un renvoi limité des alertes en échec.
- Le CRM Flask local (`dashboard.py`, adresse 127.0.0.1:5000).
- Le mode `--dry-run` (aucune API, base temporaire) et le mode `--explain` (diagnostic du FILTER, rien n'est écrit).
- Les tests pytest, réseau bloqué et base temporaire, plus un contrôle par mutation (`tests/mutation_check.py`).
- Un workflow GitHub Actions, en déclenchement manuel uniquement.

### Explicitement DEHORS
- [FAIT] **TikTok et Instagram** sont désactivés par config (`ENABLED_PLATFORMS=x`). Leur code via Apify est conservé, sans être supprimé.
- [FAIT] **Apify** n'est pas utilisé : pas de token. Le code saute ces sources et l'écrit dans les logs.
- [FAIT] **Shopify** est retiré de la rotation et du hashtag Instagram (« hors profil »).
- [FAIT] **Services de montage vidéo, design et rédaction** : jamais proposés. Ces demandes sont routées vers une « Recommandation d'outil » (Submagic, OpusClip, Descript, CapCut, Canva…).
- [FAIT] **Le cron automatique** du workflow est retiré (`ba12bec`) tant que les défauts du workflow ne sont pas corrigés (voir §11).
- [FAIT] **L'envoi automatique de réponses sur X** n'existe pas dans le code.
- [PRÉVU, sans date] D'après le conseiller, le 2026-11-23 : « On fera le multi-sources, la découverte de niches et l'agent d'exécution ensuite, un par un. » Ces trois chantiers sont hors du code actuel. Leur contenu est NON RENSEIGNÉ.
- [PRÉVU, conditionnel] **L'API officielle de X** (payante à l'usage) : à envisager « quand le radar aura rapporté ses premiers francs ».

---

## 3. État réel

### 3.1 Ce qui fonctionne aujourd'hui [FAIT]

Dernière vérification : 2026-11-24, environ 05:55 UTC, avec `.venv/bin/python` (Python 3.10.12).
- `python -m pytest -q` : **169 passed, 1 warning**. Le warning est une DeprecationWarning du paquet `apify_shared`, importé par `apify_client`.
- `python tests/mutation_check.py` : **115/115 mutations détectées**, et la copie non mutée passe.

Vrai run du 2026-11-24, vers 06:00 UTC (log : `radar_run-20261124.log`, non suivi par git, `*.log` étant ignoré) :
- 107 s (106,8 s), 6 requêtes (les 6 prioritaires du profil) ;
- 47 résultats DDG, 40 posts collectés ;
- 31 appels FILTER, 3 appels QUALIFIER, 1 appel AUDITOR ;
- **1 opportunité « À vérifier »** (#10, QUALIFIER 8/10, audit 3/10), **0 alerte**, coût LLM total 0,005198 $.

| Requête | Résultats DDG | Tweets retenus | Passés au FILTER | Qualifiés | À vérifier | Alertes | Coût $ |
|---|---|---|---|---|---|---|---|
| need help with python script | 8 | 6 | 4 | 0 | 0 | 0 | 0.001374 |
| need a zapier automation | 7 | 7 | 7 | 1 | 1 | 0 | 0.001509 |
| need a scraper | 7 | 6 | 4 | 0 | 0 | 0 | 0.000935 |
| stripe integration help | 8 | 7 | 4 | 0 | 0 | 0 | 0.000345 |
| cherche un développeur python | 10 | 7 | 7 | 0 | 0 | 0 | 0.000552 |
| besoin d'une automatisation | 7 | 7 | 5 | 0 | 0 | 0 | 0.000483 |

Ce qui est vérifié de bout en bout sur ce run :
- collecte, retries DDG sur passage vide, FILTER avec raison, QUALIFIER avec raison ;
- garde-fou d'audit (« À vérifier » sans alerte), rapport par requête, consommation des requêtes prioritaires (l'état `priority_queries` est revenu à `[]`) ;
- rotation inchangée à l'index 18 : les slots prioritaires ne la font pas avancer.

**Contenu de `leads.db` au 2026-11-24** [FAIT, lecture seule] :
- `opportunities` : 10 lignes.
  - ids 1 à 3 : lignes de démonstration du 2026-11-21, antérieures à cette série de sessions (plateformes TikTok/Instagram/X, ancienne niche « Montage Vidéo / UGC », type « Prestation / Drop-servicing »).
  - ids 4 à 9 : run du 2026-11-23 à 10:18 UTC, tous « Nouveau », tous alertés (notified=1).
  - id 10 : « À vérifier », audit 3/10.
  - Le rapport du radar affiche « À contacter : 9 » : il compte les statuts « Nouveau ».
  - Aucun lead n'a changé de statut (Contacté, Gagné…) et le revenu vaut 0.
- `seen_posts` : 7 `qualified`, 64 `rejected_filter`, 3 `rejected_qualifier`.
- `state` : `rotation_index` = 18, `priority_queries` = `[]`.

Sauvegardes présentes [FAIT] :
- `leads.db.bak-20261123`, faite avant le retrait de 7 rejets FILTER ;
- `leads.db.bak-20261124`, faite avant le retrait de 5 rejets QUALIFIER notés 8/10 ; elle contient 50 lignes `seen_posts`.

### 3.2 Codé mais cassé, ou défectueux [FAIT sauf mention]

1. **Source X fragile.** Seul le moteur `yahoo` de `ddgs` renvoie des tweets, et environ une fois sur trois pour une même requête (diagnostic du 2026-11-23). Les autres moteurs valides (`duckduckgo`, `brave`, `startpage`, `mojeek`) restent vides sur `site:x.com`. Sur le run du 2026-11-24, 3 requêtes sur 6 n'ont répondu qu'au 2e ou au 3e essai. Lors du run du 2026-11-23 à 14:26, la requête « urgent help with my website » est restée à 0 résultat.
2. **Le texte analysé est l'extrait du moteur de recherche** (champ `body` renvoyé par `ddgs`), pas le tweet complet (`scrapers.py`, `scrape_x_duckduckgo`). Cet extrait peut être tronqué ou différer du tweet. Son impact sur la qualité de la qualification n'a pas été mesuré [INCONNU].
3. **Limite de débit Groq.** Sur le run du 2026-11-24, 2 posts n'ont pas eu de réponse oui/non exploitable au FILTER. Ils ne sont pas marqués vus et seront retraités : c'est le comportement voulu (fail closed), mais ce sont 2 posts non jugés.
4. **Log contradictoire.** `ai_qualifier.py:246` affiche « ✅ … - Opportunité retenue » pour un post qui est ensuite stocké « À vérifier », sans alerte (cas de #10).
5. **Branche probablement morte** [constaté à la lecture, non prouvé par un test d'intégration] : `HIGH_SCORE_REJECTS` (`ai_qualifier.py:122`) ne se remplit que pour un résultat `is_opportunity=false` noté 6 ou plus. Or la validation stricte (`Qualification.consistent_verdict`) refuse ce cas, et le chemin « incohérent » ressort plus tôt, vers « À vérifier ». En production, la section « REJETS NOTÉS ≥ 6 » du rapport ne devrait donc jamais rien contenir. Le test `tests/test_verdict_reasons.py` l'alimente en simulant `qualify`.
6. **Boucle de requalification possible.** Une réponse incohérente avec un score de exactement 5 (non-opportunité notée 5) n'est ni rejetée ni stockée. Le post n'est pas marqué vu et il sera requalifié, donc refacturé, à chaque collecte. Ce comportement est documenté dans le README comme voulu ; son coût réel est non mesuré.
7. **Défauts de qualité des brouillons**, observés le 2026-11-23 avec `groq:openai/gpt-oss-120b` et non corrigés :
   - un `suggested_reply` écrit en français pour un post en anglais, alors que la consigne dit « dans la langue du post » ;
   - du gras Markdown, que X n'affiche pas.

   Le prompt actuel ne contient aucune règle anti-Markdown (vérifié par grep), et aucun contrôle de langue n'existe.
8. **Valeurs par défaut décalées de la réalité.** Le code a toujours `QUALIFIER = gemini:gemini-2.5-flash` par défaut (`llm_client.DEFAULT_PROVIDERS`). Le compte Gemini est en HTTP 402 (crédits prépayés épuisés), et l'utilisateur a mis `QUALIFIER_PROVIDERS=groq:openai/gpt-oss-120b` dans son `.env` (message du 2026-11-23 à 07:58). Sans ce `.env` (CI, nouvelle machine), le QUALIFIER échouerait en 402 et tous les posts seraient retraités indéfiniment. Le contenu exact du `.env` n'a pas été lu (règle CLAUDE.md) : NON RENSEIGNÉ au-delà de ce que l'utilisateur en a dit.
9. **`.env.example` incomplet** : il ne contient aucune des variables `DDG_BACKENDS`, `DDG_EMPTY_RETRIES` et `DDG_RETRY_PAUSE` documentées dans le README (grep : 0 occurrence).
10. **Workflow GitHub Actions défectueux**, d'après le commentaire en tête du fichier :
    - la base est publiée **en clair** en artefact (`upload-artifact`, `path: leads.db`, `if: always()`) ;
    - le commit de la base chiffrée part sur la branche courante au lieu d'une branche de données ;
    - une action tierce non épinglée (`ad-m/github-push-action@master`).

    S'y ajoute le fait que le workflow ne transmet ni `AUDIT_MIN_SCORE`, ni `AUDIT_MAX_GAP`, ni `DDG_*`, ni `ENABLED_PLATFORMS`, ni `MAX_QUERIES_PER_RUN` : ce sont les valeurs par défaut du code qui s'appliqueraient. `MIN_SCORE` est lu depuis un *secret*. La CI utilise Python 3.11, le local 3.10.12.
11. **Documentation obsolète** : `CORRECTIFS_APPLIQUES.md` et `CORRECTIFS_CRITIQUES_APPLIQUES.md` datent d'avant cette série de sessions. Ils parlent d'un cron toutes les 6 h, de `MIN_SCORE` 7 par défaut, de `cryptography==42.0.5`, d'environ 35 requêtes, et affirment « MAINTENANT le système est production-ready ». Ils ne reflètent pas le code actuel. Le README et `ARCHITECTURE_MULTI_FOURNISSEURS.md`, eux, sont à jour au 2026-11-24.
12. **Leads alertés à tort** (historique) : #5 et #9 ont été alertés le 2026-11-23 avec un audit de 1/10, avant l'ajout du garde-fou d'audit (`6ac4051`). Ils restent en « Nouveau ».
13. **Les 5 posts notés 8/10 du run du 2026-11-23 à 14:26** ont été retirés de `seen_posts` pour être rejugés. Ils venaient de la requête « need a shopify developer », retirée depuis : ils ne seront rejugés que si une autre requête les ramène. Leur texte n'a jamais été conservé, donc leur nature est [INCONNU].

### 3.3 Seulement décidé [PRÉVU]
- Le multi-sources, la découverte de niches et l'« agent d'exécution » (annoncés par le conseiller, contenu NON RENSEIGNÉ).
- L'API officielle X payante, conditionnée aux premiers revenus.
- La réactivation du cron GitHub Actions, après correction du workflow.
- La correction de la langue et du Markdown des réponses, évoquée par le conseiller le 2026-11-23 (« on corrigera sa consigne, en même temps que la langue et le Markdown des réponses ») ; jamais demandée formellement.

### 3.4 Spéculé [INCONNU]
- La rentabilité des deux routes (affiliation, prestation) : aucune donnée.
- Qu'un lead d'X contacté à la main convertisse : aucun lead n'a été contacté, ou du moins aucun statut n'a été mis à jour dans le CRM.
- Que l'API X officielle résolve la fragilité de la collecte : non testé, prix NON RENSEIGNÉ.
- Que `qwen/qwen3.8-27b` (modèle « preview » chez Groq) reste disponible.

---

## 4. Stack et architecture

### 4.1 Langages, runtime, dépendances [FAIT]

| Élément | Version |
|---|---|
| Python local (`.venv`) | 3.10.12 |
| Python CI | 3.11 (`actions/setup-python@v5`) |
| OS local | Linux WSL2 (noyau 6.18.58.1-microsoft-standard-WSL2) sous Windows ; dépôt sur `/mnt/c/Users/travail/radar-opportunites` |

`requirements.txt` (versions épinglées, identiques au `pip freeze` de `.venv`) :

```
apify-client==2.5.1
google-genai==2.33.0
pydantic==2.14.4
requests==2.34.2
python-dotenv==1.2.4
ddgs==9.16.1
flask==3.1.3
tenacity==9.1.4
cryptography==50.0.2
pytest==9.2.0
```

Attention : le `python3` système n'a pas ces paquets (`google.genai` est introuvable). Il faut toujours utiliser `.venv/bin/python`.

### 4.2 Hébergement [FAIT]
- Exécution locale, à la main (`.venv/bin/python radar.py`).
- Dépôt GitHub `origin` = `https://github.com/yannick-marival/radar-opportunites.git`, branche `main`. Le caractère public ou privé du dépôt est NON RENSEIGNÉ.
- GitHub Actions : workflow présent, déclenchement manuel. Aucune exécution CI n'a été constatée dans nos sessions [INCONNU s'il a déjà tourné].
- Le tableau de bord écoute sur 127.0.0.1:5000, en local uniquement.

### 4.3 Services tiers [FAIT]

| Service | Usage | Clé (`.env`) | État |
|---|---|---|---|
| Groq (API compatible OpenAI) | FILTER `openai/gpt-oss-20b`, QUALIFIER (via `.env`) `openai/gpt-oss-120b`, AUDITOR `qwen/qwen3.8-27b` | `GROQ_API_KEY` | Fonctionne ; limites de débit atteintes ponctuellement |
| Google Gemini (SDK `google-genai`) | QUALIFIER par défaut dans le code (`gemini-2.5-flash`) | `GEMINI_API_KEY` | HTTP 402, crédits épuisés ; l'utilisateur ne recharge pas « pour l'instant » |
| DeepSeek | Fournisseur reconnu par le code | `DEEPSEEK_API_KEY` | Non utilisé ; **pas de prix dans la table**, donc refusé au démarrage s'il est configuré |
| ddgs (métamoteur) | Collecte X | aucune | Seul Yahoo est utile, et de façon intermittente |
| Telegram Bot API | Alertes | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | Fonctionne (6/6 alertes envoyées le 2026-11-23) |
| Apify | TikTok, Instagram, X (acteurs listés dans `config.APIFY_ACTORS`) | `APIFY_TOKEN` / `APIFY_API_TOKEN` | Non configuré, sources sautées |

Prix utilisés par le plafond de coût (`llm_client.MODEL_PRICES_PER_M`, en $ par million de tokens, relevés le 2026-11-23 par le conseiller ou l'utilisateur) :

| Modèle | Entrée | Sortie |
|---|---|---|
| `groq:openai/gpt-oss-20b` | 0.075 | 0.30 |
| `groq:openai/gpt-oss-120b` | 0.15 | 0.60 |
| `groq:qwen/qwen3.8-27b` | 0.80 | 4.00 |
| `gemini:gemini-2.5-flash` | 0.30 | 2.50 |

### 4.4 Schéma de données (SQLite, `leads.db`, mode WAL) [FAIT, `database.py:init_database`]

```sql
CREATE TABLE opportunities (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  external_id TEXT UNIQUE NOT NULL,      -- "x:<numéro /status/>"
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  platform TEXT NOT NULL, niche TEXT NOT NULL, score INTEGER NOT NULL,
  monetization_type TEXT NOT NULL,       -- "Recommandation d'outil" | "Prestation"
  estimated_value TEXT NOT NULL, original_text TEXT NOT NULL, summary TEXT NOT NULL,
  suggested_reply TEXT NOT NULL, dm_closing_script TEXT NOT NULL,
  url TEXT NOT NULL,                     -- https://x.com/<pseudo>/status/<id> : contient le pseudo
  status TEXT DEFAULT 'Nouveau',         -- Nouveau | À vérifier | Contacté | En discussion | Gagné | Perdu
  revenue REAL DEFAULT 0.0,
  notified INTEGER DEFAULT 0, notify_attempts INTEGER DEFAULT 0,
  audit_score INTEGER, confidence TEXT, auditor_model TEXT,
  review_reason TEXT                     -- ajouté par migration (ALTER TABLE)
);
CREATE TABLE state (key TEXT PRIMARY KEY, value TEXT, updated_at ...);
  -- clés utilisées : rotation_index, priority_queries (liste JSON de mots-clés)
CREATE TABLE seen_posts (
  external_id TEXT PRIMARY KEY,
  verdict TEXT NOT NULL,   -- rejected_too_short | rejected_filter | rejected_qualifier | review | qualified
  first_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
  reason TEXT              -- 120 caractères max, sans pseudo ni lien ; ajouté par migration
);
-- Index : idx_external_id, idx_platform, idx_status, idx_score, idx_notified, idx_created_at
```

La définition exacte de `state` se trouve dans `database.py` (§7). Purge (`purge_old_opportunities`) : suppression après 90 jours des opportunités « Nouveau », « À vérifier » et « Perdu », et des lignes `seen_posts` de plus de 90 jours.

### 4.5 Flux d'un passage (`radar.py`, `_run_radar`) [FAIT]

```
démarrage : init_database, purge 90 j, LLMClient (refus si un modèle n'a pas de prix → exit 1)
  → construction des 24 requêtes (config.NICHES), sélection : prioritaires (consommées) puis rotation
    circulaire à partir de rotation_index, 6 au total (MAX_QUERIES_PER_RUN)
  → pour chaque niche : collecte X via ddgs (moteur par moteur, passages vides rejoués 2 fois après 5 s)
       → garde uniquement les URLs avec /status/<id>, id = "x:<id>"
  → pour chaque post : déjà vu ? → ignoré
       texte < 15 caractères → seen(rejected_too_short)
       FILTER (oui/non + raison) : non → seen(rejected_filter, raison) ; illisible ou erreur → rien (retraité)
       QUALIFIER (JSON strict) : invalide → 1 nouvel essai → fournisseur suivant → rien (retraité)
                                incohérent ≥ 6 à chaque essai → seen(review) → stocké « À vérifier »
                                non-opportunité ou score < 5 → seen(rejected_qualifier, raison)
       AUDITOR si score ≥ MIN_SCORE (5) → note de 1 à 10
       seen(qualified)
  → stockage (insert_opportunity) ; statut « À vérifier » si review_reason() non nul
  → alertes Telegram pour les « Nouveau » non notifiés avec score ≥ MIN_SCORE ; renvoi des alertes
    en échec (3 fois au maximum, puis abandon)
  → rapport final : totaux, tableau par requête, liste « À vérifier » et rejets ≥ 6, coût, stats CRM
  → rotation_index += nombre de slots non prioritaires (modulo le nombre de requêtes)
```

---

## 5. Sources de données du radar

| Source | Nature | Accès | Statut légal / contractuel connu | Limites de débit | Fragilité | État |
|---|---|---|---|---|---|---|
| X via `ddgs` (moteur `yahoo` ; `duckduckgo`, `brave`, `startpage`, `mojeek` configurés mais vides) | Résultats de moteur de recherche (URL + titre + extrait) de pages `x.com/.../status/...` | Bibliothèque Python `ddgs` 9.16.1, qui interroge les moteurs par scraping HTML. Pas d'API officielle, pas de clé | NON RENSEIGNÉ : ni les CGU des moteurs ni celles de X n'ont été analysées. Le README dit seulement « Respectez les conditions d'utilisation de X » | Non documentées. Constaté : réponses vides environ 2 fois sur 3 sur Yahoo. Une `RatelimitException` est gérée dans le code | **Très élevée** : dépend d'un seul moteur, d'une bibliothèque de scraping (les noms de moteurs ont changé : `google`, `bing` et `yandex` n'existent plus en 9.16) et de l'indexation de X par Yahoo | [FAIT] Seule source active |
| X via Apify (`kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest`) | Scraper tiers payant au résultat | API Apify (`apify-client`) | NON RENSEIGNÉ | Crédit Apify vérifié avant appel (`MIN_APIFY_CREDIT_PCT=10`) | NON RENSEIGNÉ, jamais exécuté dans nos sessions | [FAIT] Inactif (pas de token, `USE_APIFY_X=false`) |
| TikTok via Apify (`clockworks/free-tiktok-scraper`) | Scraper tiers | API Apify | NON RENSEIGNÉ | 10 résultats par requête (`COLLECTION_LIMITS`) | NON RENSEIGNÉ | [FAIT] Désactivé (`ENABLED_PLATFORMS`) |
| Instagram via Apify (`apify/instagram-hashtag-scraper`) | Scraper tiers, par hashtag | API Apify | NON RENSEIGNÉ | 15 posts par hashtag | NON RENSEIGNÉ | [FAIT] Désactivé |
| API officielle X | API payante à l'usage | — | — | — | — | [PRÉVU, conditionnel] Prix et offre NON RENSEIGNÉS |
| Données de démonstration (`scrapers._generate_demo_data`) | Posts factices | Interne | — | — | — | [FAIT] Utilisées seulement en `--dry-run` |

Aucune source RSS et aucune saisie manuelle n'existent [FAIT].

---

## 6. Logique de scoring / filtrage

Tous les seuils ci-dessous sont [FAIT] dans le code. La colonne « pourquoi » reprend les raisons données dans nos échanges ; NON RENSEIGNÉ quand aucune raison n'a été donnée.

| Étape | Critère / seuil | Où | Pourquoi |
|---|---|---|---|
| Collecte | `site:x.com <mot-clé>`, sans guillemets, 30 résultats, `timelimit="w"` (7 jours), `region="wt-wt"`, `safesearch="off"` | `scrapers._ddg_pass`, `config.COLLECTION_LIMITS` | 30 et 7 jours : demande de l'utilisateur le 2026-11-23 (au lieu de 15 et 24 h), pour plus de résultats. Sans guillemets et `site:x.com` : seule variante qui renvoyait des tweets au diagnostic du 2026-11-23 |
| Collecte | Seulement les URLs avec `/status/<numéro>` ; id = `x:<numéro>` | `scrapers.x_external_id` | Ignorer profils, recherches et hashtags ; identifiant stable pour dédupliquer |
| Rotation | 6 requêtes par passage sur 24 | `config.MAX_QUERIES_PER_RUN` | Économie (historiquement, crédits Apify) |
| Déduplication | Post déjà dans `seen_posts` ou `opportunities` → ignoré | `ai_qualifier.qualify_post` | Ne pas requalifier ni payer deux fois |
| Pré-filtre | Texte < 15 caractères → rejet définitif | `ai_qualifier.py` | NON RENSEIGNÉ (hérité de la base) |
| FILTER | Réponse commençant par oui/yes → passe ; non/no → rejet définitif avec raison ; autre réponse → erreur (fournisseur suivant, puis retraité) | `llm_client.parse_yes_no`, `filter` | Une réponse illisible traitée comme un « non » perdait des posts pour toujours (bug corrigé le 2026-11-23) |
| FILTER | Question : demande d'outil, ou recherche de prestataire, freelance, dépannage urgent ou création sur mesure. Autopromotion, annonce de produit, emploi salarié classique ou blague → non | `FILTER_SYSTEM`, `FILTER_QUESTION` | Élargi aux prestations le 2026-11-23 ; « Shopify » retiré du prompt le 2026-11-24 |
| QUALIFIER | JSON strict (pydantic `strict=True`), aucune conversion de type ; 1 nouvel essai, puis fournisseur suivant | `Qualification`, `qualify` | Demande initiale de l'utilisateur (migration google-genai, validation stricte) |
| QUALIFIER | Barème du prompt : 9-10 demande explicite et précise ; 7-8 claire, contexte partiel ; 5-6 réelle mais vague ; 1-4 pas une vraie demande | `qualifier_system_prompt` | NON RENSEIGNÉ (barème hérité, puis adapté) |
| QUALIFIER | Cohérence : `is_opportunity=false` impose un score de 1 à 4, sinon la réponse est invalide | `Qualification.consistent_verdict` | Le 2026-11-23, 5 posts notés 8/10 ont été jugés non-opportunités puis rejetés pour toujours |
| QUALIFIER | Incohérent à chaque essai avec score ≥ 6 → « À vérifier » (jamais un rejet définitif) ; incohérent à 5 → non stocké, retraité | `inconsistent_high_score`, `qualify_post` | Demande de l'utilisateur du 2026-11-24 (point 2) |
| QUALIFIER | Rejet si `is_opportunity` est faux ou si score < 5 | `qualify_post` (seuil 5 codé en dur, distinct de `MIN_SCORE`) | `MIN_SCORE` est passé à 5 le 2026-11-23 ; le 5 codé en dur est NON RENSEIGNÉ |
| QUALIFIER | Routes : profil → « Prestation » ; outil, vidéo, design ou rédaction → « Recommandation d'outil » ; autre hors profil → outil seulement s'il en existe un adapté, sinon non-opportunité | prompt | Demande de l'utilisateur du 2026-11-23 (profil et routes) |
| Honnêteté | Brouillon refusé s'il contient « years of experience », « années d'expérience », « notre équipe », « our team » ou « agence » ; en « Recommandation d'outil », refusé s'il offre un service (« i can help », « dm me », « je peux vous aider », « contactez-moi »…) | `BANNED_DRAFT_PHRASES`, `SERVICE_OFFER_PHRASES`, `draft_problem` | Les brouillons inventaient de l'expérience et proposaient du montage vidéo (constaté le 2026-11-23) |
| AUDITOR | Seulement si score ≥ `MIN_SCORE` (5) ; note de 1 à 10 tirée par regex ; confiance `high` si l'écart est ≤ 1, sinon `low` ; échec → `unknown` | `audit` | Second avis d'une autre famille de modèles |
| Alerte | « À vérifier » sans alerte si l'audit est indisponible ou en échec, si audit < `AUDIT_MIN_SCORE` (5), ou si l'écart est ≥ `AUDIT_MAX_GAP` (4) | `ai_qualifier.review_reason` | L'opportunité #9 avait été alertée avec un audit de 1/10 |
| Alerte | Alerte Telegram si statut « Nouveau » et score ≥ `MIN_SCORE` ; marquée envoyée seulement si Telegram répond OK ; 3 renvois au maximum | `notifier.py`, `radar.retry_failed_alerts` | Demande de l'utilisateur ; « une alerte bloquée serait renvoyée à chaque passage » sans limite |
| Coût | `MAX_COST_PER_RUN` = 1.0 $ ; vérifié avant chaque appel ; tokens réels × prix par modèle ; modèle sans prix → refus au démarrage | `llm_client` | Le plafond comptait 0 $ pour Groq et Gemini (bug corrigé le 2026-11-23) |

Pondérations : il n'y en a aucune [FAIT]. Le score est celui que rend le QUALIFIER, et l'audit ne sert que de garde-fou binaire.

---

## 7. Code

Arborescence des fichiers suivis par git au commit `f62a935` (37 fichiers, 6 356 lignes) :

```
.env.example
.github/workflows/radar.yml
.gitignore
ARCHITECTURE_MULTI_FOURNISSEURS.md
CLAUDE.md
CORRECTIFS_APPLIQUES.md
CORRECTIFS_CRITIQUES_APPLIQUES.md
README.md
ai_qualifier.py
config.py
dashboard.py
database.py
encrypt_db.py
llm_client.py
notifier.py
radar.py
requirements.txt
scrapers.py
tests/conftest.py
tests/mutation_check.py
tests/test_alert_retry.py
tests/test_apify_absent.py
tests/test_audit_gate.py
tests/test_cost_cap.py
tests/test_dashboard.py
tests/test_ddg_backends.py
tests/test_drafts.py
tests/test_dry_run.py
tests/test_explain.py
tests/test_llm_client.py
tests/test_niche.py
tests/test_platforms.py
tests/test_query_report.py
tests/test_run_logs.py
tests/test_seen_posts.py
tests/test_telegram.py
tests/test_unreadable_answers.py
tests/test_verdict_reasons.py
tests/test_x_ids.py
```

Fichiers présents mais non suivis (ignorés par `.gitignore`, non reproduits ici) :
- `.env` : secrets, jamais lu ;
- `leads.db`, `leads.db-shm`, `leads.db-wal` ;
- `leads.db.bak-20261123` (et ses fichiers `-shm`/`-wal`), `leads.db.bak-20261124` ;
- `radar_run.log`, `radar_run-20261124.log` ;
- `.venv/`, `__pycache__/`.

Règles de travail fixées par l'utilisateur (`CLAUDE.md`, à respecter par le repreneur) : pas de suppression, déplacement ou écrasement sans accord explicite ; nettoyage par `git rm` dans un commit dédié ; ne jamais toucher à `.env` ; les tests n'écrivent jamais dans le vrai `leads.db` ; résultats de tests avec les chiffres exacts de la dernière exécution ; une seule session à la fois.

Commandes :

```bash
.venv/bin/python -m pytest -q              # tests (réseau bloqué, base temporaire)
.venv/bin/python tests/mutation_check.py   # 115 mutations, plusieurs minutes
.venv/bin/python radar.py --dry-run        # aucune API, base temporaire
.venv/bin/python radar.py --explain        # vraie collecte + vrai FILTER, rien n'est écrit (refusé en CI)
.venv/bin/python radar.py                  # vrai passage (écrit dans leads.db, envoie sur Telegram)
.venv/bin/python dashboard.py              # CRM : http://127.0.0.1:5000
```

Le contenu intégral de chaque fichier suit, tel quel, à la fin de ce document (§7-annexe), pour ne pas couper la lecture des sections 8 à 13.

---

## 8. Essayé et abandonné

| Essai | Abandon | Raison |
|---|---|---|
| Paquets `google-generativeai` et `duckduckgo_search` | Remplacés par `google-genai` et `ddgs` le 2026-11-23 (`b2b6749`) | Paquets dépréciés. Un import de repli vers `duckduckgo_search` subsiste dans `scrapers.py` |
| AUDITOR `groq:qwen/qwen3.6-27b` | Remplacé par `qwen/qwen3.8-27b` (`fd0e2fb`) | Plus listé par Groq le 2026-11-23 |
| QUALIFIER `gemini:gemini-2.5-flash` | Remplacé par `groq:openai/gpt-oss-120b` via le `.env` (le code n'est pas changé) | HTTP 402, crédits prépayés épuisés ; l'utilisateur ne recharge pas pour l'instant |
| Modèle `gemini-2.0-flash-exp` | Avant cette série de sessions (`CORRECTIFS_CRITIQUES_APPLIQUES.md`) | Expérimental, risque de retrait |
| Cron GitHub Actions toutes les 6 h (toutes les 3 h encore avant) | Retiré (`ba12bec`) | Défauts du workflow : base en clair en artefact, commit sur la branche courante, action non épinglée |
| TikTok et Instagram | Désactivés par config (`c461eab`) | Choix « X uniquement » de l'utilisateur ; raison détaillée NON RENSEIGNÉE (coût Apify probable [INCONNU]) |
| Niche « Montage Vidéo / UGC », type « Prestation / Drop-servicing » | Remplacée par « Demande de recommandation d'outil » (`4a66066`), puis par 2 niches (`0b154af`) | Recentrage de l'utilisateur ; ensuite, les demandes de montage sont routées vers des outils (« tu ne fais pas de montage ») |
| Niche unique « recommandation d'outil » | Élargie aux prestations (`0b154af`) | Demande de l'utilisateur du 2026-11-23 (« élargis… aux demandes de prestataires… ») |
| Requêtes Shopify (« cherche un développeur Shopify », « need a shopify developer », hashtag `shopifyhelp`) | Retirées (`f62a935`) | Shopify hors profil ; elles ont donné les 5 posts 8/10 incohérents |
| `ddgs` en mode « auto » (Wikipédia, Grokipedia en premier) | Liste explicite de moteurs (`39ec25f`) | « best tool for » a planté : backend Wikipédia avec la région `wt-wt`, donc `wt.wikipedia.org` (DNSError) |
| Moteurs `google`, `yahoo`, `yandex`, `bing` interrogés ensemble (`e92cf71`) | Remplacés (`2466a8f`) | `google`, `bing` et `yandex` n'existent pas en ddgs 9.16 (ignorés en silence) ; l'appel multi-moteurs mélange l'ordre et abandonne au premier moteur en échec |
| Variantes de requête : guillemets, `site:twitter.com` | Non retenues (diagnostic du 2026-11-23) | 0 tweet ; seul `site:x.com` sans guillemets a marché, sur Yahoo |
| 15 résultats sur 24 h | Passé à 30 sur 7 jours (`2eb7276`) | Trop peu de résultats |
| `MIN_SCORE` 7 | Passé à 5 (`0b154af`) | Demande de l'utilisateur |
| `cost_per_1k_tokens` unique | Prix entrée et sortie par modèle (`4ca85d0`) | Le compteur restait à 0 $ |
| FILTER : réponse illisible = « non » | Devenue une erreur (`658d434`) | Des posts étaient perdus pour toujours sans raison valable |
| Message « Score trop faible (n/10) » pour tout rejet du QUALIFIER | Remplacé par la raison du modèle (`f62a935`) | Il masquait la vraie cause (`is_opportunity=false` à 8/10) |
| `seen_posts` sans raison | Colonne `reason` ajoutée (`f62a935`) | Impossible de savoir pourquoi un post avait été rejeté |
| Rejets supprimés de `seen_posts` pour rejugement | 7 rejets FILTER le 2026-11-23, 5 rejets QUALIFIER 8/10 le 2026-11-24, chaque fois après une sauvegarde | Rejets dus à des bugs ; ce n'est pas un abandon, mais une opération ponctuelle |

---

## 9. Contraintes

- **Budget LLM** [FAIT] : `MAX_COST_PER_RUN=1.0` $ (dans le `.env`, d'après l'utilisateur). Coût constaté : entre 0,0004 $ et 0,0058 $ par passage. Aucun budget mensuel n'est fixé (NON RENSEIGNÉ).
- **Budget données** [FAIT] : l'utilisateur ne recharge pas Gemini « pour l'instant ». L'API X payante est différée jusqu'aux premiers revenus. Le budget Apify est NON RENSEIGNÉ (pas de token).
- **Temps** : NON RENSEIGNÉ (pas d'échéance donnée).
- **Matériel** [FAIT] : poste Windows avec WSL2, exécution locale à la main. Disponibilité (machine allumée, fréquence des runs) : NON RENSEIGNÉ.
- **Compétences** : le profil vendu est Python, scraping, Zapier/Make/n8n, Stripe et petits correctifs web [FAIT, déclaré]. Le niveau réel et la capacité à maintenir le code soi-même sont NON RENSEIGNÉS. L'utilisateur délègue l'exécution technique à Claude Code et l'analyse à un conseiller externe [FAIT, d'après les messages].
- **Légal et conformité identifiés** [FAIT] :
  - NLPD (loi suisse sur la protection des données), règles codées :
    - jamais de pseudo, d'identifiant de post ni de métadonnées de compte envoyés aux LLM ;
    - `seen_posts` sans texte ni auteur ;
    - raisons sans pseudo ni lien ;
    - purge après 90 jours ;
    - `--explain` masque pseudos et liens.
  - Limite constatée : `opportunities.url` contient le pseudo (`x.com/<pseudo>/status/<id>`) et `original_text` contient le texte du tweet. Les deux sont stockés et envoyés sur Telegram (lien).
  - Pas de lien dans la réponse publique ; un lien d'affiliation seulement en privé (prompt et README). Aucun programme d'affiliation ni aucun lien n'est configuré dans le code [FAIT, grep].
  - Les CGU de X et des moteurs de recherche, ainsi que les obligations de transparence sur l'affiliation, sont NON RENSEIGNÉES (non analysées).
- **Processus** [FAIT] : les règles de `CLAUDE.md` (§7), un test plus une mutation pour chaque bug corrigé, des commits nommés fichier par fichier, et le push sur `main` en fin de lot.

---

## 10. Décisions à trancher par la personne qui reprend

1. **[DÉCISION À TRANCHER] Critère de succès** : quel chiffre, sur quelle durée ? Par exemple nombre de leads contactés, de réponses, de CHF.
2. **[DÉCISION À TRANCHER] Source X** : garder `ddgs`/Yahoo (gratuit, environ 1 réponse sur 3), passer à l'API X officielle (payante, prix NON RENSEIGNÉ), ou réactiver Apify (payant). Dépend du point 1.
3. **[DÉCISION À TRANCHER] QUALIFIER par défaut** : recharger Gemini, ou mettre `groq:openai/gpt-oss-120b` comme valeur par défaut dans le code. Aujourd'hui, le code et le `.env` divergent (§3.2-8).
4. **[DÉCISION À TRANCHER] Automatisation** : corriger le workflow GitHub Actions et réactiver un cron, ou programmer le run sur le poste local. Le workflow publie la base en clair : ne pas le lancer tel quel.
5. **[DÉCISION À TRANCHER] Langue et Markdown des brouillons** : ajouter une consigne et un contrôle (refuser `**`, vérifier la langue) ?
6. **[DÉCISION À TRANCHER] Score 5 incohérent** : le retraiter indéfiniment (actuel), ou le router aussi vers « À vérifier » ?
7. **[DÉCISION À TRANCHER] Pseudo dans l'URL stockée** : est-ce acceptable au regard de la NLPD, ou faut-il ne stocker que `x.com/i/status/<id>` ?
8. **[DÉCISION À TRANCHER] Docs obsolètes** `CORRECTIFS_APPLIQUES.md` et `CORRECTIFS_CRITIQUES_APPLIQUES.md` : `git rm`, dans un commit dédié et avec l'accord de l'utilisateur, ou les garder ?
9. **[DÉCISION À TRANCHER] Lignes de démonstration 1 à 3** dans `leads.db` : les garder ou les supprimer (accord requis) ?
10. **[DÉCISION À TRANCHER] Les 5 posts 8/10 issus de la requête Shopify** : laisser faire, rejouer une fois cette requête en prioritaire pour les rejuger, ou abandonner ?
11. **[DÉCISION À TRANCHER] Shopify** : reste hors profil sauf si l'utilisateur dit savoir le faire (question posée par le conseiller ; réponse implicite « retirer », via le bloc envoyé tel quel).
12. **[DÉCISION À TRANCHER] Plugin claude-mem** : installé le 8 septembre depuis un dépôt GitHub tiers (selon le conseiller). Il enregistre les sessions et injecte des consignes. Le conseiller recommande de le désactiver (`/plugin`) s'il n'est pas utilisé sciemment. Aucune décision de l'utilisateur n'a été exprimée. Ce dossier a été en partie reconstruit grâce à sa base.
13. **[DÉCISION À TRANCHER] Ordre des chantiers annoncés** : multi-sources, découverte de niches, « agent d'exécution » (contenu NON RENSEIGNÉ).
14. **[DÉCISION À TRANCHER] Traitement des 10 opportunités en base**, dont #5 et #9 alertées malgré un audit de 1/10, et #10 « À vérifier » : à revoir à la main dans le tableau de bord.

---

## 11. Risques connus

### Techniques
- **Dépendance à un seul moteur (Yahoo) via une bibliothèque de scraping.** Un changement chez Yahoo ou dans `ddgs` ramène la collecte à 0, sans erreur visible autre que « 0 résultat ». Probabilité : élevée, constatée deux fois en deux jours (moteurs renommés, réponses intermittentes).
- **Modèle `qwen/qwen3.8-27b` en preview** : il peut disparaître. Dans ce cas, l'audit échoue, tout passe en « À vérifier » et **plus aucune alerte n'est envoyée** (fail closed), sans plantage.
- **Limites de débit Groq** : sur un gros lot, de nombreux posts sont retraités au passage suivant. Les rejets sont différés, pas perdus.
- **Valeur par défaut Gemini en 402** (§3.2-8) : sans `.env`, le radar tourne mais ne qualifie rien.
- **Extraits de moteur au lieu des tweets** : qualification sur un texte partiel.
- **Le workflow CI publie la base en clair** (artefact conservé 30 jours) et pousse via une action non épinglée.
- **Base locale unique** (`leads.db`) sans sauvegarde automatique ; seulement les copies manuelles `.bak-*`.

### Économiques
- Aucun lead n'a encore été contacté ni converti (CRM : 0 CHF). La valeur du radar n'est **pas démontrée**.
- Le volume est faible : entre 0 et 6 opportunités par passage sur les 4 vrais runs, dont plusieurs douteuses (audits de 1/10).
- Le coût LLM est négligeable (moins de 0,01 $ par passage). Les coûts de source futurs (API X) sont NON RENSEIGNÉS.
- La route affiliation n'a aucun programme d'affiliation configuré : revenu actuel possible = 0 sur cette route.

### Juridiques
- CGU de X et des moteurs : collecte indirecte par moteurs de recherche, statut NON RENSEIGNÉ.
- NLPD : pseudo présent dans l'URL stockée, texte du tweet stocké et envoyé à des fournisseurs LLM (Groq ; Google si Gemini est réactivé). Analyse de conformité NON RENSEIGNÉE au-delà des règles codées.
- Affiliation : obligations de transparence (mention du lien affilié) NON RENSEIGNÉES.
- Messages privés non sollicités : les règles anti-spam de X sur les DM et réponses à des inconnus sont NON RENSEIGNÉES.

---

## 12. Prochaine étape recommandée

**Recommandation : avant tout nouveau code, faire traiter à la main par l'utilisateur les leads déjà en base, puis mesurer.** Concrètement :
1. Ouvrir le tableau de bord, relire les opportunités #4 à #10, et contacter celles qui sont réelles avec les brouillons, corrigés à la main si besoin (langue, Markdown). Les meilleurs candidats sont #4, #7 et #8, qui ont un audit de 8 à 9/10 et une confiance `high`.
2. Mettre à jour les statuts (Contacté, En discussion, Gagné, Perdu) et le revenu.
3. Fixer le critère de succès (§10-1), par exemple « au moins un lead en discussion sur N contactés ».

**Pourquoi :**
- Le pipeline technique fonctionne de bout en bout et coûte moins d'un centime par passage. Le maillon non prouvé n'est plus le code, c'est la valeur commerciale des leads : 0 lead contacté à ce jour d'après la base.
- Chaque décision coûteuse ouverte en dépend : API X payante, automatisation, multi-sources.
- Investir dans la source avant de savoir si un lead d'X convertit, c'est optimiser un maillon dont on ignore l'utilité.

**En parallèle, petits correctifs techniques à faible risque**, chacun avec test et mutation selon la règle du projet :
- aligner `DEFAULT_PROVIDERS["QUALIFIER"]` sur `groq:openai/gpt-oss-120b` ;
- corriger le log « Opportunité retenue » pour les « À vérifier » ;
- ajouter la consigne anti-Markdown et le contrôle de langue ;
- compléter `.env.example` avec les variables `DDG_*`.

Rien de cela ne doit passer avant la décision de l'utilisateur sur ces points (§10).

---

## 13. Journal complet de notre travail

Sources : les messages de l'utilisateur et les résumés de session (base claude-mem), l'historique git et les logs de run. Les chiffres de tests et de mutations sont ceux rapportés à la fin de chaque lot.

### Avant 2026-11-23 [FAIT, origine NON RENSEIGNÉE]
- Le projet existait déjà : commit `7cf9d90` « Baseline: radar-opportunites as found on 2026-11-23, unmodified », puis `ba12bec` (cron retiré, déclenchement manuel), tous deux antérieurs à la première demande de cette série.
- Les lignes de démonstration 1 à 3 de `leads.db` datent du 2026-11-21.
- Les fichiers `CORRECTIFS_*.md` décrivent un travail antérieur dont l'auteur est NON RENSEIGNÉ.

### 2026-11-23

**Lot 1 (demande à 06:15).** Dix points, un commit par point. Commits `cb3e315` à `4bd3625` :
- `CLAUDE.md` ;
- migration vers google-genai et ddgs, validation stricte ;
- mode X uniquement ;
- niche unique « recommandation d'outil » ;
- identifiants `x:` tirés de `/status/` ;
- `--dry-run` isolé ;
- table `seen_posts` ;
- alerte marquée envoyée seulement sur un OK Telegram ;
- XSS et revenu « nan » du tableau de bord ;
- métriques dans les logs ;
- contrôle par mutation.

Résultat rapporté : 45 tests réussis, 28/28 mutations. Deux corrections non demandées : le token Telegram masqué dans les logs d'erreur, et l'échappement des URL dans le HTML des alertes. **Validé par l'utilisateur et le conseiller** (« Le rapport est bon »).

**Lot 2 (demande à 07:17).**
- Remplacement de `qwen3.6-27b` par `qwen3.8-27b` partout (`fd0e2fb`) ;
- vérification des modèles par un appel minimal ;
- fonctionnement sans Apify (`ba32d88`) ;
- renvoi des alertes en échec, 3 fois au maximum (`b860edd`) ;
- docs (`da407b9`) et tests (`a565cb2`).

Un défaut a été découvert pendant ce lot : le plafond de coût comptait 0 $.

**Lot 3 (demande à 07:30).** Plafond de coût réel, avec des prix entrée et sortie par modèle (`4ca85d0`). Résultat : 63 tests, 42/42 mutations. **Validé.**

**Lot 4 (demande à 07:58).** Gemini en 402 ; l'utilisateur passe le QUALIFIER sur `groq:openai/gpt-oss-120b` dans son `.env`. Le prix est ajouté (`9a91635`). Un appel minimal rend un JSON valide (score 9/10, 0,000462 $). Résultat : 64 tests, 44/44 mutations. Défauts de qualité signalés et **non corrigés** (non demandés) : langue de la réponse et Markdown.

**Vrai run n° 1** (lancé par l'utilisateur, entre environ 08:00 et 08:23 ; heure exacte NON RENSEIGNÉE) :
- 2 requêtes sur 8 (`MAX_QUERIES_PER_RUN=2` à ce moment-là) ;
- 7 tweets, le plus récent avait 15 minutes ; 0 opportunité ; 0,0004 $ ;
- « best tool for » a planté (Wikipédia DNSError) et le FILTER a rejeté 7 posts sur 7.

**Lot 5 (demande à 08:23).**
- `ddgs` sans Wikipédia, un nouvel essai par requête en échec (`39ec25f`) ;
- mode `--explain` (`a1d3586`) ;
- affichage de la rotation modulo le nombre de requêtes, plus des correctifs du contrôle par mutation (`26fdd7c`, `0d13fda`).

Résultat : 79 tests, 56/56 mutations. On ne sait pas si l'utilisateur a lancé `--explain` ensuite (NON RENSEIGNÉ).

**Audit en lecture seule (demande à 09:14).** Liste exhaustive des restrictions, seuils et rejets, fichier et ligne pour chacun. Livrée dans la conversation de cette session, sans fichier ; son contenu détaillé n'est pas conservé ici (NON RENSEIGNÉ). Constat principal : un FILTER vide ou illisible était traité comme un « non ». Aucun code modifié.

**Lot 6 (demande à 09:22).**
- Suppression, avec l'accord de l'utilisateur, de 3 fichiers vides non suivis nommés `2.`, `Ensuite` et `Premier`, créés par erreur depuis un collage ;
- réponse illisible = erreur pour le FILTER et le QUALIFIER (`658d434`, `633ff18`) ;
- sauvegarde `leads.db.bak-20261123`, puis retrait de 7 rejets FILTER de `seen_posts` ;
- DDG à 30 résultats sur 7 jours (`2eb7276`) ;
- élargissement aux prestations, `MIN_SCORE` à 5, rapport par requête (`0b154af`, `1a95dae`) ;
- `*.db.bak-*` ajouté au `.gitignore` (`e86d52b`).

Résultat : 113 tests, 68/68 mutations.

**Vrai run n° 2** (vers 10:18) : 66,4 s, 24 résultats DDG, 21 posts passés au FILTER, **6 opportunités, 6 alertes envoyées**, 0,005791 $. Trois requêtes anglaises sont restées à 0 résultat. L'opportunité #9 a été alertée avec un audit de 1/10.

**Lot 7 (demande à 13:16).**
- Diagnostic réel de `ddgs` : seul Yahoo renvoie des tweets, environ une fois sur trois ; `site:x.com` sans guillemets ; `google`, `bing` et `yandex` invalides. Commits `e92cf71`, puis `2466a8f` (moteurs valides, Yahoo en premier, passages vides rejoués) ;
- garde-fou d'audit, statut « À vérifier » (`6ac4051`) ;
- brouillons honnêtes, profil et routes, 6 requêtes de profil (`d559ba7`).

Résultat : 154 tests, 95/95 mutations.

**Vrai run n° 3** (14:26 UTC, 15:26 locales) : 102,7 s, 38 résultats DDG, 35 posts, **0 opportunité**, 0,005560 $. Cinq posts ont été notés 8/10 mais jugés non-opportunités ; ils sont rejetés et marqués vus, avec un log trompeur (« Score trop faible »). Tous viennent de « need a shopify developer ». « urgent help with my website » est resté à 0 résultat.

### 2026-11-24

**04:53.** L'utilisateur demande à être prévenu de la fin du run n° 3 ; résultats rapportés.

**Lot 8 (demande à 05:00, reprise par « continue » à 05:21).**
- Cohérence du QUALIFIER, « À vérifier » pour les scores ≥ 6 incohérents, raisons dans `seen_posts` et dans le log ;
- Shopify retiré, requêtes prioritaires, docs.

Opérations sur les données :
- sauvegarde `leads.db.bak-20261124` (50 lignes `seen_posts`), puis retrait des 5 posts 8/10. Ils ont été identifiés par l'ordre du log : posts n° 8 et 31 à 34 du run n° 3, soit les 5 lignes `rejected_qualifier` les plus anciennes. La 6e (score 2/10) a été conservée ;
- l'état `priority_queries` reçoit les 6 requêtes du profil.

Vérification : 169 tests, 115/115 mutations. Commit `f62a935`, poussé sur `origin/main`.

**Vrai run n° 4** (vers 06:00) : résultats au §3.1. Une opportunité « À vérifier » (#10), 0 alerte, 0,005198 $. Log écrit dans un nouveau fichier `radar_run-20261124.log`, pour ne pas écraser `radar_run.log`.

**08:36.** Demande de ce dossier de passation : le présent fichier `PASSATION_RADAR.md`, **non commité**.

### Ce qui a été validé ou non
- **Validé explicitement** par l'utilisateur ou le conseiller : les lots 1 à 7, d'après leurs messages suivants (« Le rapport est bon », « La moitié de ce rapport est une bonne nouvelle… »).
- **Lot 8 et run n° 4** : rapport rendu, aucune réaction de l'utilisateur à ce jour (NON RENSEIGNÉ).
- **Jamais validé ni décidé** : tous les points du §10.

---

# 7-annexe. Contenu intégral des fichiers suivis (commit `f62a935`)

Reproduit tel quel, sans retouche. `.env` n'est pas inclus ; `.env.example` ne contient que des valeurs d'exemple.


## `.env.example`

~~~~text
# Apify API Token (get it from https://console.apify.com/account/integrations)
APIFY_TOKEN=your_apify_token_here

# ═══════════════════════════════════════════════════════════
# ARCHITECTURE LLM MULTI-FOURNISSEURS (Cascade + Second Avis)
# ═══════════════════════════════════════════════════════════

# FILTER: Pré-filtrage rapide (Groq gratuit recommandé)
# Format: provider:model,provider:model (cascade avec repli)
# Vide ou absent: groq:openai/gpt-oss-20b (vérifier sur console.groq.com/docs/models)
FILTER_PROVIDERS=groq:openai/gpt-oss-20b

# QUALIFIER: Qualification complète (Gemini recommandé)
# Exemples Gemini: gemini-2.5-flash, gemini-2.5-pro (la série 1.5 est retirée)
# Vide ou absent: gemini:$GEMINI_MODEL, sinon gemini:gemini-2.5-flash
QUALIFIER_PROVIDERS=gemini:gemini-2.5-flash

# AUDITOR: Second avis d'une famille différente du QUALIFIER
# Active uniquement sur les posts avec score >= MIN_SCORE
# Vide ou absent: groq:qwen/qwen3.8-27b (DeepSeek reste possible: deepseek:deepseek-chat)
AUDITOR_PROVIDERS=groq:qwen/qwen3.8-27b

# Clés API (clés propres à ce projet, séparées de VERITY+)
GROQ_API_KEY=your_groq_api_key_here
GEMINI_API_KEY=your_gemini_api_key_here
DEEPSEEK_API_KEY=your_deepseek_api_key_here

# Plafond de coût par passage en $ (tokens réels x prix de MODEL_PRICES_PER_M dans llm_client.py).
# Un modèle sans prix connu est refusé au démarrage.
MAX_COST_PER_RUN=1.0

# Telegram Bot Configuration
TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
TELEGRAM_CHAT_ID=your_telegram_chat_id_here

# Plateformes actives: x (défaut), tiktok, instagram. Ex: ENABLED_PLATFORMS=x,tiktok
ENABLED_PLATFORMS=x

# X/Twitter Scraping (set to true to use Apify, false to use free DuckDuckGo)
USE_APIFY_X=false

# Minimum score threshold for Telegram notifications (1-10)
MIN_SCORE=5
# Pas d'alerte (statut « À vérifier ») si audit < AUDIT_MIN_SCORE ou écart >= AUDIT_MAX_GAP
AUDIT_MIN_SCORE=5
AUDIT_MAX_GAP=4

# Maximum queries per run (to avoid exhausting quotas, all queries covered over the day)
MAX_QUERIES_PER_RUN=6

# Minimum Apify credit threshold (percentage) - skip platform if remaining < this %
MIN_APIFY_CREDIT_PCT=10

~~~~

## `.github/workflows/radar.yml`

~~~~yaml
name: 🎯 Radar d'Opportunités Auto

on:
  # Déclenchement manuel uniquement. Le cron '0 */6 * * *' est retiré tant
  # que le workflow n'est pas corrigé (base publiée en clair en artefact,
  # commit sur la branche courante au lieu d'une branche data, action tierce
  # non épinglée). À réactiver seulement après ces corrections.
  workflow_dispatch:

# Empêche les exécutions parallèles sur la même base de données
concurrency:
  group: radar
  cancel-in-progress: false

jobs:
  scan-opportunities:
    runs-on: ubuntu-latest
    timeout-minutes: 30

    steps:
      - name: 📥 Checkout du code
        uses: actions/checkout@v4

      - name: 🐍 Setup Python 3.11
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: 'pip'

      - name: 📦 Installation des dépendances
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt

      - name: 📊 Restauration de la base de données chiffrée
        env:
          DB_ENCRYPTION_KEY: ${{ secrets.DB_ENCRYPTION_KEY }}
        run: |
          if [ -f leads.db.encrypted ]; then
            if [ -z "$DB_ENCRYPTION_KEY" ]; then
              echo "❌ ERREUR: leads.db.encrypted existe mais DB_ENCRYPTION_KEY est vide"
              echo "Impossible de déchiffrer la base de données"
              exit 1
            fi
            echo "📥 Restauration de la base chiffrée..."
            python3 encrypt_db.py decrypt "$DB_ENCRYPTION_KEY"
            if [ $? -ne 0 ]; then
              echo "❌ ERREUR: Échec du déchiffrement"
              echo "Clé incorrecte ou fichier corrompu"
              exit 1
            fi
            echo "✅ Base de données restaurée"
          else
            echo "🆕 Première exécution: nouvelle base de données sera créée"
          fi

      - name: 🎯 Exécution du radar
        env:
          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
          GROQ_API_KEY: ${{ secrets.GROQ_API_KEY }}
          DEEPSEEK_API_KEY: ${{ secrets.DEEPSEEK_API_KEY }}
          FILTER_PROVIDERS: ${{ vars.FILTER_PROVIDERS }}
          QUALIFIER_PROVIDERS: ${{ vars.QUALIFIER_PROVIDERS }}
          AUDITOR_PROVIDERS: ${{ vars.AUDITOR_PROVIDERS }}
          MAX_COST_PER_RUN: ${{ vars.MAX_COST_PER_RUN }}
          TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
          USE_APIFY_X: ${{ secrets.USE_APIFY_X }}
          MIN_SCORE: ${{ secrets.MIN_SCORE }}
        run: |
          python radar.py

      - name: 💾 Sauvegarde de la base de données chiffrée
        if: success()
        env:
          DB_ENCRYPTION_KEY: ${{ secrets.DB_ENCRYPTION_KEY }}
        run: |
          if [ -n "$DB_ENCRYPTION_KEY" ] && [ -f leads.db ]; then
            echo "🔐 Chiffrement de la base de données..."
            python3 encrypt_db.py encrypt "$DB_ENCRYPTION_KEY"
            echo "✅ Base chiffrée"

            git config --local user.email "radar@github-actions.com"
            git config --local user.name "Radar Bot"
            git add leads.db.encrypted
            git diff --quiet && git diff --staged --quiet || git commit -m "🤖 Update: Base de données chiffrée mise à jour"
          else
            echo "⚠️ DB_ENCRYPTION_KEY manquant ou leads.db absent, sauvegarde ignorée"
          fi

      - name: 📤 Push des changements
        if: success()
        uses: ad-m/github-push-action@master
        with:
          github_token: ${{ secrets.GITHUB_TOKEN }}
          branch: ${{ github.ref }}

      - name: 📊 Upload de la base en artefact (backup)
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: leads-db-${{ github.run_number }}
          path: leads.db
          retention-days: 30

      - name: ✅ Résumé de l'exécution
        if: always()
        run: |
          echo "🎯 Radar d'opportunités terminé"
          if [ -f leads.db ]; then
            echo "✅ Base de données mise à jour"
          fi

~~~~

## `.gitignore`

~~~~text
.env
*.db
!*.db.encrypted
*.db-journal
*.db-wal
*.db-shm
__pycache__/
*.pyc
.venv/
venv/
*.log
*.db.bak-*

~~~~

## `ARCHITECTURE_MULTI_FOURNISSEURS.md`

~~~~markdown
# Architecture Multi-Fournisseurs LLM

## Vue d'ensemble

Chaque post X jamais vu passe par une cascade à 3 rôles :

```
📥 POST X (jamais vu, texte ≥ 15 caractères)
     ↓
🔍 FILTER     groq:openai/gpt-oss-20b     oui / non : demande d'outil ou de prestation ?
     ↓ oui
🤖 QUALIFIER  gemini:gemini-2.5-flash     JSON validé strictement (schéma imposé)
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
- **Défaut** : `gemini:gemini-2.5-flash`, via le SDK `google-genai` (`genai.Client`) avec `system_instruction` et `response_schema` = modèle pydantic `Qualification`.
- **Validation stricte** pour tous les fournisseurs (aucune conversion de type : un score `"7"` en chaîne est refusé). Une réponse invalide a droit à **un seul nouvel essai**, puis on passe au fournisseur suivant de la liste.
- **Champs** : `is_opportunity` (bool), `score` (entier 1-10), `niche`, `monetization_type` (exactement « Recommandation d'outil » ou « Prestation »), `estimated_value` (commission plausible, ou fourchette de prix pour une prestation), `summary` (français), `suggested_reply` (langue du post, sans lien : 1 ou 2 outils, ou offre d'aide sur une prestation du profil `USER_PROFILE` ; monteur vidéo, designer ou rédacteur → recommandation d'outil), `dm_closing_script` (message privé : comparatif d'outils, ou proposition d'en discuter avec délai et budget).

- **Contrôle d'honnêteté** (validateur de `Qualification`) : `suggested_reply` et `dm_closing_script` refusés s'ils contiennent « years of experience », « années d'expérience », « notre équipe », « our team » ou « agence », ou, pour une recommandation d'outil, une offre de service. Le refus compte comme une réponse hors schéma.

### 3. AUDITOR : second avis
- **Défaut** : `groq:qwen/qwen3.8-27b` (famille différente du QUALIFIER)
- **Déclenché** seulement si `score >= MIN_SCORE` (défaut 5)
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
| `groq:openai/gpt-oss-120b` (QUALIFIER de repli tant que Gemini est en 402) | 0,15 | 0,60 |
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

~~~~

## `CLAUDE.md`

~~~~markdown
# Règles pour Claude Code

- Ne jamais supprimer, déplacer, renommer ou écraser un fichier ou un dossier sans mon accord explicite dans la session en cours.
- Tout nettoyage passe par `git rm` dans un commit dédié. Jamais de `rm`, `git clean`, `git restore .`, `git checkout -- .` ni `git add -A` sans accord.
- Ne jamais toucher à `.env`, ni afficher une clé ou un secret dans la conversation.
- Les tests n'écrivent jamais dans le vrai `leads.db` : base temporaire uniquement.
- Rapporter un résultat de tests avec les chiffres exacts de la dernière exécution, jamais de mémoire.
- Une seule session Claude Code à la fois sur ce dossier.

~~~~

## `CORRECTIFS_APPLIQUES.md`

~~~~markdown
# 🔧 Correctifs de Production Appliqués

Version corrigée du Radar d'Opportunités avec tous les correctifs de sécurité et robustesse.

## ✅ Correctifs Critiques Appliqués

### Configuration
- Modèle Gemini configurable (GEMINI_MODEL dans .env)
- Rotation des requêtes (MAX_QUERIES_PER_RUN=6)
- Seuil crédit Apify (MIN_APIFY_CREDIT=1.0)

### Base de données
- Table state pour rotation
- Purge automatique 90 jours (NLPD)
- external_id préfixé par plateforme

### Scrapers
- Import ddgs avec fallback
- Vérification crédit Apify avant chaque appel
- Fonction normalize_item() pour gérer variations de champs
- Gestion RatelimitException DuckDuckGo

### Qualification IA
- Pré-filtrage textes courts (<15 caractères)
- Pré-filtrage doublons (vérifie base avant qualification)
- Gestion erreur 429 (quota Gemini)
- Validation JSON stricte avec retry
- Rate limiting 1 req/sec

### Notifications Telegram
- html.escape() standard pour TOUS les champs
- Troncature après échappement
- Logs tronqués (100 caractères)

### Dashboard CRM
- Autoescape Jinja activé
- Validation API stricte (liste blanche statuts, revenue >= 0)

### GitHub Actions
- Cron modifié: 6h au lieu de 3h (4 passages/jour)
- Concurrency: empêche exécutions parallèles

## ⚠️ Ce que le --dry-run NE teste PAS

Le mode test valide l'architecture mais ne prouve pas:
- Que les actors Apify renvoient des données exploitables
- Que DuckDuckGo indexe bien les tweets récents
- Que votre quota Gemini gratuit suffira

**Vérification au 1er passage réel**: observez les logs plateforme par plateforme.

## 🔐 Sécurité

Tous les correctifs de sécurité critiques sont en place:
- Injection XSS bloquée (autoescape Jinja)
- Injection HTML Telegram bloquée (html.escape)
- Validation inputs API (liste blanche + types)
- Logs tronqués (pas de fuite de données)

## 📊 Tests Effectués

✅ database.py: fonctionnel avec nouveau schéma
✅ Échappement HTML: testé avec <script> et & 
✅ Pipeline complet: --dry-run réussi
✅ Dashboard: HTTP 200 avec autoescape

~~~~

## `CORRECTIFS_CRITIQUES_APPLIQUES.md`

~~~~markdown
# ✅ CORRECTIFS CRITIQUES APPLIQUÉS

Tous les correctifs bloquants pour la production sont maintenant implémentés.

## 🔥 Les 3 Correctifs CRITIQUES (Bloquants)

### 1. ✅ Rotation des Requêtes (ÉCONOMIE CRÉDITS)
**Problème**: Toutes les requêtes partaient à chaque passage → épuisement des crédits en 1 semaine.

**Solution**:
- `MAX_QUERIES_PER_RUN=6` lu et appliqué dans `radar.py`
- Index de rotation stocké dans table `state`
- Sur ~35 requêtes totales, seulement 6 jouées par passage
- Rotation circulaire: toutes les requêtes couvertes en 1 journée
- Logs affichent: `🔄 Rotation: 6 requêtes sur 35 (index: X)`

**Fichiers modifiés**: `radar.py`, `database.py` (get_state/set_state)

### 2. ✅ Modèle Gemini (STABILITÉ)
**Problème**: `gemini-2.0-flash-exp` est expérimental, Google le retirera.

**Solution**:
- Défaut changé à `gemini-2.5-flash` (stable)
- Paramètre `GEMINI_MODEL` dans `.env` pour adaptation future
- Fichiers: `.env.example`, `config.py`

**Action utilisateur**: Vérifier le modèle disponible dans Google AI Studio avant le 1er passage réel.

### 3. ✅ Persistance Base (DÉDUPLICATION)
**Problème**: GitHub Actions démarre avec machine vierge → `leads.db` perdue → alertes dupliquées toutes les 6h.

**Solution**:
- Script `encrypt_db.py` créé (chiffrement Fernet)
- Workflow modifié:
  1. **Restauration**: Déchiffre `leads.db.encrypted` au début
  2. **Sauvegarde**: Chiffre et commite `leads.db.encrypted` à la fin
- Clé de chiffrement dans secret GitHub `DB_ENCRYPTION_KEY`
- `.gitignore` autorise `!*.db.encrypted`

**Dépendance ajoutée**: `cryptography==42.0.5` dans `requirements.txt`

**Setup requis**:
```bash
# Générer la clé
python3 encrypt_db.py generate

# Ajouter dans GitHub Secrets:
# - DB_ENCRYPTION_KEY: (la clé générée)
```

---

## 🔧 Correctifs Secondaires (Non-bloquants mais importants)

### Seuil Apify Cohérent
- Paramètre renommé: `MIN_APIFY_CREDIT_PCT=10` (pourcentage)
- Code utilise maintenant `config.MIN_APIFY_CREDIT_PCT` au lieu de valeur figée
- Fichiers: `.env.example`, `config.py`, `scrapers.py`

### Dashboard Sécurisé
- ✅ Écoute sur `127.0.0.1` (pas `0.0.0.0`)
- ✅ Autoescape Jinja activé
- ✅ Validation inputs API (liste blanche statuts, revenue >= 0)

---

## ⚠️ LIMITATIONS DU --dry-run

Le mode test valide l'architecture mais **NE PROUVE PAS**:

| Ce qui est testé | Ce qui n'est PAS testé |
|------------------|------------------------|
| ✅ Pipeline complet fonctionne | ❌ Actors Apify renvoient des données exploitables |
| ✅ Rotation des requêtes active | ❌ DuckDuckGo indexe les tweets récents |
| ✅ Échappement HTML fonctionne | ❌ `normalize_item()` gère toutes les variations de champs réels |
| ✅ Base SQLite créée | ❌ Quota Gemini gratuit suffisant |

**Vérification au 1er passage réel**: Observez les logs plateforme par plateforme.

---

## 📋 Setup Final pour GitHub Actions

### 1. Générer la clé de chiffrement
```bash
python3 encrypt_db.py generate
```

### 2. Ajouter les secrets GitHub
Repo → Settings → Secrets → Actions

**Secrets requis**:
- `APIFY_TOKEN`
- `GEMINI_API_KEY`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `DB_ENCRYPTION_KEY` ⭐ (nouveau, critique pour déduplication)

**Optionnels**:
- `USE_APIFY_X` (default: false)
- `MIN_SCORE` (default: 7)

### 3. Premier passage manuel
Avant d'activer le cron, testez manuellement:
1. Remplissez `.env` localement
2. `python3 radar.py` (passage réel)
3. Vérifiez les logs de chaque plateforme
4. Si OK: `python3 encrypt_db.py encrypt <votre_clé>`
5. Commit `leads.db.encrypted`
6. Push vers GitHub

Le cron prendra le relais (6h, 4 passages/jour).

---

## 🔍 Ce Qui Reste à Vérifier en Production

1. **normalize_item()**: Fonctionne avec vraies réponses Apify ?
   - Testable seulement avec données réelles
   - En cas d'erreur: logs `⚠️ Item ignoré (ID ou URL manquant)`

2. **DuckDuckGo**: Indexe les tweets récents ?
   - Très peu de résultats attendus (≤5 par requête)
   - C'est normal, ce n'est qu'un fallback gratuit

3. **Quota Gemini gratuit**: Suffisant ?
   - 6 requêtes/passage × 4 passages/jour = 24 qualifications/jour
   - Pré-filtrage réduit les appels (textes courts + doublons)

---

## 📝 Résumé des Fichiers Critiques

| Fichier | Rôle |
|---------|------|
| `encrypt_db.py` | ⭐ Chiffrement/déchiffrement base |
| `radar.py` | ⭐ Rotation des requêtes implémentée |
| `.github/workflows/radar.yml` | ⭐ Restauration/sauvegarde chiffrée |
| `config.py` | Modèle gemini-2.5-flash, seuil 10% |
| `.gitignore` | Autorise `!*.db.encrypted` |

---

**🎯 MAINTENANT le système est production-ready.**

Testez localement avec vos vraies clés API, observez les logs, puis activez GitHub Actions.

~~~~

## `README.md`

~~~~markdown
# 🎯 Radar d'Opportunités

Repère sur **X (Twitter)** deux types de demandes, les qualifie avec des LLM et prépare une réponse : **recommandation d'outil** (affiliation) ou **prestation**, seulement dans le profil défini par `USER_PROFILE` (Python, scraping, automatisations Zapier/Make/n8n, intégration Stripe, petits correctifs web). Une demande de monteur vidéo, de designer ou de rédacteur est routée en **recommandation d'outil** (Submagic, OpusClip, Descript, CapCut…), sans offre de service.

## ✨ Fonctionnalités

- 📡 **Collecte X via DuckDuckGo** (gratuit, sans Apify). TikTok et Instagram sont désactivés par config, le code est conservé (`ENABLED_PLATFORMS`).
- 🎯 **Deux niches**, 24 requêtes FR/EN en rotation : « Demande de recommandation d'outil » (`alternative à`, `alternative to`, `quel logiciel pour`, `best tool for`, `trop cher`…) et « Demande de prestation » (`cherche un monteur vidéo`, `urgent help with my website`, `looking for a freelancer`, `need a scraper`, `stripe integration help`, `cherche un développeur python`…). Voir `config.py`.
- 🦆 **DuckDuckGo** : 30 résultats par requête, 7 derniers jours.
- 🤖 **Qualification en cascade** : FILTER `groq:openai/gpt-oss-20b` → QUALIFIER `gemini:gemini-2.5-flash` → AUDITOR `groq:qwen/qwen3.8-27b` (voir `ARCHITECTURE_MULTI_FOURNISSEURS.md`).
- 💬 **Réponse générée** : réponse publique sans lien (1 ou 2 outils, ou offre d'aide pour une prestation du profil) + message privé. `monetization_type` vaut « Recommandation d'outil » ou « Prestation ».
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
- `GROQ_API_KEY` : https://console.groq.com (FILTER et AUDITOR)
- `GEMINI_API_KEY` : https://aistudio.google.com/apikey (QUALIFIER)
- `TELEGRAM_BOT_TOKEN` : bot créé avec @BotFather
- `TELEGRAM_CHAT_ID` : votre ID (@userinfobot)

**Optionnel :**
- `FILTER_PROVIDERS`, `QUALIFIER_PROVIDERS`, `AUDITOR_PROVIDERS` : vides = modèles par défaut ci-dessus
- `DDG_BACKENDS` : moteurs interrogés par ddgs, **un par un et dans cet ordre**, résultats fusionnés (défaut : `yahoo,duckduckgo,brave,startpage,mojeek`, les seuls noms valides en ddgs 9.16 ; un nom inconnu est ignoré avec un log, jamais de repli sur « auto »/Wikipédia).
- `DDG_EMPTY_RETRIES=2`, `DDG_RETRY_PAUSE=5` : un passage à 0 résultat est rejoué jusqu'à 2 fois après 5 s. Yahoo, seul moteur qui renvoie des tweets, répond environ 1 fois sur 3 pour une même requête.
- `APIFY_TOKEN` (ou `APIFY_API_TOKEN`) : sans token, les sources Apify sont sautées et c'est écrit dans les logs
- `ENABLED_PLATFORMS=x` : plateformes actives (`x`, `tiktok`, `instagram`)
- `MIN_SCORE=5` : score minimum pour une alerte Telegram (et pour l'AUDITOR)
- `MAX_QUERIES_PER_RUN=6` : requêtes par passage (rotation sur les 24)
- `MAX_COST_PER_RUN=1.0` : plafond de coût LLM par passage, calculé avec les tokens réels et les prix par modèle (`ARCHITECTURE_MULTI_FOURNISSEURS.md`). Un modèle sans prix connu est refusé au démarrage.
- `MAX_ALERT_RETRIES=3` : renvois maximum d'une alerte en échec
- `AUDIT_MIN_SCORE=5`, `AUDIT_MAX_GAP=4` : pas d'alerte Telegram si l'audit est < 5, si l'écart QUALIFIER/AUDITOR est de 4 points ou plus, ou si l'audit a échoué ; l'opportunité est stockée avec le statut **« À vérifier »** (filtre et compteur dans le tableau de bord)

### 3. Dry-run

```bash
python radar.py --dry-run
```

Données de démonstration, **aucun appel d'API** (ni DuckDuckGo, ni LLM, ni Telegram) et base SQLite temporaire : le vrai `leads.db` n'est ni lu ni modifié.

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
python tests/mutation_check.py     # contrôle par mutation (copies temporaires)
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

~~~~

## `ai_qualifier.py`

~~~~python
"""
Qualification IA avec architecture multi-fournisseurs.
Cascade: FILTER (pré-filtrage) → QUALIFIER (qualification) → AUDITOR (second avis).

RÈGLES NLPD:
- N'envoie JAMAIS le pseudo de l'auteur aux fournisseurs
- Seulement le texte du post est transmis
"""
import time
from typing import Optional, Dict, Any
import config
import database
import llm_client

# Client LLM multi-fournisseurs
_llm_client = None

def _get_llm_client():
    """Lazy loading du client LLM."""
    global _llm_client
    if _llm_client is None:
        _llm_client = llm_client.LLMClient()
    return _llm_client


def init_llm_client():
    """Crée le client LLM au démarrage: refuse (UnpricedModelError) un modèle
    sans prix connu avant tout appel. Aucun appel réseau."""
    return _get_llm_client()


def qualify_post(post_text: str, platform: str, niche: str, post_id: str = "") -> Optional[Dict[str, Any]]:
    """
    Qualifie un post avec l'architecture multi-fournisseurs et retourne les données structurées.

    Cascade:
    1. FILTER: Pré-filtrage rapide (Groq) - is_opportunity
    2. QUALIFIER: Qualification complète (Gemini) - JSON complet
    3. AUDITOR: Second avis (DeepSeek) - refait le score si >= MIN_SCORE

    Returns:
        Dict avec les champs de qualification + audit_score/confidence ou None si rejeté
    """
    # Déjà vu (retenu OU rejeté lors d'un passage précédent): ne pas requalifier
    if post_id and (database.is_seen(post_id) or database.opportunity_exists(post_id)):
        print(f"  ⏭️ Ignoré (déjà vu)")
        return None

    def seen(verdict: str, reason: str = ""):
        # Seulement les décisions définitives. Les erreurs (fail closed) ne
        # sont pas marquées: le post sera retraité au prochain passage.
        if post_id:
            database.mark_seen(post_id, verdict, llm_client.short_reason(reason) or None)

    # Pré-filtrage: texte trop court ou vide
    if not post_text or len(post_text.strip()) < 15:
        print(f"  ⏭️ Ignoré (texte trop court)")
        seen("rejected_too_short", "texte trop court")
        return None

    client = _get_llm_client()

    # ÉTAPE 1: FILTER (pré-filtrage rapide)
    try:
        is_opportunity = client.filter(post_text)

        # None = erreur (fail closed), False = rejeté explicitement, True = opportunité
        if is_opportunity is None:
            print(f"  ❌ FILTER échec (erreur)")
            # FAIL CLOSED: erreur = on rejette pour retraiter au prochain passage
            return None
        elif is_opportunity is False:
            reason = llm_client.short_reason(getattr(client, "last_filter_reason", ""))
            print(f"  ❌ Rejeté par FILTER — {reason or 'sans raison donnée'}")
            seen("rejected_filter", reason)
            return None
        # Si True, on continue

    except Exception as e:
        print(f"  ❌ FILTER exception: {str(e)[:80]}")
        # FAIL CLOSED: exception = on rejette pour retraiter au prochain passage
        return None

    # Pause pour rate limiting
    time.sleep(1)

    # ÉTAPE 2: QUALIFIER (qualification complète)
    try:
        result = client.qualify(post_text, platform, niche)

        if not result:
            print(f"  ❌ QUALIFIER échec")
            # FAIL CLOSED: pas de qualification = on rejette pour retraiter au prochain passage
            return None

        # Validation des champs obligatoires
        required_fields = [
            "is_opportunity", "score", "niche", "monetization_type",
            "estimated_value", "summary", "suggested_reply", "dm_closing_script"
        ]

        if not all(field in result for field in required_fields):
            print(f"  ❌ Réponse QUALIFIER incomplète (champs manquants)")
            # FAIL CLOSED: JSON invalide = on rejette pour retraiter au prochain passage
            return None

        reason = llm_client.short_reason(result.get("reason"))

        # Incohérent à chaque essai (non-opportunité notée >= 6): jamais un rejet
        # définitif, stocké « À vérifier » sans alerte (et sans AUDITOR).
        if result.get("inconsistent"):
            result["forced_review"] = llm_client.short_reason(
                f"QUALIFIER incohérent: {result['score']}/10 mais non-opportunité — {reason}")
            seen("review", result["forced_review"])
            return result

        # Filtre strict: rejette si score < 5 ou pas une opportunité
        if not result.get("is_opportunity") or result.get("score", 0) < 5:
            score = result.get("score", 0)
            print(f"  ❌ QUALIFIER: rejeté ({score}/10) — {reason or 'sans raison donnée'}")
            if score >= 6:
                HIGH_SCORE_REJECTS.append({"score": score, "reason": reason})
            seen("rejected_qualifier", reason)
            return None

    except Exception as e:
        print(f"  ❌ QUALIFIER erreur: {str(e)[:80]}")
        # FAIL CLOSED: erreur = on rejette pour retraiter au prochain passage
        return None

    # Pause pour rate limiting
    time.sleep(1)

    # ÉTAPE 3: AUDITOR (second avis si score élevé)
    if result.get("score", 0) >= config.MIN_SCORE:
        try:
            audit_data = client.audit(post_text, platform, niche, result["score"])
            if audit_data:
                result.update(audit_data)
        except Exception as e:
            print(f"  ⚠️ AUDITOR échec: {str(e)[:80]}")
            # Continue sans audit (pas bloquant)
            pass

    seen("qualified")
    return result


# Rejets du QUALIFIER avec un score >= 6 pendant le passage (rapport final)
HIGH_SCORE_REJECTS: list = []


def review_reason(opp: Dict[str, Any]) -> Optional[str]:
    """Raison de garder l'opportunité « À vérifier » au lieu d'alerter, ou None.

    - audit absent ou en échec (confidence 'unknown': audit() renvoie alors le
      score du QUALIFIER, ce n'est pas un second avis) -> à vérifier;
    - audit < config.AUDIT_MIN_SCORE -> à vérifier;
    - écart QUALIFIER/AUDITOR >= config.AUDIT_MAX_GAP -> à vérifier.
    """
    if opp.get("forced_review"):
        return opp["forced_review"]
    audit = opp.get("audit_score")
    if audit is None or opp.get("confidence") in (None, "unknown"):
        return "audit indisponible"
    if audit < config.AUDIT_MIN_SCORE:
        return f"audit {audit}/10 < {config.AUDIT_MIN_SCORE}"
    gap = abs(opp["score"] - audit)
    if gap >= config.AUDIT_MAX_GAP:
        return f"écart QUALIFIER/AUDITOR de {gap} points (>= {config.AUDIT_MAX_GAP})"
    return None


def demo_qualification(post_text: str, niche: str) -> Dict[str, Any]:
    """Qualification factice pour --dry-run: aucun appel à un fournisseur LLM."""
    return {
        "is_opportunity": True,
        "score": 8,
        "niche": niche,
        "monetization_type": "Recommandation d'outil",
        "estimated_value": "[dry-run] Non estimable",
        "summary": f"[dry-run] {post_text[:80]}",
        "suggested_reply": "[dry-run] Réponse simulée, aucun LLM appelé.",
        "dm_closing_script": "[dry-run] Message simulé.",
        "audit_score": 8,          # audit simulé (dry-run): passe le garde-fou
        "confidence": "high",
    }


# Mesures par post du dernier lot (requête d'origine, appels FILTER, coût,
# qualifié), lues par radar.py pour le rapport par requête.
LAST_BATCH_STATS: list = []


def process_posts_batch(posts: list, niche_name: str, dry_run: bool = False) -> list:
    """
    Traite un lot de posts et retourne uniquement les opportunités qualifiées.
    En dry_run, la qualification est simulée sans aucun appel d'API.
    """
    opportunities = []
    LAST_BATCH_STATS.clear()
    client = None if dry_run else _get_llm_client()

    print(f"\n🤖 Qualification IA de {len(posts)} posts pour '{niche_name}'...")

    for idx, post in enumerate(posts, 1):
        filter_before = client.calls_count["filter"] if client else 0
        cost_before = client.total_cost if client else 0.0
        stat = {"query": post.get("query", "?"), "filter": 0, "cost": 0.0, "qualified": False}
        LAST_BATCH_STATS.append(stat)
        try:
            print(f"  [{idx}/{len(posts)}] Analyse en cours...", end="")

            rejects_before = len(HIGH_SCORE_REJECTS)
            if dry_run:
                result = demo_qualification(post["text"], niche_name)
            else:
                result = qualify_post(
                    post_text=post["text"],
                    platform=post["platform"],
                    niche=niche_name,
                    post_id=post.get("id", "")
                )

            if client:
                stat["filter"] = client.calls_count["filter"] - filter_before
                stat["cost"] = client.total_cost - cost_before
            stat["qualified"] = bool(result)
            for reject in HIGH_SCORE_REJECTS[rejects_before:]:
                reject["query"] = stat["query"]

            if result:
                # Fusion des données du post avec la qualification IA
                opportunity = {
                    **post,
                    **result
                }
                opportunities.append(opportunity)

                # Affichage avec audit si disponible
                score_str = f"Score {result['score']}/10"
                if result.get("confidence") and result["confidence"] != "unknown":
                    audit_score = result.get("audit_score", result["score"])
                    score_str += f" (audit: {audit_score}/10, confiance: {result['confidence']})"

                print(f" ✅ {score_str} - Opportunité retenue")
            else:
                print(f" ❌ Rejetée (bruit ou filtré)")

        except Exception as e:
            print(f" ⚠️ Erreur: {str(e)[:80]}")
            continue

    print(f"\n  📊 Résultat: {len(opportunities)}/{len(posts)} opportunités qualifiées")

    if dry_run:
        print("  🧪 Dry-run: 0 appel LLM")
        return opportunities

    # Affichage des stats LLM
    client = _get_llm_client()
    stats = client.get_stats()
    print(f"  💰 Coût total: ${stats['total_cost_usd']:.4f}")
    print(f"  📞 Appels: Filter={stats['calls']['filter']}, Qualifier={stats['calls']['qualifier']}, Auditor={stats['calls']['auditor']}")

    return opportunities


if __name__ == "__main__":
    # Test de qualification avec cascade
    test_post = """
    Zapier is getting way too expensive for our 5-person team.
    Any good alternative to automate our CRM and invoicing workflows?
    """

    print("Test de qualification IA avec cascade multi-fournisseurs...")
    result = qualify_post(test_post, "X", "Demande de recommandation d'outil")

    if result:
        print(f"\n✅ Opportunité détectée!")
        print(f"  Score: {result['score']}/10")
        print(f"  Type: {result['monetization_type']}")
        print(f"  Valeur: {result['estimated_value']}")
        print(f"  Résumé: {result['summary']}")

        if result.get("audit_score"):
            print(f"\n  👁️ AUDIT:")
            print(f"    Score auditor: {result['audit_score']}/10")
            print(f"    Confiance: {result['confidence']}")
            print(f"    Modèle: {result.get('auditor_model', 'N/A')}")
    else:
        print("\n❌ Post rejeté (bruit)")

~~~~

## `config.py`

~~~~python
"""
Configuration centrale : niches, mots-clés et paramètres du radar d'opportunités.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Deux niches, requêtes simples en français et en anglais.
NICHE_NAME = "Demande de recommandation d'outil"
SERVICE_NICHE_NAME = "Demande de prestation"
NICHES = {
    NICHE_NAME: {
        "keywords": [
            "alternative à",
            "alternative to",
            "quel logiciel pour",
            "quel outil pour",
            "best tool for",
            "looking for a tool to",
            "trop cher",
            "too expensive",
        ],
        # Utilisé seulement si Instagram est réactivé (ENABLED_PLATFORMS)
        "instagram_hashtags": ["saastools", "aitools", "productivitytools", "softwarerecommendation"]
    },
    # Prestataires, freelances, dépannages urgents, créations sur mesure
    # (montage vidéo, site web, automatisation IA). Shopify retiré: hors profil.
    SERVICE_NICHE_NAME: {
        "keywords": [
            "cherche un monteur vidéo",
            "looking for a video editor",
            "besoin d'un site web",
            "need a website built",
            "besoin d'aide urgent site",
            "urgent help with my website",
            "cherche un freelance",
            "looking for a freelancer",
            "automatiser avec l'IA",
            "need someone to automate",
            # Profil (voir USER_PROFILE)
            "need help with python script",
            "need a zapier automation",
            "need a scraper",
            "stripe integration help",
            "cherche un développeur python",
            "besoin d'une automatisation",
        ],
        "instagram_hashtags": ["needavideoeditor", "webdesignneeded", "aiautomation"]
    },
}

# Profil du freelance pour qui les brouillons sont écrits. Une demande de
# prestation DANS ce profil -> « Prestation »; monteur vidéo, designer ou
# rédacteur -> « Recommandation d'outil » (on ne propose pas ces services).
USER_PROFILE = ("Python, scraping, automatisations (Zapier, Make, n8n), "
                "intégration Stripe, petits correctifs web")

# API Keys et Tokens
# Optionnel: sans token, les sources Apify sont sautées (X passe par DuckDuckGo).
# Les deux noms sont acceptés.
APIFY_TOKEN = os.getenv("APIFY_TOKEN") or os.getenv("APIFY_API_TOKEN") or ""
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# Configuration
USE_APIFY_X = os.getenv("USE_APIFY_X", "false").lower() == "true"
MIN_SCORE = int(os.getenv("MIN_SCORE") or "5")
MAX_QUERIES_PER_RUN = int(os.getenv("MAX_QUERIES_PER_RUN") or "6")
MIN_APIFY_CREDIT_PCT = float(os.getenv("MIN_APIFY_CREDIT_PCT") or "10")

# Alertes Telegram en échec: nombre maximum de renvois, un par passage
# suivant, après l'envoi initial. Au-delà, l'alerte est abandonnée (logs).
MAX_ALERT_RETRIES = int(os.getenv("MAX_ALERT_RETRIES") or "3")

# Garde-fou de l'AUDITOR: pas d'alerte Telegram si l'audit est < AUDIT_MIN_SCORE,
# si l'écart QUALIFIER/AUDITOR est >= AUDIT_MAX_GAP, ou si l'audit n'a pas pu
# avoir lieu (fail closed). L'opportunité est stockée avec le statut REVIEW_STATUS.
AUDIT_MIN_SCORE = int(os.getenv("AUDIT_MIN_SCORE") or "5")
AUDIT_MAX_GAP = int(os.getenv("AUDIT_MAX_GAP") or "4")
REVIEW_STATUS = "À vérifier"

# Plateformes actives (séparées par des virgules): x, tiktok, instagram.
# Par défaut X uniquement. Le code TikTok/Instagram est conservé: pour le
# réactiver, ENABLED_PLATFORMS=x,tiktok,instagram.
ENABLED_PLATFORMS = {
    p.strip().lower()
    for p in (os.getenv("ENABLED_PLATFORMS") or "x").split(",")
    if p.strip()
}


def platform_enabled(platform: str) -> bool:
    """True si la plateforme (x, tiktok, instagram) est active."""
    return platform.lower() in ENABLED_PLATFORMS

# Apify Actors
APIFY_ACTORS = {
    "tiktok": "clockworks/free-tiktok-scraper",
    "instagram": "apify/instagram-hashtag-scraper",
    "x_twitter": "kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest"
}

# Moteurs web interrogés par ddgs pour la collecte X, un par un et DANS CET
# ORDRE (voir scrapers._ddg_text). Noms valides en ddgs 9.16: yahoo,
# duckduckgo, brave, startpage, mojeek (google, bing et yandex n'existent pas:
# ddgs les ignorait). Diagnostic du 2026-11-23 sur site:x.com: seul yahoo
# renvoie des tweets, environ 1 appel sur 3; les autres restent vides.
DDG_BACKENDS = os.getenv("DDG_BACKENDS") or "yahoo,duckduckgo,brave,startpage,mojeek"
# Passage vide (0 résultat) rejoué jusqu'à DDG_EMPTY_RETRIES fois, après une pause
DDG_EMPTY_RETRIES = int(os.getenv("DDG_EMPTY_RETRIES") or "2")
DDG_RETRY_PAUSE = float(os.getenv("DDG_RETRY_PAUSE") or "5")

# Limites de collecte (pour économiser les crédits Apify)
COLLECTION_LIMITS = {
    "tiktok": 10,  # 10 résultats récents par requête
    "instagram": 15,  # 15 posts par hashtag
    "x_twitter": 20,  # 20 tweets récents
    "duckduckgo": 30  # 30 résultats de recherche par requête
}

# Database
DB_PATH = "leads.db"

~~~~

## `dashboard.py`

~~~~python
"""
Dashboard CRM web local avec Flask.
Interface moderne en mode sombre avec Tailwind CSS.
"""
import math
from urllib.parse import urlsplit

from flask import Flask, render_template_string, request, jsonify
import database

app = Flask(__name__)
# Autoescape: les valeurs ne sont insérées que dans du texte ou des attributs
# HTML entre guillemets doubles, jamais dans du JavaScript (voir data-*).
app.jinja_env.autoescape = True


def safe_url(url) -> str:
    """Seulement http(s) avec un hôte; sinon '#' (bloque javascript:, data:...)."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return "#"
    if parts.scheme.lower() in ("http", "https") and parts.netloc:
        return parts.geturl()
    return "#"


def parse_revenue(value):
    """Revenu valide: nombre fini >= 0 (refuse nan, inf, booléens, texte)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (ValueError, TypeError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def money(value) -> str:
    """Affichage d'un montant: 0.00 pour NULL ou valeur non finie."""
    number = parse_revenue(value)
    return f"{number:.2f}" if number is not None else "0.00"


app.jinja_env.filters["safe_url"] = safe_url
app.jinja_env.filters["money"] = money

# Liste blanche des statuts autorisés (validation)
ALLOWED_STATUSES = ['Nouveau', 'À vérifier', 'Contacté', 'En discussion', 'Gagné', 'Perdu']

# Template HTML avec Tailwind CSS en CDN
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="fr" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>🎯 Radar d'Opportunités CRM</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script>
        tailwind.config = {
            darkMode: 'class',
            theme: {
                extend: {
                    colors: {
                        dark: {
                            bg: '#0f172a',
                            card: '#1e293b',
                            border: '#334155'
                        }
                    }
                }
            }
        }
    </script>
    <style>
        body { background-color: #0f172a; }
        .toast {
            position: fixed;
            top: 20px;
            right: 20px;
            z-index: 9999;
            animation: slideIn 0.3s ease-out;
        }
        @keyframes slideIn {
            from { transform: translateX(100%); opacity: 0; }
            to { transform: translateX(0); opacity: 1; }
        }
    </style>
</head>
<body class="text-gray-100">
    <!-- Header -->
    <header class="bg-dark-card border-b border-dark-border">
        <div class="container mx-auto px-6 py-4">
            <h1 class="text-3xl font-bold">🎯 Radar d'Opportunités CRM</h1>
            <p class="text-gray-400 mt-1">Gestion des opportunités commerciales multi-plateformes</p>
        </div>
    </header>

    <main class="container mx-auto px-6 py-8">
        <!-- KPIs -->
        <div class="grid grid-cols-1 md:grid-cols-6 gap-4 mb-8">
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">Total Opportunités</div>
                <div class="text-3xl font-bold mt-2">{{ stats.total }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">À Contacter</div>
                <div class="text-3xl font-bold mt-2 text-yellow-400">{{ stats.nouveaux }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">À Vérifier</div>
                <div class="text-3xl font-bold mt-2 text-orange-400">{{ stats.a_verifier }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">En Cours</div>
                <div class="text-3xl font-bold mt-2 text-blue-400">{{ stats.en_cours }}</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">Taux Conversion</div>
                <div class="text-3xl font-bold mt-2 text-green-400">{{ stats.taux_conversion }}%</div>
            </div>
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border">
                <div class="text-gray-400 text-sm">Revenu Total</div>
                <div class="text-3xl font-bold mt-2 text-green-500">{{ stats.total_revenue|money }} CHF</div>
            </div>
        </div>

        <!-- Filtres -->
        <div class="bg-dark-card rounded-lg p-6 border border-dark-border mb-6">
            <div class="flex flex-wrap gap-4">
                <select id="filterPlatform" class="bg-dark-bg border border-dark-border rounded px-4 py-2 text-gray-100">
                    <option value="">Toutes les plateformes</option>
                    <option value="TikTok">TikTok</option>
                    <option value="Instagram">Instagram</option>
                    <option value="X">X/Twitter</option>
                </select>
                <select id="filterStatus" class="bg-dark-bg border border-dark-border rounded px-4 py-2 text-gray-100">
                    <option value="">Tous les statuts</option>
                    <option value="Nouveau">Nouveau</option>
                    <option value="À vérifier">À vérifier</option>
                    <option value="Contacté">Contacté</option>
                    <option value="En discussion">En discussion</option>
                    <option value="Gagné">Gagné</option>
                    <option value="Perdu">Perdu</option>
                </select>
                <button onclick="applyFilters()" class="bg-blue-600 hover:bg-blue-700 px-6 py-2 rounded font-medium">
                    Filtrer
                </button>
                <button onclick="location.reload()" class="bg-gray-600 hover:bg-gray-700 px-6 py-2 rounded font-medium">
                    Réinitialiser
                </button>
            </div>
        </div>

        <!-- Liste des opportunités -->
        <div id="opportunities-container" class="space-y-4">
            {% for opp in opportunities %}
            <div class="bg-dark-card rounded-lg p-6 border border-dark-border hover:border-blue-500 transition">
                <div class="flex justify-between items-start mb-4">
                    <div>
                        <div class="flex items-center gap-3 mb-2">
                            <span class="text-2xl font-bold text-yellow-400">⭐ {{ opp.score }}/10</span>
                            {% if opp.audit_score and opp.confidence != 'unknown' %}
                            <span class="px-3 py-1 rounded-full text-sm font-medium
                                {% if opp.confidence == 'high' %}bg-green-900 text-green-200
                                {% else %}bg-yellow-900 text-yellow-200{% endif %}">
                                👁️ Audit: {{ opp.audit_score }}/10
                                {% if opp.confidence == 'high' %}🟢{% else %}🟡{% endif %}
                            </span>
                            {% endif %}
                            {% if opp.status == 'À vérifier' and opp.review_reason %}
                            <span class="px-3 py-1 rounded-full text-sm font-medium bg-orange-900 text-orange-200">
                                🔎 {{ opp.review_reason }}
                            </span>
                            {% endif %}
                            <span class="px-3 py-1 rounded-full text-sm font-medium
                                {% if opp.platform == 'TikTok' %}bg-pink-900 text-pink-200
                                {% elif opp.platform == 'Instagram' %}bg-purple-900 text-purple-200
                                {% else %}bg-blue-900 text-blue-200{% endif %}">
                                {{ opp.platform }}
                            </span>
                            <span class="px-3 py-1 rounded-full text-sm bg-gray-700 text-gray-200">
                                {{ opp.niche }}
                            </span>
                        </div>
                        <h3 class="text-xl font-semibold mb-2">{{ opp.summary }}</h3>
                        <p class="text-gray-400 text-sm mb-2">
                            💰 {{ opp.monetization_type }} • {{ opp.estimated_value }}
                        </p>
                    </div>
                </div>

                <div class="bg-dark-bg rounded p-4 mb-4">
                    <p class="text-gray-300 text-sm">{{ opp.original_text[:300] }}{% if opp.original_text|length > 300 %}...{% endif %}</p>
                </div>

                <div class="grid grid-cols-1 md:grid-cols-3 gap-3 mb-4">
                    <a href="{{ opp.url|safe_url }}" target="_blank" rel="noopener noreferrer"
                       class="bg-blue-600 hover:bg-blue-700 px-4 py-2 rounded font-medium text-center">
                        1. 🔗 Ouvrir le post
                    </a>
                    <button type="button" class="js-copy bg-green-600 hover:bg-green-700 px-4 py-2 rounded font-medium"
                            data-kind="reply" data-text="{{ opp.suggested_reply }}">
                        2. 📝 Copier Réponse
                    </button>
                    <button type="button" class="js-copy bg-purple-600 hover:bg-purple-700 px-4 py-2 rounded font-medium"
                            data-kind="dm" data-text="{{ opp.dm_closing_script }}">
                        3. 💬 Copier Script DM
                    </button>
                </div>

                <div class="flex gap-4 items-center">
                    <select class="js-status bg-dark-bg border border-dark-border rounded px-4 py-2 text-gray-100"
                            data-id="{{ opp.id }}">
                        <option value="Nouveau" {% if opp.status == 'Nouveau' %}selected{% endif %}>🆕 Nouveau</option>
                        <option value="À vérifier" {% if opp.status == 'À vérifier' %}selected{% endif %}>🔎 À vérifier</option>
                        <option value="Contacté" {% if opp.status == 'Contacté' %}selected{% endif %}>📧 Contacté</option>
                        <option value="En discussion" {% if opp.status == 'En discussion' %}selected{% endif %}>💬 En discussion</option>
                        <option value="Gagné" {% if opp.status == 'Gagné' %}selected{% endif %}>✅ Gagné</option>
                        <option value="Perdu" {% if opp.status == 'Perdu' %}selected{% endif %}>❌ Perdu</option>
                    </select>

                    <div class="flex items-center gap-2">
                        <label class="text-gray-400 text-sm">Revenu:</label>
                        <input type="number" min="0" step="0.01"
                               value="{{ opp.revenue|money }}"
                               data-id="{{ opp.id }}"
                               class="js-revenue bg-dark-bg border border-dark-border rounded px-3 py-2 w-32 text-gray-100"
                               placeholder="0.00">
                        <span class="text-gray-400 text-sm">CHF</span>
                    </div>
                </div>
            </div>
            {% endfor %}

            {% if not opportunities %}
            <div class="text-center py-12 text-gray-400">
                <p class="text-xl">Aucune opportunité trouvée</p>
                <p class="mt-2">Lancez le radar pour collecter des opportunités</p>
            </div>
            {% endif %}
        </div>
    </main>

    <script>
        // Aucune donnée n'est insérée dans le JavaScript: elle est lue dans
        // les attributs data-* (échappés par Jinja) via dataset.
        document.addEventListener('click', (event) => {
            const button = event.target.closest('.js-copy');
            if (button) copyToClipboard(button.dataset.kind, button.dataset.text);
        });
        document.querySelectorAll('.js-status').forEach((el) => {
            el.addEventListener('change', () => updateStatus(el.dataset.id, el.value));
        });
        document.querySelectorAll('.js-revenue').forEach((el) => {
            el.addEventListener('change', () => updateRevenue(el.dataset.id, el.value));
        });

        function copyToClipboard(type, text) {
            navigator.clipboard.writeText(text).then(() => {
                showToast(`${type === 'reply' ? 'Réponse' : 'Script DM'} copié !`, 'success');
            }).catch(err => {
                showToast('Erreur de copie', 'error');
            });
        }

        function showToast(message, type) {
            const toast = document.createElement('div');
            toast.className = `toast px-6 py-3 rounded-lg shadow-lg ${type === 'success' ? 'bg-green-600' : 'bg-red-600'} text-white`;
            toast.textContent = message;
            document.body.appendChild(toast);
            setTimeout(() => toast.remove(), 3000);
        }

        async function updateStatus(oppId, status) {
            try {
                const response = await fetch(`/api/opportunity/${oppId}/status`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({status})
                });
                if (response.ok) {
                    showToast('Statut mis à jour', 'success');
                    setTimeout(() => location.reload(), 1000);
                }
            } catch (err) {
                showToast('Erreur de mise à jour', 'error');
            }
        }

        async function updateRevenue(oppId, revenue) {
            try {
                const response = await fetch(`/api/opportunity/${oppId}/revenue`, {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({revenue: revenue})
                });
                if (response.ok) {
                    showToast('Revenu mis à jour', 'success');
                    setTimeout(() => location.reload(), 1000);
                } else {
                    showToast('Revenu invalide (nombre positif attendu)', 'error');
                }
            } catch (err) {
                showToast('Erreur de mise à jour', 'error');
            }
        }

        function applyFilters() {
            const platform = document.getElementById('filterPlatform').value;
            const status = document.getElementById('filterStatus').value;
            const params = new URLSearchParams();
            if (platform) params.set('platform', platform);
            if (status) params.set('status', status);
            window.location.search = params.toString();
        }
    </script>
</body>
</html>
"""


@app.route('/')
def index():
    """Page principale du dashboard."""
    # Récupération des filtres
    platform = request.args.get('platform', None)
    status = request.args.get('status', None)

    # Chargement des données
    opportunities = database.get_all_opportunities(platform=platform, status=status)
    stats = database.get_stats()

    return render_template_string(
        HTML_TEMPLATE,
        opportunities=opportunities,
        stats=stats
    )


@app.route('/api/opportunity/<int:opp_id>/status', methods=['POST'])
def update_status(opp_id):
    """API pour mettre à jour le statut d'une opportunité."""
    data = request.get_json(silent=True)
    new_status = data.get('status') if isinstance(data, dict) else None

    # Validation: statut obligatoire et dans la liste blanche
    if not new_status:
        return jsonify({'error': 'Status manquant'}), 400

    if new_status not in ALLOWED_STATUSES:
        return jsonify({'error': f'Statut invalide. Autorisés: {ALLOWED_STATUSES}'}), 400

    try:
        database.update_opportunity_status(opp_id, new_status)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)[:100]}), 500


@app.route('/api/opportunity/<int:opp_id>/revenue', methods=['POST'])
def update_revenue(opp_id):
    """API pour mettre à jour le revenu d'une opportunité."""
    data = request.get_json(silent=True)
    revenue = data.get('revenue') if isinstance(data, dict) else None

    # Validation: nombre fini >= 0 (float('nan') et float('inf') passaient)
    revenue_float = parse_revenue(revenue)
    if revenue_float is None:
        return jsonify({'error': 'Revenu invalide (nombre fini, positif ou nul)'}), 400

    try:
        database.update_opportunity_revenue(opp_id, revenue_float)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)[:100]}), 500


def main():
    """Lance le serveur Flask."""
    print("""
╔══════════════════════════════════════════════════════╗
║  🎯 DASHBOARD CRM - Radar d'Opportunités           ║
╚══════════════════════════════════════════════════════╝

✨ Serveur démarré sur: http://127.0.0.1:5000
👉 Ouvrez ce lien dans votre navigateur

Appuyez sur Ctrl+C pour arrêter
""")
    app.run(host='127.0.0.1', port=5000, debug=False)


if __name__ == '__main__':
    main()

~~~~

## `database.py`

~~~~python
"""
Gestion de la base de données SQLite thread-safe avec WAL mode.
"""
import math
import sqlite3
import threading
from datetime import datetime
from typing import Optional, List, Dict, Any
from contextlib import contextmanager
import config

# Thread-local storage pour les connexions
_thread_local = threading.local()


def close_connection():
    """Ferme la connexion du thread courant (elle sera rouverte à la demande)."""
    conn = getattr(_thread_local, "connection", None)
    if conn is not None:
        conn.close()
        del _thread_local.connection
    _thread_local.path = None


def _get_connection():
    """Obtient une connexion thread-safe à la base de données.

    Si config.DB_PATH a changé (dry-run, tests), l'ancienne connexion est
    fermée et une nouvelle est ouverte sur le bon fichier."""
    if getattr(_thread_local, "path", None) != config.DB_PATH:
        close_connection()
    if not hasattr(_thread_local, "connection"):
        _thread_local.path = config.DB_PATH
        _thread_local.connection = sqlite3.connect(
            config.DB_PATH,
            check_same_thread=False,
            timeout=30.0
        )
        _thread_local.connection.row_factory = sqlite3.Row
        # Activer WAL mode pour de meilleures performances en lecture/écriture concurrente
        _thread_local.connection.execute("PRAGMA journal_mode=WAL")
        _thread_local.connection.execute("PRAGMA synchronous=NORMAL")
    return _thread_local.connection


@contextmanager
def get_db():
    """Context manager pour obtenir une connexion à la base de données."""
    conn = _get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_database():
    """Initialise la base de données avec le schéma des opportunités."""
    with get_db() as conn:
        # Table des opportunités
        conn.execute("""
            CREATE TABLE IF NOT EXISTS opportunities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT UNIQUE NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                platform TEXT NOT NULL,
                niche TEXT NOT NULL,
                score INTEGER NOT NULL,
                monetization_type TEXT NOT NULL,
                estimated_value TEXT NOT NULL,
                original_text TEXT NOT NULL,
                summary TEXT NOT NULL,
                suggested_reply TEXT NOT NULL,
                dm_closing_script TEXT NOT NULL,
                url TEXT NOT NULL,
                status TEXT DEFAULT 'Nouveau',
                revenue REAL DEFAULT 0.0,
                notified INTEGER DEFAULT 0,
                notify_attempts INTEGER DEFAULT 0,
                audit_score INTEGER,
                confidence TEXT,
                auditor_model TEXT
            )
        """)

        # Migration: ajouter les colonnes audit si elles n'existent pas
        # (pour les bases existantes créées avant l'ajout de ces champs)
        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN audit_score INTEGER")
        except sqlite3.OperationalError:
            pass  # La colonne existe déjà

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN confidence TEXT")
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN auditor_model TEXT")
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN notify_attempts INTEGER DEFAULT 0")
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN review_reason TEXT")
        except sqlite3.OperationalError:
            pass

        # Table d'état pour la rotation des requêtes
        conn.execute("""
            CREATE TABLE IF NOT EXISTS state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Posts déjà vus, y compris ceux rejetés (évite de les requalifier).
        # Identifiant, verdict et raison courte (120 caractères, sans pseudo ni
        # lien): pas de texte ni d'auteur (NLPD).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS seen_posts (
                external_id TEXT PRIMARY KEY,
                verdict TEXT NOT NULL,
                first_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
                reason TEXT
            )
        """)
        try:
            conn.execute("ALTER TABLE seen_posts ADD COLUMN reason TEXT")
        except sqlite3.OperationalError:
            pass

        # Index pour les requêtes fréquentes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_external_id ON opportunities(external_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_platform ON opportunities(platform)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON opportunities(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_score ON opportunities(score DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_notified ON opportunities(notified)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON opportunities(created_at)")

        # Purge automatique des opportunités anciennes (NLPD compliance)
        purge_old_opportunities(conn)

        conn.commit()
        print("✅ Base de données initialisée avec succès")


def opportunity_exists(external_id: str) -> bool:
    """Vérifie si une opportunité existe déjà (déduplication)."""
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT 1 FROM opportunities WHERE external_id = ? LIMIT 1",
            (external_id,)
        )
        return cursor.fetchone() is not None


def is_seen(external_id: str) -> bool:
    """True si le post a déjà été traité (retenu ou rejeté)."""
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT 1 FROM seen_posts WHERE external_id = ? LIMIT 1",
            (external_id,)
        )
        return cursor.fetchone() is not None


def mark_seen(external_id: str, verdict: str, reason: Optional[str] = None):
    """Enregistre un post comme vu avec son verdict et une raison courte
    (120 caractères, sans pseudo ni lien). Le premier verdict reste."""
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO seen_posts (external_id, verdict, reason) VALUES (?, ?, ?)",
            (external_id, verdict, reason)
        )


def insert_opportunity(
    external_id: str,
    platform: str,
    niche: str,
    score: int,
    monetization_type: str,
    estimated_value: str,
    original_text: str,
    summary: str,
    suggested_reply: str,
    dm_closing_script: str,
    url: str,
    audit_score: Optional[int] = None,
    confidence: Optional[str] = None,
    auditor_model: Optional[str] = None,
    status: str = "Nouveau",
    review_reason: Optional[str] = None
) -> Optional[int]:
    """Insère une nouvelle opportunité si elle n'existe pas déjà."""
    if opportunity_exists(external_id):
        return None

    with get_db() as conn:
        cursor = conn.execute("""
            INSERT INTO opportunities (
                external_id, platform, niche, score, monetization_type,
                estimated_value, original_text, summary, suggested_reply,
                dm_closing_script, url, audit_score, confidence, auditor_model, status, review_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            external_id, platform, niche, score, monetization_type,
            estimated_value, original_text, summary, suggested_reply,
            dm_closing_script, url, audit_score, confidence, auditor_model, status, review_reason
        ))
        conn.commit()
        return cursor.lastrowid


def get_unnotified_opportunities(min_score: int) -> List[Dict[str, Any]]:
    """Récupère les opportunités non notifiées avec un score >= min_score."""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT * FROM opportunities
            WHERE notified = 0 AND score >= ?
            ORDER BY score DESC, created_at DESC
        """, (min_score,))
        return [dict(row) for row in cursor.fetchall()]


def mark_as_notified(opportunity_id: int):
    """Marque une opportunité comme notifiée."""
    with get_db() as conn:
        conn.execute(
            "UPDATE opportunities SET notified = 1 WHERE id = ?",
            (opportunity_id,)
        )
        conn.commit()


# notified: 0 = à envoyer / en échec, 1 = envoyée (Telegram OK), -1 = abandonnée
def record_alert_attempt(opportunity_id: int, sent: bool) -> int:
    """Compte une tentative d'envoi; marque envoyée si Telegram a répondu OK.
    Retourne le nombre total de tentatives."""
    with get_db() as conn:
        conn.execute("""
            UPDATE opportunities
            SET notify_attempts = COALESCE(notify_attempts, 0) + 1,
                notified = CASE WHEN ? THEN 1 ELSE notified END
            WHERE id = ?
        """, (1 if sent else 0, opportunity_id))
        row = conn.execute(
            "SELECT notify_attempts FROM opportunities WHERE id = ?", (opportunity_id,)
        ).fetchone()
        return row["notify_attempts"] if row else 0


def get_alerts_to_retry(min_score: int, max_retries: int) -> List[Dict[str, Any]]:
    """Alertes déjà tentées au moins une fois, non envoyées, avec des renvois restants."""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT * FROM opportunities
            WHERE notified = 0 AND score >= ?
              AND notify_attempts >= 1 AND notify_attempts <= ?
              AND status != 'À vérifier'
            ORDER BY created_at, id
        """, (min_score, max_retries))
        return [dict(row) for row in cursor.fetchall()]


def mark_alert_abandoned(opportunity_id: int):
    """Plus aucun renvoi pour cette alerte."""
    with get_db() as conn:
        conn.execute("UPDATE opportunities SET notified = -1 WHERE id = ?", (opportunity_id,))


def get_all_opportunities(
    platform: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 100
) -> List[Dict[str, Any]]:
    """Récupère toutes les opportunités avec filtres optionnels."""
    query = "SELECT * FROM opportunities WHERE 1=1"
    params = []

    if platform:
        query += " AND platform = ?"
        params.append(platform)

    if status:
        query += " AND status = ?"
        params.append(status)

    query += " ORDER BY score DESC, created_at DESC LIMIT ?"
    params.append(limit)

    with get_db() as conn:
        cursor = conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def update_opportunity_status(opportunity_id: int, status: str):
    """Met à jour le statut d'une opportunité."""
    with get_db() as conn:
        conn.execute(
            "UPDATE opportunities SET status = ? WHERE id = ?",
            (status, opportunity_id)
        )
        conn.commit()


def update_opportunity_revenue(opportunity_id: int, revenue: float):
    """Met à jour le revenu généré par une opportunité (nombre fini >= 0)."""
    if isinstance(revenue, bool) or not isinstance(revenue, (int, float)) \
            or not math.isfinite(revenue) or revenue < 0:
        raise ValueError(f"Revenu invalide: {revenue!r}")
    with get_db() as conn:
        conn.execute(
            "UPDATE opportunities SET revenue = ? WHERE id = ?",
            (revenue, opportunity_id)
        )
        conn.commit()


def get_stats() -> Dict[str, Any]:
    """Calcule les statistiques globales."""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT
                COUNT(*) as total,
                COUNT(CASE WHEN status = 'Nouveau' THEN 1 END) as nouveaux,
                COUNT(CASE WHEN status = 'À vérifier' THEN 1 END) as a_verifier,
                COUNT(CASE WHEN status IN ('Contacté', 'En discussion') THEN 1 END) as en_cours,
                COUNT(CASE WHEN status = 'Gagné' THEN 1 END) as gagnes,
                COUNT(CASE WHEN status = 'Perdu' THEN 1 END) as perdus,
                COALESCE(SUM(CASE WHEN revenue >= 0 AND revenue < 1e300
                                  THEN revenue END), 0) as total_revenue
            FROM opportunities
        """)
        row = cursor.fetchone()

        total = row["total"]
        gagnes = row["gagnes"]
        taux_conversion = (gagnes / total * 100) if total > 0 else 0

        return {
            "total": total,
            "nouveaux": row["nouveaux"],
            "a_verifier": row["a_verifier"],
            "en_cours": row["en_cours"],
            "gagnes": gagnes,
            "perdus": row["perdus"],
            "taux_conversion": round(taux_conversion, 1),
            "total_revenue": round(row["total_revenue"], 2)
        }


def purge_old_opportunities(conn=None):
    """Purge les opportunités 'Nouveau', 'À vérifier' et 'Perdu' de plus de 90 jours (NLPD)."""
    if conn is None:
        with get_db() as conn:
            return purge_old_opportunities(conn)

    cursor = conn.execute("""
        DELETE FROM opportunities
        WHERE status IN ('Nouveau', 'À vérifier', 'Perdu')
        AND created_at < datetime('now', '-90 days')
    """)
    deleted = cursor.rowcount
    if deleted > 0:
        print(f"🗑️ Purge automatique: {deleted} opportunité(s) supprimée(s) (>90 jours)")
    conn.execute("DELETE FROM seen_posts WHERE first_seen < datetime('now', '-90 days')")
    return deleted


def get_state(key: str, default: str = "0") -> str:
    """Récupère une valeur d'état."""
    with get_db() as conn:
        cursor = conn.execute("SELECT value FROM state WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row["value"] if row else default


def set_state(key: str, value: str):
    """Définit une valeur d'état."""
    with get_db() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO state (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
        """, (key, value))
        conn.commit()


def make_external_id(platform: str, native_id: str) -> str:
    """Crée un external_id préfixé par la plateforme."""
    return f"{platform.lower()}:{native_id}"


if __name__ == "__main__":
    # Test de la base de données
    init_database()
    print("Test d'insertion...")

    test_id = insert_opportunity(
        external_id=make_external_id("tiktok", "test_123"),
        platform="TikTok",
        niche="Test",
        score=8,
        monetization_type="Prestation",
        estimated_value="500$",
        original_text="Test post",
        summary="Test résumé",
        suggested_reply="Test réponse",
        dm_closing_script="Test DM",
        url="https://example.com"
    )

    if test_id:
        print(f"✅ Opportunité de test insérée (ID: {test_id})")
        stats = get_stats()
        print(f"✅ Stats: {stats}")
    else:
        print("⚠️ L'opportunité existe déjà (normal si re-exécuté)")

~~~~

## `encrypt_db.py`

~~~~python
"""
Script de chiffrement/déchiffrement de leads.db pour GitHub Actions.
Utilise Fernet (cryptographie symétrique) avec une clé stockée en secret GitHub.
"""
import sys
import base64
from cryptography.fernet import Fernet
from pathlib import Path


def encrypt_database(db_path: str, key: str, output_path: str):
    """Chiffre la base de données avec la clé fournie."""
    # Convertir la clé en bytes Fernet
    fernet = Fernet(key.encode())

    # Lire le fichier DB
    with open(db_path, 'rb') as f:
        data = f.read()

    # Chiffrer
    encrypted = fernet.encrypt(data)

    # Écrire le fichier chiffré
    with open(output_path, 'wb') as f:
        f.write(encrypted)

    print(f"✅ Base de données chiffrée: {db_path} → {output_path}")
    print(f"   Taille originale: {len(data)} bytes")
    print(f"   Taille chiffrée: {len(encrypted)} bytes")


def decrypt_database(encrypted_path: str, key: str, output_path: str):
    """Déchiffre la base de données avec la clé fournie."""
    # Convertir la clé en bytes Fernet
    fernet = Fernet(key.encode())

    # Lire le fichier chiffré
    with open(encrypted_path, 'rb') as f:
        encrypted = f.read()

    # Déchiffrer
    decrypted = fernet.decrypt(encrypted)

    # Écrire le fichier déchiffré
    with open(output_path, 'wb') as f:
        f.write(decrypted)

    print(f"✅ Base de données déchiffrée: {encrypted_path} → {output_path}")
    print(f"   Taille: {len(decrypted)} bytes")


def generate_key():
    """Génère une nouvelle clé Fernet."""
    key = Fernet.generate_key()
    print(f"🔑 Clé générée (à stocker dans GitHub Secret DB_ENCRYPTION_KEY):")
    print(key.decode())
    return key.decode()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python encrypt_db.py generate                    # Génère une clé")
        print("  python encrypt_db.py encrypt <key>               # Chiffre leads.db")
        print("  python encrypt_db.py decrypt <key>               # Déchiffre leads.db.encrypted")
        sys.exit(1)

    command = sys.argv[1]

    if command == "generate":
        generate_key()

    elif command == "encrypt":
        if len(sys.argv) < 3:
            print("❌ Erreur: clé manquante")
            sys.exit(1)

        key = sys.argv[2]
        db_path = "leads.db"
        output_path = "leads.db.encrypted"

        if not Path(db_path).exists():
            print(f"❌ Erreur: {db_path} n'existe pas")
            sys.exit(1)

        encrypt_database(db_path, key, output_path)

    elif command == "decrypt":
        if len(sys.argv) < 3:
            print("❌ Erreur: clé manquante")
            sys.exit(1)

        key = sys.argv[2]
        encrypted_path = "leads.db.encrypted"
        output_path = "leads.db"

        if not Path(encrypted_path).exists():
            print(f"❌ Erreur: {encrypted_path} n'existe pas")
            sys.exit(1)

        decrypt_database(encrypted_path, key, output_path)

    else:
        print(f"❌ Commande inconnue: {command}")
        sys.exit(1)

~~~~

## `llm_client.py`

~~~~python
"""
Client LLM multi-fournisseurs pour le Radar d'Opportunités.
Architecture en cascade : FILTER → QUALIFIER → AUDITOR.

RÈGLES NLPD:
- N'envoie JAMAIS le pseudo de l'auteur aux fournisseurs
- Seulement le texte du post est transmis
"""
import os
import re
import time
from typing import Dict, Any, Optional, List, Literal
from dataclasses import dataclass
import requests
from google import genai
from google.genai import types as genai_types
from google.genai import errors as genai_errors
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

import config


# Modèles par défaut quand <ROLE>_PROVIDERS est absent ou vide
DEFAULT_PROVIDERS = {
    "FILTER": "groq:openai/gpt-oss-20b",
    "QUALIFIER": "gemini:gemini-2.5-flash",
    "AUDITOR": "groq:qwen/qwen3.8-27b",
}


# Prix en $ par million de tokens: (entrée, sortie). Relevés le 2026-11-23.
# Gemini est compté à son prix payant même sur l'offre gratuite (prudence).
# Un modèle absent de cette table est refusé au démarrage (fail closed):
# il ne doit jamais être compté à 0.
MODEL_PRICES_PER_M = {
    ("groq", "openai/gpt-oss-20b"): (0.075, 0.30),
    ("groq", "openai/gpt-oss-120b"): (0.15, 0.60),
    ("groq", "qwen/qwen3.8-27b"): (0.80, 4.00),
    ("gemini", "gemini-2.5-flash"): (0.30, 2.50),
}

PROVIDER_ENDPOINTS = {
    "groq": ("GROQ_API_KEY", "https://api.groq.com/openai/v1"),
    "deepseek": ("DEEPSEEK_API_KEY", "https://api.deepseek.com/v1"),
    "gemini": ("GEMINI_API_KEY", ""),  # SDK google-genai
}


class UnpricedModelError(RuntimeError):
    """Modèle ou fournisseur sans prix connu: le radar refuse de démarrer."""


def call_cost(provider: "ProviderConfig", input_tokens: int, output_tokens: int) -> float:
    """Coût en $ d'un appel, à partir des tokens réels."""
    return (input_tokens * provider.input_price_per_m
            + output_tokens * provider.output_price_per_m) / 1_000_000


def openai_usage_tokens(usage: Optional[Dict[str, Any]], prompt: str, content: str):
    """(entrée, sortie) depuis l'usage OpenAI-compatible (Groq, DeepSeek).
    Chez Groq, completion_tokens inclut déjà les tokens de raisonnement
    (completion_tokens_details.reasoning_tokens en est un sous-ensemble).
    Si un fournisseur les comptait à part, total - prompt les rattrape.
    Sans usage, estimation prudente (1 token pour 3 caractères), jamais 0."""
    usage = usage or {}
    prompt_tokens = usage.get("prompt_tokens")
    completion_tokens = usage.get("completion_tokens")
    if prompt_tokens is None or completion_tokens is None:
        return len(prompt) // 3 + 1, len(content) // 3 + 1
    total = usage.get("total_tokens") or 0
    return prompt_tokens, max(completion_tokens, total - prompt_tokens)


def gemini_usage_tokens(usage: Any, prompt: str, content: str):
    """(entrée, sortie) depuis usage_metadata Gemini. Les tokens de réflexion
    (thoughts_token_count) sont facturés comme de la sortie."""
    prompt_tokens = getattr(usage, "prompt_token_count", None) if usage else None
    if prompt_tokens is None:
        return len(prompt) // 3 + 1, len(content) // 3 + 1
    output = (getattr(usage, "candidates_token_count", None) or 0) \
        + (getattr(usage, "thoughts_token_count", None) or 0)
    return prompt_tokens, output


FILTER_SYSTEM = ("Tu détectes deux types de demandes: une recommandation d'outil ou de logiciel, "
                 "ou la recherche d'un prestataire, d'un freelance, d'un dépannage urgent ou d'une "
                 "création sur mesure (script Python, scraper, automatisation Zapier/Make/n8n ou IA, "
                 "intégration Stripe, correctif ou création de site, montage vidéo, design, "
                 "rédaction). "
                 "Autopromotion (l'auteur propose ses propres services ou son produit), annonce de produit, "
                 "offre d'emploi salarié classique (CDI, stage) ou blague = 'non'. "
                 "Réponds par 'oui' ou 'non', suivi d'un tiret et d'une raison courte.")
FILTER_QUESTION = ("L'auteur de ce post demande-t-il une recommandation d'outil ou de logiciel "
                   "(alternative, outil pour une tâche, outil actuel trop cher), ou cherche-t-il "
                   "un prestataire, un freelance, un dépannage urgent ou une création sur mesure "
                   "(script Python, scraper, automatisation, Stripe, site web, montage vidéo, "
                   "design, rédaction) ?")


_YES_NO_RE = re.compile(r"^[\W_]*(oui|yes|non|no)\b", re.IGNORECASE)


def parse_yes_no(content: Optional[str]) -> Optional[bool]:
    """« oui »/« yes » -> True, « non »/« no » -> False. Réponse vide, illisible
    ou autre chose -> None (erreur: le post sera retraité, pas marqué vu)."""
    match = _YES_NO_RE.match((content or "").strip())
    if not match:
        return None
    return match.group(1).lower() in ("oui", "yes")


REASON_MAX = 120
_LINK_RE = re.compile(
    r"https?://\S+|www\.\S+|\b[\w.-]+\.(?:com|net|org|io|ai|co|app|me|ly|fr|ch|so|dev)(?:/\S*)?",
    re.IGNORECASE,
)
_HANDLE_RE = re.compile(r"@\w{1,30}")


def sanitize_for_display(text: str) -> str:
    """Retire liens et pseudos (@...) d'un texte affiché ou stocké."""
    text = _LINK_RE.sub("[lien]", text or "")
    text = _HANDLE_RE.sub("@…", text)
    return " ".join(text.split())


def short_reason(text: Optional[str]) -> str:
    """Raison courte d'un verdict: sans pseudo ni lien, 120 caractères maximum."""
    return sanitize_for_display(text or "")[:REASON_MAX]


def filter_reason(content: Optional[str]) -> str:
    """Raison qui suit le oui/non du FILTER (« non — autopromotion » -> « autopromotion »)."""
    match = _YES_NO_RE.match((content or "").strip())
    rest = (content or "").strip()[match.end():] if match else ""
    return short_reason(rest.lstrip(" \t-—–:,.;"))


def filter_messages(post_text: str) -> List[Dict[str, str]]:
    """Messages exacts du FILTER (partagés avec le mode --explain)."""
    prompt = f"""{FILTER_QUESTION}

POST:
{post_text}

Réponds par 'oui' ou 'non', puis « — » et une raison de 15 mots maximum, en français, sans pseudo ni lien."""
    return [
        {"role": "system", "content": FILTER_SYSTEM},
        {"role": "user", "content": prompt},
    ]


# Contrôle d'honnêteté des brouillons (suggested_reply et dm_closing_script):
# aucune expérience, équipe ou agence inventée.
BANNED_DRAFT_PHRASES = ("years of experience", "années d'expérience", "notre équipe",
                        "our team", "agence")
# Route « Recommandation d'outil »: on recommande, on n'offre pas ses services.
SERVICE_OFFER_PHRASES = ("i can help", "i can do", "i'd be happy to", "hire me", "dm me",
                         "je peux vous aider", "je peux le faire", "je peux m'en charger",
                         "contactez-moi", "écrivez-moi")


def draft_problem(monetization_type: str, *drafts: str) -> Optional[str]:
    """Raison de refuser des brouillons, ou None s'ils sont acceptables."""
    text = " ".join(drafts).lower().replace("\u2019", "'")
    for phrase in BANNED_DRAFT_PHRASES:
        if phrase in text:
            return f"brouillon refusé: contient « {phrase} » (expérience, équipe ou agence inventée)"
    if monetization_type == "Recommandation d'outil":
        for phrase in SERVICE_OFFER_PHRASES:
            if phrase in text:
                return f"brouillon refusé: offre de service « {phrase} » dans une recommandation d'outil"
    return None


def qualifier_system_prompt() -> str:
    """Prompt système du QUALIFIER: profil, deux routes, règles d'honnêteté."""
    return f"""Tu repères sur X des demandes et tu écris des brouillons de réponse pour un freelance
qui travaille SEUL et cherche son premier client (objectif « premier dollar »).
SON PROFIL, et rien d'autre: {config.USER_PROFILE}.

ROUTE « Prestation »: l'auteur cherche quelqu'un pour un travail DANS CE PROFIL.
- Script Python, scraper ou extraction de données, automatisation Zapier, Make ou n8n
  (ou automatisation IA simple), intégration ou bug Stripe, petit correctif sur un site
  (bug, formulaire, affichage, dépannage urgent)
Réponse: proposer son aide sur CE besoin précis (ce qu'il ferait et comment), sans rien inventer.

ROUTE « Recommandation d'outil »:
- L'auteur cherche un outil ou un logiciel (alternative à un outil, outil pour une tâche,
  outil actuel trop cher).
- OU l'auteur cherche un monteur vidéo, un designer ou un rédacteur: ce n'est PAS le profil.
  Recommander 1 ou 2 outils qui font le travail, avec une raison concrète liée au besoin
  (vidéo: Submagic, OpusClip, Descript, CapCut; design: Canva; rédaction: un assistant
  d'écriture IA), SANS offrir ses services.
- Autre demande hors profil (boutique Shopify complète, site ou application sur mesure...):
  « Recommandation d'outil » seulement si un outil répond vraiment au besoin, sinon
  is_opportunity=false.

HONNÊTETÉ (règle absolue, sinon le brouillon est refusé):
- Jamais d'expérience, d'années d'expérience, de clients, de références, de portfolio,
  d'équipe ou d'agence inventés. Il écrit à la première personne du singulier.
- N'écris jamais: "years of experience", "années d'expérience", "notre équipe", "our team",
  "agence".
- Route « Recommandation d'outil »: aucune offre de service ("I can help", "DM me",
  "je peux vous aider", "contactez-moi"...).

CE QUI N'EST PAS UNE OPPORTUNITÉ (rejeter):
- Autopromotion: l'auteur propose ses propres services ou son produit ("I'm a freelance editor, DM me", "we built an alternative to...")
- Listes ou articles "top 10 tools", contenu marketing
- Offres d'emploi salarié classiques (CDI, stage, temps plein)
- Blagues, mèmes, discussions générales sans demande
- "trop cher" / "too expensive" qui ne concerne ni un outil ni une prestation

SCORING (1-10):
- 9-10: demande explicite, besoin précis (tâche, contraintes, budget, délai ou outil actuel nommé), contexte pro
- 7-8: demande claire mais contexte partiel
- 5-6: demande réelle mais vague
- 1-4: pas une vraie demande
- COHÉRENCE OBLIGATOIRE: is_opportunity=false => score de 1 à 4. Une demande hors profil sans
  outil adapté est une non-opportunité notée 1 à 4, même si la demande est claire.

ESTIMATION DE VALEUR:
- Recommandation d'outil: commission plausible si l'outil est adopté (ex: "20-60$ de commission")
- Prestation: fourchette de prix réaliste pour un débutant (script ou scraper 50-300$, automatisation 100-500$, intégration Stripe 100-400$, petit correctif 30-150$)
- ou "Non estimable"

RÉPONSE JSON (schéma imposé, tous les champs obligatoires):
- is_opportunity: booléen
- score: entier de 1 à 10 (1 à 4 si is_opportunity=false)
- niche: "Demande de recommandation d'outil" ou "Demande de prestation"
- monetization_type: exactement "Recommandation d'outil" ou "Prestation"
- estimated_value: texte
- summary: 1 phrase en français, factuelle: ce qui est cherché et pour quoi
- suggested_reply: réponse publique dans la langue du post, 2-3 lignes, SANS lien. Outil: 1 ou 2 outils avec la raison concrète. Prestation: offre d'aide précise sur le besoin exprimé, sans expérience inventée.
- dm_closing_script: message privé en français. Outil: court comparatif des outils recommandés. Prestation: propose d'en discuter, demande le délai et le budget.
- reason: raison courte du verdict en français (120 caractères maximum, sans pseudo ni lien), ex: « demande de scraper Python, dans le profil » ou « boutique Shopify complète, hors profil, aucun outil adapté »"""


class Qualification(BaseModel):
    """Schéma de la réponse QUALIFIER. Sert de response_schema Gemini et de
    validation stricte pour tous les fournisseurs (pas de conversion de type:
    un score "7" en chaîne est refusé)."""
    model_config = ConfigDict(strict=True)

    is_opportunity: bool
    score: int = Field(ge=1, le=10)
    niche: str = Field(min_length=1)
    monetization_type: Literal["Recommandation d'outil", "Prestation"]
    estimated_value: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    suggested_reply: str = Field(min_length=1)
    dm_closing_script: str = Field(min_length=1)
    reason: str = Field(min_length=1)

    @model_validator(mode="after")
    def consistent_verdict(self, info):
        # Non-opportunité => score de 1 à 4 (sinon réponse incohérente, invalide).
        # Contexte « lenient »: relecture d'une réponse incohérente (voir qualify).
        if not self.is_opportunity and self.score > 4:
            if not (info.context or {}).get("lenient"):
                raise ValueError(f"verdict incohérent: is_opportunity=false avec un score de {self.score}/10 (> 4)")
        return self

    @model_validator(mode="after")
    def honest_drafts(self):
        problem = draft_problem(self.monetization_type, self.suggested_reply, self.dm_closing_script)
        if problem:
            raise ValueError(problem)
        return self


def parse_qualification(content: Optional[str]) -> Optional[Dict[str, Any]]:
    """Valide strictement une réponse QUALIFIER. Retourne None si invalide."""
    if not content:
        return None
    try:
        return Qualification.model_validate_json(content).model_dump()
    except ValidationError as e:
        refused = [err["msg"] for err in e.errors()
                   if "brouillon refusé" in err["msg"] or "verdict incohérent" in err["msg"]]
        if refused:
            print(f"  ⚠️ Qualifier: {refused[0].removeprefix('Value error, ')}")
        else:
            print(f"  ⚠️ Qualifier: réponse hors schéma ({e.error_count()} erreur(s))")
        return None


def inconsistent_high_score(content: Optional[str]) -> Optional[Dict[str, Any]]:
    """Réponse valide sauf la cohérence, jugée non-opportunité avec un score >= 6:
    renvoyée pour être stockée « À vérifier » (jamais un rejet définitif)."""
    if not content:
        return None
    try:
        data = Qualification.model_validate_json(content, context={"lenient": True}).model_dump()
    except ValidationError:
        return None
    if not data["is_opportunity"] and data["score"] >= 6:
        return data
    return None


def strip_reasoning(content: Optional[str]) -> str:
    """Retire les blocs <think>...</think> des modèles à raisonnement (Qwen3)."""
    return re.sub(r"<think>.*?</think>", "", content or "", flags=re.S).strip()


@dataclass
class LLMResponse:
    """Réponse d'un modèle LLM."""
    content: str
    model: str
    provider: str
    tokens_used: int
    cost_usd: float


@dataclass
class ProviderConfig:
    """Configuration d'un fournisseur LLM."""
    name: str
    api_key: str
    base_url: str
    model: str
    input_price_per_m: float
    output_price_per_m: float


class LLMClient:
    """
    Client multi-fournisseurs avec cascade et repli automatique.

    Trois rôles:
    - FILTER: Pré-filtrage rapide (Groq Qwen) - seulement is_opportunity
    - QUALIFIER: Qualification complète (Gemini) - JSON complet
    - AUDITOR: Second avis (DeepSeek) - refait le score
    """

    def __init__(self):
        # Chargement de la configuration depuis .env
        from dotenv import load_dotenv
        load_dotenv()

        # Compteur de coût pour ce passage
        self.total_cost = 0.0
        self.calls_count = {"filter": 0, "qualifier": 0, "auditor": 0}
        self.last_filter_reason = ""
        self._gemini_clients: Dict[str, Any] = {}

        # Configuration des fournisseurs par rôle
        self.providers = {
            "filter": self._load_provider("FILTER"),
            "qualifier": self._load_provider("QUALIFIER"),
            "auditor": self._load_provider("AUDITOR")
        }

        # Plafond de coût par passage (sécurité)
        self.max_cost_per_run = float(os.getenv("MAX_COST_PER_RUN") or "1.0")

    def _load_provider(self, role: str) -> List[ProviderConfig]:
        """Charge la configuration d'un rôle (avec fallbacks)."""
        # Format: FILTER_PROVIDERS=groq:openai/gpt-oss-20b,deepseek:deepseek-chat
        # Variable absente ou vide => DEFAULT_PROVIDERS (en CI, une variable
        # vide ne doit pas désactiver un rôle silencieusement)
        default = DEFAULT_PROVIDERS.get(role, "")
        if role == "QUALIFIER" and os.getenv("GEMINI_MODEL"):
            default = f"gemini:{os.getenv('GEMINI_MODEL')}"
        providers_str = os.getenv(f"{role}_PROVIDERS") or default
        providers = []

        for provider_def in providers_str.split(","):
            if not provider_def.strip():
                continue

            if ":" not in provider_def:
                raise UnpricedModelError(f"{role}: configuration invalide '{provider_def.strip()}'"
                                         f" (format attendu fournisseur:modèle)")
            provider_name, model_name = (x.strip() for x in provider_def.split(":", 1))

            if provider_name not in PROVIDER_ENDPOINTS:
                raise UnpricedModelError(f"{role}: fournisseur inconnu '{provider_name}'")
            price = MODEL_PRICES_PER_M.get((provider_name, model_name))
            if price is None:
                raise UnpricedModelError(
                    f"{role}: aucun prix connu pour {provider_name}:{model_name}. "
                    f"Ajoutez-le à MODEL_PRICES_PER_M dans llm_client.py "
                    f"(le plafond MAX_COST_PER_RUN ne peut pas le compter)."
                )

            key_var, base_url = PROVIDER_ENDPOINTS[provider_name]
            providers.append(ProviderConfig(
                name=provider_name,
                api_key=os.getenv(key_var, ""),
                base_url=base_url,
                model=model_name,
                input_price_per_m=price[0],
                output_price_per_m=price[1],
            ))

        return providers

    def _call_openai_compatible(
        self,
        provider: ProviderConfig,
        messages: List[Dict[str, str]],
        response_format: Optional[Dict] = None,
        max_retries: int = 2
    ) -> Optional[LLMResponse]:
        """Appel à un fournisseur compatible OpenAI (Groq, DeepSeek)."""
        if not provider.api_key:
            return None

        headers = {
            "Authorization": f"Bearer {provider.api_key}",
            "Content-Type": "application/json"
        }

        payload = {
            "model": provider.model,
            "messages": messages,
            "temperature": 0.3
        }

        if response_format:
            payload["response_format"] = response_format

        for attempt in range(max_retries):
            try:
                response = requests.post(
                    f"{provider.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=30
                )

                if response.status_code == 429:
                    # Rate limit: attendre et réessayer
                    wait_time = min(2 ** attempt * 2, 30)
                    print(f"  ⚠️ {provider.name} rate limit, attente {wait_time}s...")
                    time.sleep(wait_time)
                    continue

                response.raise_for_status()
                data = response.json()

                content = strip_reasoning(data["choices"][0]["message"].get("content"))
                prompt_text = " ".join(m.get("content", "") for m in messages)
                input_tokens, output_tokens = openai_usage_tokens(data.get("usage"), prompt_text, content)
                tokens = input_tokens + output_tokens
                cost = call_cost(provider, input_tokens, output_tokens)

                self.total_cost += cost

                return LLMResponse(
                    content=content,
                    model=provider.model,
                    provider=provider.name,
                    tokens_used=tokens,
                    cost_usd=cost
                )

            except requests.exceptions.RequestException as e:
                if attempt < max_retries - 1:
                    print(f"  ⚠️ {provider.name} erreur, retry {attempt + 2}/{max_retries}")
                    time.sleep(2)
                else:
                    print(f"  ❌ {provider.name} échec après {max_retries} tentatives: {str(e)[:80]}")
                    return None

        return None

    def _get_gemini_client(self, api_key: str):
        """Un client google-genai par clé, créé à la demande."""
        if api_key not in self._gemini_clients:
            self._gemini_clients[api_key] = genai.Client(api_key=api_key)
        return self._gemini_clients[api_key]

    def _call_gemini(
        self,
        provider: ProviderConfig,
        system_prompt: str,
        user_prompt: str,
        response_schema: Optional[Any] = None,
        max_retries: int = 2
    ) -> Optional[LLMResponse]:
        """Appel à Gemini via le SDK google-genai (avec response_schema si fourni)."""
        if not provider.api_key:
            return None

        try:
            client = self._get_gemini_client(provider.api_key)
            gen_config = genai_types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.3,
                response_mime_type="application/json" if response_schema is not None else None,
                response_schema=response_schema,
            )
        except Exception as e:
            print(f"  ❌ Gemini configuration échec: {str(e)[:80]}")
            return None

        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model=provider.model,
                    contents=user_prompt,
                    config=gen_config,
                )
                text = response.text or ""

                input_tokens, output_tokens = gemini_usage_tokens(
                    response.usage_metadata, system_prompt + user_prompt, text)
                tokens = input_tokens + output_tokens
                cost = call_cost(provider, input_tokens, output_tokens)
                self.total_cost += cost

                return LLMResponse(
                    content=text,
                    model=provider.model,
                    provider=provider.name,
                    tokens_used=tokens,
                    cost_usd=cost
                )

            except genai_errors.APIError as e:
                if e.code == 429 and attempt < max_retries - 1:
                    wait_time = min(2 ** attempt * 10, 60)
                    print(f"  ⚠️ Gemini quota dépassé, attente {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                if attempt < max_retries - 1 and (e.code or 0) >= 500:
                    print(f"  ⚠️ Gemini erreur {e.code}, retry {attempt + 2}/{max_retries}")
                    time.sleep(2)
                    continue
                print(f"  ❌ Gemini échec ({e.code}): {str(e.message or '')[:80]}")
                return None
            except Exception as e:
                if attempt < max_retries - 1:
                    print(f"  ⚠️ Gemini erreur, retry {attempt + 2}/{max_retries}")
                    time.sleep(2)
                    continue
                print(f"  ❌ Gemini échec: {str(e)[:80]}")
                return None

        return None

    def filter(self, post_text: str) -> Optional[bool]:
        """
        FILTER: Pré-filtrage rapide.
        Retourne True si opportunité, False si rejet, None si erreur (fail closed).
        """
        if self.total_cost >= self.max_cost_per_run:
            print(f"  ❌ Plafond de coût atteint ({self.max_cost_per_run}$), filter rejeté")
            # FAIL CLOSED: plafond atteint = on rejette pour retraiter plus tard
            return None

        providers = self.providers.get("filter", [])
        if not providers:
            # Pas de filter configuré = on passe directement au QUALIFIER
            # (pas d'erreur, juste pas de pré-filtrage)
            return True

        self.calls_count["filter"] += 1
        self.last_filter_reason = ""

        messages = filter_messages(post_text)

        for provider in providers:
            response = self._call_openai_compatible(provider, messages)

            if not response:
                continue
            is_opportunity = parse_yes_no(response.content)
            if is_opportunity is None:
                # Réponse vide ou ni oui ni non: erreur, jamais un « non »
                print(f"  ⚠️ Filter ({provider.name}/{provider.model}): réponse illisible "
                      f"{response.content[:40]!r}, traitée comme une erreur")
                continue
            self.last_filter_reason = filter_reason(response.content)
            print(f"  🔍 Filter ({provider.name}/{provider.model}): {'✅ Opportunité' if is_opportunity else '❌ Rejeté'}")
            return is_opportunity

        # Tous les providers ont échoué ou répondu de façon illisible: FAIL CLOSED
        print(f"  ❌ Filter: aucune réponse oui/non exploitable, post retraité au prochain passage")
        return None

    def explain_filter(self, post_text: str, verdict: bool) -> Optional[str]:
        """Mode --explain: justification d'une ligne du verdict déjà rendu par
        filter() (appel séparé, même modèle; le verdict n'est pas recalculé)."""
        if self.total_cost >= self.max_cost_per_run:
            return None
        verdict_word = "oui" if verdict else "non"
        messages = [
            {"role": "system", "content": "Tu expliques brièvement la décision d'un filtre. Une seule ligne, 25 mots maximum, en français, sans citer de pseudo ni de lien."},
            {"role": "user", "content": f"""Question posée au filtre: {FILTER_QUESTION}
Consigne du filtre: {FILTER_SYSTEM}

POST:
{post_text}

Le filtre a répondu « {verdict_word} ». Justifie ce verdict en une ligne."""},
        ]
        for provider in self.providers.get("filter", []):
            response = self._call_openai_compatible(provider, messages)
            if response and response.content:
                return " ".join(response.content.split())
        return None

    def qualify(self, post_text: str, platform: str, niche: str) -> Optional[Dict[str, Any]]:
        """
        QUALIFIER: Qualification complète.
        Retourne un dict avec is_opportunity, score, summary, etc.
        """
        if self.total_cost >= self.max_cost_per_run:
            print(f"  ⚠️ Plafond de coût atteint ({self.max_cost_per_run}$), qualify ignoré")
            return None

        providers = self.providers.get("qualifier", [])
        if not providers:
            print(f"  ⚠️ Aucun provider QUALIFIER configuré")
            return None

        self.calls_count["qualifier"] += 1

        # Prompt système détaillé avec critères stricts
        system_prompt = qualifier_system_prompt()

        user_prompt = f"""POST À ANALYSER:
Plateforme: {platform}
Niche: {niche}
Texte: {post_text}

Ce post est-il une vraie demande d'outil ou de prestation ? Quelle réponse proposer ?"""

        inconsistent = None
        for provider in providers:
            # Validation stricte: une réponse hors schéma a droit à UN seul
            # nouvel essai, puis on passe au fournisseur suivant.
            for attempt in (1, 2):
                if self.total_cost >= self.max_cost_per_run:
                    print(f"  ⚠️ Plafond de coût atteint ({self.max_cost_per_run}$), qualify interrompu")
                    return None
                if provider.name == "gemini":
                    response = self._call_gemini(
                        provider, system_prompt, user_prompt,
                        response_schema=Qualification
                    )
                else:
                    messages = [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ]
                    response = self._call_openai_compatible(
                        provider,
                        messages,
                        response_format={"type": "json_object"}
                    )

                if not response:
                    break  # échec réseau/API: fournisseur suivant

                result = parse_qualification(response.content)
                if result is not None:
                    print(f"  🤖 Qualifier ({provider.name}/{provider.model}): Score {result['score']}/10")
                    return result
                inconsistent = inconsistent_high_score(response.content) or inconsistent

                if attempt == 1:
                    print(f"  ⚠️ Qualifier ({provider.name}): réponse invalide, nouvel essai unique...")

        if inconsistent:
            # Jugé non-opportunité avec un score >= 6 à chaque essai: pas de rejet
            # définitif, l'opportunité sera stockée « À vérifier » sans alerte.
            print(f"  ⚠️ Qualifier incohérent à chaque essai (score {inconsistent['score']}/10, "
                  f"non-opportunité): « À vérifier »")
            return {**inconsistent, "inconsistent": True}
        print(f"  ❌ Qualifier échec sur tous les providers")
        return None

    def audit(self, post_text: str, platform: str, niche: str, qualifier_score: int) -> Optional[Dict[str, Any]]:
        """
        AUDITOR: Second avis d'une famille différente.
        Refait le score. Retourne {"audit_score": int, "confidence": "high"/"low"}.
        """
        if self.total_cost >= self.max_cost_per_run:
            print(f"  ⚠️ Plafond de coût atteint, audit ignoré")
            return {"audit_score": qualifier_score, "confidence": "unknown"}

        providers = self.providers.get("auditor", [])
        if not providers:
            # Pas d'auditor configuré
            return {"audit_score": qualifier_score, "confidence": "unknown"}

        self.calls_count["auditor"] += 1

        prompt = f"""Note de 1 à 10 cette demande (recommandation d'outil, ou recherche d'un prestataire, freelance, dépannage urgent ou création sur mesure). 10 = demande explicite et précise, contexte pro; 1 = pas une vraie demande, autopromotion ou offre d'emploi salarié.

POST:
Plateforme: {platform}
Niche: {niche}
Texte: {post_text}

Réponds uniquement par un nombre de 1 à 10."""

        messages = [
            {"role": "system", "content": "Tu évalues des demandes d'outil ou de prestation. Réponds uniquement par un nombre de 1 à 10."},
            {"role": "user", "content": prompt}
        ]

        for provider in providers:
            response = self._call_openai_compatible(provider, messages)

            if response:
                try:
                    match = re.search(r"\b(10|[1-9])\b", response.content)
                    if not match:
                        raise ValueError(response.content[:40])
                    audit_score = int(match.group(1))

                    # Calcul de la confiance
                    score_diff = abs(audit_score - qualifier_score)
                    confidence = "high" if score_diff <= 1 else "low"

                    print(f"  👁️ Auditor ({provider.name}/{provider.model}): {audit_score}/10 (confiance: {confidence})")

                    return {
                        "audit_score": audit_score,
                        "confidence": confidence,
                        "auditor_model": f"{provider.name}/{provider.model}"
                    }

                except ValueError:
                    print(f"  ⚠️ Auditor réponse invalide, provider suivant...")
                    continue

        print(f"  ⚠️ Auditor échec, pas de second avis")
        return {"audit_score": qualifier_score, "confidence": "unknown"}

    def get_stats(self) -> Dict[str, Any]:
        """Retourne les statistiques du passage."""
        return {
            "total_cost_usd": round(self.total_cost, 4),
            "calls": self.calls_count,
            "max_cost_per_run": self.max_cost_per_run
        }


if __name__ == "__main__":
    # Test du client
    print("Test du client LLM multi-fournisseurs...")

    client = LLMClient()

    test_post = """Zapier is getting way too expensive for our 5-person team.
Any good alternative to automate our CRM and invoicing workflows?"""

    # Test FILTER
    print("\n1. Test FILTER:")
    is_opp = client.filter(test_post)
    print(f"Résultat: {is_opp}")

    # Test QUALIFIER
    if is_opp:
        print("\n2. Test QUALIFIER:")
        result = client.qualify(test_post, "X", "Demande de recommandation d'outil")
        if result:
            print(f"Score: {result.get('score')}/10")

            # Test AUDITOR
            if result.get("score", 0) >= 7:
                print("\n3. Test AUDITOR:")
                audit = client.audit(test_post, "X", "Demande de recommandation d'outil", result["score"])
                print(f"Audit: {audit}")

    # Stats
    print("\n4. Statistiques:")
    print(client.get_stats())

~~~~

## `notifier.py`

~~~~python
"""
Notifications Telegram instantanées pour les nouvelles opportunités.
"""
import html
import requests
from typing import Dict, Any, List
import config


def _escape_html(text: str) -> str:
    """Échappe les caractères HTML pour le format Telegram (utilise html.escape standard)."""
    return html.escape(str(text))


def telegram_configured() -> bool:
    return bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID)


def _redact(text: str) -> str:
    """Retire le token du bot des messages d'erreur (l'URL de l'API le contient)."""
    if config.TELEGRAM_BOT_TOKEN:
        text = text.replace(config.TELEGRAM_BOT_TOKEN, "***")
    return text


def _truncate_text(text: str, max_length: int = 4096) -> str:
    """Tronque le texte APRÈS échappement pour respecter la limite Telegram sans couper les balises."""
    if len(text) <= max_length:
        return text
    # Tronquer en gardant une marge pour ne pas couper une entité HTML
    return text[:max_length-10] + "..."


def send_telegram_notification(opportunity: Dict[str, Any]) -> bool:
    """
    Envoie une notification Telegram pour une nouvelle opportunité.

    Args:
        opportunity: Dict contenant les données de l'opportunité

    Returns:
        True si envoyé avec succès, False sinon
    """
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print("  ⚠️ TELEGRAM_BOT_TOKEN ou TELEGRAM_CHAT_ID manquant, notification ignorée")
        return False

    try:
        # Échapper TOUS les champs utilisateur avant construction du message
        platform_esc = _escape_html(opportunity.get('platform', ''))
        niche_esc = _escape_html(opportunity.get('niche', ''))
        type_esc = _escape_html(opportunity.get('monetization_type', ''))
        value_esc = _escape_html(opportunity.get('estimated_value', ''))
        summary_esc = _escape_html(opportunity.get('summary', ''))
        reply_esc = _escape_html(opportunity.get('suggested_reply', ''))
        dm_esc = _escape_html(opportunity.get('dm_closing_script', ''))

        # Préparer l'information d'audit si disponible
        audit_info = ""
        if opportunity.get('audit_score') and opportunity.get('confidence') != 'unknown':
            audit_score = opportunity['audit_score']
            confidence = opportunity['confidence']
            confidence_emoji = "🟢" if confidence == "high" else "🟡"
            auditor_model = opportunity.get('auditor_model', 'N/A')
            audit_info = f"\n<b>Audit:</b> {audit_score}/10 {confidence_emoji} (confiance: {confidence})"

        # Construction du message HTML formaté (tous les champs sont déjà échappés)
        message = f"""🎯 <b>Nouvelle Opportunité Détectée!</b>

<b>Score:</b> {opportunity['score']}/10 ⭐{audit_info}
<b>Plateforme:</b> {platform_esc}
<b>Niche:</b> {niche_esc}
<b>Type:</b> {type_esc}
<b>Valeur estimée:</b> {value_esc}

<b>Résumé:</b>
{summary_esc}

<b>🔗 Lien:</b> <a href="{_escape_html(opportunity.get('url', ''))}">Ouvrir le post</a>

<b>📝 Réponse suggérée (copier-coller):</b>
<code>{reply_esc}</code>

<b>💬 Script DM pour closer:</b>
<i>{dm_esc}</i>
"""

        # Tronquer APRÈS échappement
        message = _truncate_text(message)

        # Envoi via l'API Telegram
        url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": config.TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": False
        }

        response = requests.post(url, json=payload, timeout=10)

        # Envoyée seulement si Telegram répond HTTP 200 ET {"ok": true}
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code != 200 or body.get("ok") is not True:
            description = str(body.get("description", ""))[:100]
            print(f"  ⚠️ Telegram a refusé l'alerte (HTTP {response.status_code}) {description}")
            return False

        print(f"  ✅ Notification Telegram envoyée (Score: {opportunity['score']}/10)")
        return True

    except requests.exceptions.RequestException as e:
        print(f"  ⚠️ Erreur envoi Telegram: {_redact(str(e))[:100]}")
        return False
    except Exception as e:
        print(f"  ⚠️ Erreur inattendue lors de la notification: {_redact(str(e))[:100]}")
        return False


def notify_new_opportunities(opportunities: list) -> list:
    """
    Envoie des notifications pour toutes les opportunités non notifiées.

    Args:
        opportunities: Liste des opportunités à notifier

    Returns:
        Les opportunités que Telegram a acceptées (réponse OK). Seules
        celles-ci doivent être marquées comme notifiées.
    """
    if not opportunities:
        print("  ℹ️ Aucune nouvelle opportunité à notifier")
        return []

    print(f"\n📢 Envoi de {len(opportunities)} notifications Telegram...")

    sent = []
    for opp in opportunities:
        if send_telegram_notification(opp):
            sent.append(opp)
            # Petit délai entre chaque notification pour éviter le rate limiting
            import time
            time.sleep(1)

    print(f"  📊 {len(sent)}/{len(opportunities)} notifications envoyées")
    return sent


if __name__ == "__main__":
    # Test de notification
    test_opportunity = {
        "score": 9,
        "platform": "TikTok",
        "niche": "Montage Vidéo / UGC",
        "monetization_type": "Prestation / Drop-servicing",
        "estimated_value": "500$ - 1000$",
        "summary": "Entrepreneur cherche monteur vidéo TikTok urgent, 20 vidéos/semaine, budget 800$/mois",
        "url": "https://example.com/test",
        "suggested_reply": "I've edited 500+ TikTok videos for brands in your niche. The key is understanding trending formats + fast turnaround. Happy to share my portfolio in DM 👍",
        "dm_closing_script": "Hey! Thanks for reaching out. I specialize in TikTok editing for [your niche]. I can deliver 20 videos/week with 24h turnaround. My rate is $X/video or $Y/month for a package. Want to hop on a quick call to discuss your specific needs?"
    }

    print("Test d'envoi de notification Telegram...")
    success = send_telegram_notification(test_opportunity)

    if success:
        print("✅ Test réussi!")
    else:
        print("⚠️ Test échoué (vérifiez vos tokens dans .env)")

~~~~

## `radar.py`

~~~~python
"""
Orchestrateur principal du Radar d'Opportunités Commerciales.
Coordonne la collecte, qualification, stockage et notification.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime
import config
import database
import scrapers
import ai_qualifier
import llm_client
import notifier


def print_header():
    """Affiche un header stylisé."""
    print("""
╔══════════════════════════════════════════════════════╗
║  🎯 RADAR D'OPPORTUNITÉS COMMERCIALES               ║
║     X (TikTok/Instagram: voir ENABLED_PLATFORMS)    ║
╚══════════════════════════════════════════════════════╝
""")


def build_query_list():
    """
    Construit une liste plate de toutes les requêtes (niche, keywords).
    Utilisé pour la rotation selon MAX_QUERIES_PER_RUN.
    """
    all_queries = []
    for niche_name, niche_config in config.NICHES.items():
        for keyword in niche_config["keywords"]:
            all_queries.append({
                "niche_name": niche_name,
                "niche_config": niche_config,
                "keyword": keyword,
                "type": "keyword"
            })
        # Hashtags Instagram comme requête unique (seulement si Instagram actif)
        if config.platform_enabled("instagram"):
            all_queries.append({
                "niche_name": niche_name,
                "niche_config": niche_config,
                "keyword": None,
                "type": "instagram_hashtags"
            })
    return all_queries


def apify_sources_skipped() -> list:
    """Sources actives qui demandent Apify alors qu'aucun token n'est configuré."""
    if config.APIFY_TOKEN:
        return []
    skipped = [p for p in ("tiktok", "instagram") if config.platform_enabled(p)]
    if config.platform_enabled("x") and config.USE_APIFY_X:
        skipped.append("x (Apify, remplacé par DuckDuckGo)")
    return skipped


def log_apify_status():
    """Indique clairement dans les logs si les sources Apify sont sautées."""
    if config.APIFY_TOKEN:
        print("🔑 Apify: token présent")
        return
    skipped = apify_sources_skipped()
    detail = f" Sources sautées: {', '.join(skipped)}." if skipped else ""
    print(f"ℹ️ Apify: aucun token (APIFY_TOKEN / APIFY_API_TOKEN), sources Apify ignorées.{detail}"
          f" X est collecté via DuckDuckGo.")


# Rapport par requête du passage en cours: résultats DDG, tweets retenus,
# passés au FILTER, qualifiés, alertes envoyées, coût LLM.
QUERY_STATS: dict = {}


def _query_stat(keyword: str) -> dict:
    return QUERY_STATS.setdefault(keyword, {"ddg": 0, "tweets": 0, "filter": 0,
                                            "qualified": 0, "review": 0, "alerts": 0,
                                            "cost": 0.0})


def print_query_report():
    if not QUERY_STATS:
        return
    print(f"\n📊 PAR REQUÊTE (résultats DDG / tweets retenus / passés au FILTER / qualifiés / "
          f"à vérifier / alertes / coût)")
    for keyword, s in QUERY_STATS.items():
        print(f"   '{keyword}': {s['ddg']} / {s['tweets']} / {s['filter']} / {s['qualified']} / "
              f"{s['review']} / {s['alerts']} / ${s['cost']:.6f}")


def select_queries(all_queries: list, rotation_index: int, count: int) -> list:
    """Requêtes prioritaires d'abord (consommées), puis la rotation circulaire."""
    try:
        wanted = json.loads(database.get_state("priority_queries", "[]") or "[]")
    except ValueError:
        wanted = []
    by_keyword = {q["keyword"]: q for q in all_queries if q["type"] == "keyword"}
    priority = [{**by_keyword[k], "priority": True} for k in wanted if k in by_keyword][:count]
    if wanted:
        database.set_state("priority_queries", "[]")
        print(f"⭐ Requêtes prioritaires: {len(priority)} ({', '.join(q['keyword'] for q in priority)})")
    selected = list(priority)
    total = len(all_queries)
    for i in range(count - len(priority)):
        selected.append(all_queries[(rotation_index + i) % total])
    return selected


REVIEWS: list = []


def print_review_report():
    """Chaque post « À vérifier » et chaque rejet du QUALIFIER noté >= 6, avec sa raison."""
    if not REVIEWS and not ai_qualifier.HIGH_SCORE_REJECTS:
        return
    print(f"\n🔎 « {config.REVIEW_STATUS} » ET REJETS NOTÉS ≥ 6")
    for r in REVIEWS:
        print(f"   #{r['id']} '{r['query']}' {r['score']}/10 « {config.REVIEW_STATUS} »: {r['reason']}")
    for r in ai_qualifier.HIGH_SCORE_REJECTS:
        print(f"   rejet '{r.get('query', '?')}' {r['score']}/10: {r['reason']}")


def collect_queries(queries: list) -> list:
    """Collecte les requêtes sélectionnées sur les plateformes actives seulement.
    Sans token Apify, TikTok/Instagram sont sautés et X passe par DuckDuckGo."""
    raw_posts = []
    has_apify = bool(config.APIFY_TOKEN)
    for query_item in queries:
        if query_item["type"] == "keyword":
            keyword = query_item["keyword"]
            print(f"  🔍 Requête: '{keyword}'")

            # TikTok (désactivé par défaut, voir config.ENABLED_PLATFORMS)
            if config.platform_enabled("tiktok") and has_apify:
                try:
                    raw_posts.extend(scrapers.scrape_tiktok(keyword))
                except Exception as e:
                    print(f"    ⚠️ TikTok échec: {str(e)[:80]}")

            # X (Twitter)
            if config.platform_enabled("x"):
                ddg_before = scrapers.RUN_STATS["ddg_results"]
                try:
                    if config.USE_APIFY_X and has_apify:
                        posts_x = scrapers.scrape_x_apify(keyword)
                    else:
                        posts_x = scrapers.scrape_x_duckduckgo(keyword)
                    for post in posts_x:
                        post["query"] = keyword  # requête d'origine (rapport par requête)
                    raw_posts.extend(posts_x)
                    stat = _query_stat(keyword)
                    stat["ddg"] += scrapers.RUN_STATS["ddg_results"] - ddg_before
                    stat["tweets"] += len(posts_x)
                except Exception as e:
                    print(f"    ⚠️ X échec: {str(e)[:80]}")

        elif (query_item["type"] == "instagram_hashtags" and config.platform_enabled("instagram")
              and has_apify):
            # Instagram: une seule requête par niche avec tous les hashtags
            hashtags = query_item["niche_config"]["instagram_hashtags"]
            print(f"  📸 Instagram: {len(hashtags)} hashtags")
            try:
                raw_posts.extend(scrapers.scrape_instagram(hashtags))
            except Exception as e:
                print(f"    ⚠️ Instagram échec: {str(e)[:80]}")
    return raw_posts


def retry_failed_alerts() -> int:
    """Renvoie les alertes en échec des passages précédents (une tentative par
    passage, au plus config.MAX_ALERT_RETRIES renvois), puis les abandonne."""
    max_retries = config.MAX_ALERT_RETRIES
    pending = database.get_alerts_to_retry(config.MIN_SCORE, max_retries)
    if not pending:
        return 0
    if not notifier.telegram_configured():
        print(f"⚠️ {len(pending)} alerte(s) en attente, Telegram non configuré: pas de renvoi")
        return 0

    print(f"\n🔁 Renvoi de {len(pending)} alerte(s) Telegram en échec...")
    resent = 0
    for opp in pending:
        ok = notifier.send_telegram_notification(opp)
        attempts = database.record_alert_attempt(opp["id"], ok)
        retry_number = attempts - 1
        if ok:
            resent += 1
            print(f"  ✅ Alerte #{opp['id']} envoyée au renvoi {retry_number}/{max_retries}")
        elif retry_number >= max_retries:
            database.mark_alert_abandoned(opp["id"])
            print(f"  ⛔ Alerte #{opp['id']} abandonnée: {attempts} tentatives en échec "
                  f"(envoi initial + {max_retries} renvois)")
        else:
            print(f"  ⚠️ Alerte #{opp['id']}: renvoi {retry_number}/{max_retries} en échec, "
                  f"nouvel essai au prochain passage")
    return resent


# --- Mode diagnostic --explain ------------------------------------------------
# Retire liens et pseudos (@...) d'un texte affiché (partagé avec les raisons stockées)
sanitize_for_display = llm_client.sanitize_for_display


def run_explain():
    """Vraie collecte + vrai FILTER, puis pour chaque post: âge, 200 premiers
    caractères et verdict avec une justification d'une ligne.
    N'écrit rien (ni leads.db, ni seen_posts, ni rotation), n'envoie rien sur
    Telegram, n'affiche ni pseudo ni lien. Diagnostic local uniquement."""
    if os.getenv("GITHUB_ACTIONS") == "true" or os.getenv("CI"):
        print("❌ --explain est un diagnostic local: interdit en CI / GitHub Actions")
        raise SystemExit(2)

    real_db_path = config.DB_PATH
    # Rien n'utilise la base ici; base temporaire en garde-fou supplémentaire
    with tempfile.TemporaryDirectory(prefix="radar-explain-") as tmpdir:
        config.DB_PATH = os.path.join(tmpdir, "explain_unused.db")
        try:
            return _run_explain()
        finally:
            database.close_connection()
            config.DB_PATH = real_db_path


def _run_explain():
    print_header()
    print("🔬 MODE --explain: vraie collecte et vrai FILTER. Rien n'est écrit "
          "(leads.db, seen_posts, rotation) ni envoyé sur Telegram.\n")
    try:
        client = ai_qualifier.init_llm_client()
    except llm_client.UnpricedModelError as e:
        print(f"❌ Démarrage refusé: {e}")
        raise SystemExit(1)
    log_apify_status()

    queries = build_query_list()
    print(f"🔎 {len(queries)} requêtes (toutes, sans rotation)")
    scrapers.reset_run_stats()
    collected = collect_queries(queries)

    posts, seen_ids = [], set()
    for post in collected:
        if post["id"] not in seen_ids:
            seen_ids.add(post["id"])
            posts.append(post)
    print(f"\n📋 {len(posts)} post(s) distinct(s) sur {len(collected)} collecté(s)\n")

    counts = {"oui": 0, "non": 0, "erreur": 0, "ignoré": 0}
    for idx, post in enumerate(posts, 1):
        age = scrapers.format_age(scrapers.tweet_datetime(post["id"]))
        excerpt = sanitize_for_display(post.get("text", ""))[:200]
        text = post.get("text") or ""
        if len(text.strip()) < 15:
            verdict_line, counts["ignoré"] = "⏭️ ignoré (texte trop court)", counts["ignoré"] + 1
        else:
            verdict = client.filter(text)
            if verdict is None:
                counts["erreur"] += 1
                verdict_line = "⚠️ erreur FILTER (le vrai run réessaierait au passage suivant)"
            else:
                counts["oui" if verdict else "non"] += 1
                reason = client.explain_filter(text, verdict)
                reason = sanitize_for_display(reason) if reason else "(justification indisponible)"
                verdict_line = f"{'✅ oui' if verdict else '❌ non'} — {reason}"
        print(f"[{idx}/{len(posts)}] {age}")
        print(f"   « {excerpt} »")
        print(f"   FILTER: {verdict_line}\n")

    print("=" * 60)
    print(f"🦆 Résultats DuckDuckGo: {scrapers.RUN_STATS['ddg_results']} "
          f"(sur {scrapers.RUN_STATS['ddg_queries']} requête(s))")
    print(f"🔍 FILTER: {counts['oui']} oui, {counts['non']} non, {counts['erreur']} erreur(s), "
          f"{counts['ignoré']} ignoré(s)")
    print(f"💰 Coût LLM: ${client.total_cost:.6f} (justifications comprises)")
    print("ℹ️ Justification demandée après coup au modèle du FILTER, le verdict est celui du vrai FILTER.")
    return counts


def run_radar(dry_run: bool = False):
    """
    Exécute un cycle complet du radar d'opportunités avec rotation des requêtes.

    Args:
        dry_run: Si True, données de démonstration, aucun appel d'API (ni
            collecte, ni LLM, ni Telegram) et base SQLite temporaire: le vrai
            leads.db n'est ni lu ni écrit.
    """
    if not dry_run:
        return _run_radar(dry_run=False)

    real_db_path = config.DB_PATH
    with tempfile.TemporaryDirectory(prefix="radar-dry-run-") as tmpdir:
        config.DB_PATH = os.path.join(tmpdir, "dry_run_leads.db")
        try:
            return _run_radar(dry_run=True)
        finally:
            database.close_connection()
            config.DB_PATH = real_db_path


def _run_radar(dry_run: bool):
    start_time = datetime.now()
    print_header()

    if dry_run:
        print("🧪 MODE DRY-RUN: données de démo, aucun appel d'API, base temporaire")
        print(f"   (base utilisée: {config.DB_PATH})\n")
    else:
        print(f"🚀 Démarrage du radar - {start_time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    # Prix des modèles vérifiés avant tout appel (fail closed)
    try:
        client = ai_qualifier.init_llm_client()
    except llm_client.UnpricedModelError as e:
        print(f"❌ Démarrage refusé: {e}")
        raise SystemExit(1)
    print(f"💰 Plafond de coût LLM: {client.max_cost_per_run}$ par passage")

    if not dry_run:
        log_apify_status()

    # Initialisation de la base de données
    print("📊 Initialisation de la base de données...")
    try:
        database.init_database()
    except Exception as e:
        print(f"❌ Erreur initialisation BD: {str(e)}")
        return

    # Alertes en échec lors des passages précédents
    total_resent = 0 if dry_run else retry_failed_alerts()

    # Statistiques globales
    scrapers.reset_run_stats()
    newest_seen = None
    total_collected = 0
    total_qualified = 0
    total_new = 0
    QUERY_STATS.clear()
    REVIEWS.clear()
    ai_qualifier.HIGH_SCORE_REJECTS.clear()
    total_notified = 0
    total_review = 0

    # ROTATION DES REQUÊTES (économise les crédits)
    all_queries = build_query_list()
    total_queries = len(all_queries)

    # Lire l'index de rotation depuis la base
    # Modulo: un index enregistré avec une ancienne liste plus longue (ex. 12
    # avec 35 requêtes) reste valide, on l'affiche ramené à la liste actuelle.
    rotation_index = int(database.get_state("rotation_index", "0")) % total_queries
    queries_to_run = config.MAX_QUERIES_PER_RUN

    print(f"🔄 Rotation: {queries_to_run} requêtes sur {total_queries} (index: {rotation_index})")

    # Requêtes prioritaires (état « priority_queries », liste JSON de mots-clés):
    # jouées en premier, une seule fois; la rotation reprend ensuite où elle était.
    selected_queries = select_queries(all_queries, rotation_index, queries_to_run)
    rotation_slots = sum(1 for q in selected_queries if not q.get("priority"))

    # Sauvegarder le nouvel index pour le prochain passage
    new_index = (rotation_index + rotation_slots) % total_queries
    database.set_state("rotation_index", str(new_index))

    # Regrouper par niche pour affichage cohérent
    queries_by_niche = {}
    for query in selected_queries:
        niche = query["niche_name"]
        if niche not in queries_by_niche:
            queries_by_niche[niche] = []
        queries_by_niche[niche].append(query)

    # Parcours des niches sélectionnées
    for niche_name, queries in queries_by_niche.items():
        print(f"\n{'='*60}")
        print(f"🎯 Traitement de la niche: {niche_name} ({len(queries)} requêtes)")
        print(f"{'='*60}")

        try:
            # ÉTAPE 1: Collecte multi-plateformes (seulement les requêtes sélectionnées)
            print(f"\n📡 ÉTAPE 1: Collecte ciblée (rotation active)...")

            if dry_run:
                # Mode dry-run: génère des données de démo
                niche_config = queries[0]["niche_config"]
                raw_posts = scrapers.collect_all_platforms(
                    niche_name=niche_name,
                    niche_config=niche_config,
                    dry_run=True
                )
            else:
                # Mode production: collecte seulement les requêtes sélectionnées
                raw_posts = collect_queries(queries)

            total_collected += len(raw_posts)
            batch_newest = scrapers.newest_tweet(raw_posts)
            if batch_newest and (newest_seen is None or batch_newest > newest_seen):
                newest_seen = batch_newest

            if not raw_posts:
                print(f"  ⚠️ Aucun post collecté pour cette niche")
                continue

            # ÉTAPE 2: Qualification IA
            print(f"\n🤖 ÉTAPE 2: Qualification IA{' (simulée)' if dry_run else ''}...")
            qualified_opportunities = ai_qualifier.process_posts_batch(
                posts=raw_posts,
                niche_name=niche_name,
                dry_run=dry_run
            )
            total_qualified += len(qualified_opportunities)
            for post_stat in ai_qualifier.LAST_BATCH_STATS:
                stat = _query_stat(post_stat["query"])
                stat["filter"] += post_stat["filter"]
                stat["cost"] += post_stat["cost"]
                stat["qualified"] += int(post_stat["qualified"])

            if not qualified_opportunities:
                print(f"  ℹ️ Aucune opportunité qualifiée pour cette niche")
                continue

            # ÉTAPE 3: Stockage en base de données (déduplication)
            print(f"\n💾 ÉTAPE 3: Stockage en base de données...")
            new_opportunities = []

            for opp in qualified_opportunities:
                reason = ai_qualifier.review_reason(opp)
                opp_id = database.insert_opportunity(
                    external_id=opp["id"],
                    platform=opp["platform"],
                    niche=niche_name,
                    score=opp["score"],
                    monetization_type=opp["monetization_type"],
                    estimated_value=opp["estimated_value"],
                    original_text=opp["text"],
                    summary=opp["summary"],
                    suggested_reply=opp["suggested_reply"],
                    dm_closing_script=opp["dm_closing_script"],
                    url=opp["url"],
                    audit_score=opp.get("audit_score"),
                    confidence=opp.get("confidence"),
                    auditor_model=opp.get("auditor_model"),
                    status=config.REVIEW_STATUS if reason else "Nouveau",
                    review_reason=reason,
                )

                if opp_id:
                    new_opportunities.append({**opp, "db_id": opp_id, "review_reason": reason})
                    total_new += 1
                    print(f"  ✅ Nouvelle opportunité #{opp_id} ajoutée (Score: {opp['score']}/10)")
                    if reason:
                        total_review += 1
                        _query_stat(opp.get("query", "?"))["review"] += 1
                        print(f"  🔎 #{opp_id} « {config.REVIEW_STATUS} » ({reason}): pas d'alerte Telegram")
                        REVIEWS.append({"id": opp_id, "query": opp.get("query", "?"),
                                        "score": opp["score"], "reason": reason})
                else:
                    print(f"  ⏭️ Opportunité déjà connue, ignorée")

            # ÉTAPE 4: Notifications Telegram
            if new_opportunities:
                print(f"\n📢 ÉTAPE 4: Envoi des notifications Telegram...")

                # Filtre selon le score minimum et le garde-fou de l'AUDITOR
                to_notify = [
                    opp for opp in new_opportunities
                    if opp["score"] >= config.MIN_SCORE and not opp["review_reason"]
                ]

                if to_notify and dry_run:
                    print(f"  🧪 Dry-run: {len(to_notify)} alerte(s) Telegram simulée(s), rien envoyé")
                elif to_notify and not notifier.telegram_configured():
                    print(f"  ⚠️ Telegram non configuré: {len(to_notify)} alerte(s) non envoyée(s)")
                elif to_notify:
                    sent = notifier.notify_new_opportunities(to_notify)
                    total_notified += len(sent)

                    # Chaque envoi compte une tentative; seules les alertes que
                    # Telegram a acceptées sont marquées envoyées. Les autres
                    # seront renvoyées aux passages suivants (retry_failed_alerts).
                    sent_ids = {opp["db_id"] for opp in sent}
                    for opp in sent:
                        _query_stat(opp.get("query", "?"))["alerts"] += 1
                    for opp in to_notify:
                        database.record_alert_attempt(opp["db_id"], sent=opp["db_id"] in sent_ids)
                else:
                    print(f"  ℹ️ Aucune alerte: score < {config.MIN_SCORE}/10 ou « {config.REVIEW_STATUS} »")

        except Exception as e:
            print(f"\n❌ Erreur lors du traitement de '{niche_name}': {str(e)}")
            import traceback
            traceback.print_exc()
            # Continue avec les autres niches

    # Rapport final
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()

    print(f"\n{'='*60}")
    print(f"📊 RAPPORT FINAL")
    print(f"{'='*60}")
    print(f"⏱️ Durée: {duration:.1f}s")
    print(f"🦆 Résultats DuckDuckGo: {scrapers.RUN_STATS['ddg_results']} "
          f"(sur {scrapers.RUN_STATS['ddg_queries']} requête(s))")
    print(f"🕒 Tweet le plus récent: {scrapers.format_age(newest_seen)}")
    print(f"📡 Posts collectés: {total_collected}")
    print(f"✅ Opportunités qualifiées: {total_qualified}")
    print(f"🆕 Nouvelles opportunités: {total_new}")
    print(f"🔎 « {config.REVIEW_STATUS} » (sans alerte): {total_review}")
    print(f"📢 Notifications envoyées: {total_notified}")
    print(f"🔁 Alertes renvoyées avec succès: {total_resent}")
    print_query_report()
    print_review_report()
    if not dry_run:
        print(f"💰 Coût LLM total du passage: ${ai_qualifier._get_llm_client().total_cost:.6f}")

    # Statistiques de la base de données
    stats = database.get_stats()
    print(f"\n💰 BASE DE DONNÉES:")
    print(f"   Total opportunités: {stats['total']}")
    print(f"   À contacter: {stats['nouveaux']}")
    print(f"   À vérifier: {stats['a_verifier']}")
    print(f"   En cours: {stats['en_cours']}")
    print(f"   Gagnées: {stats['gagnes']}")
    print(f"   Taux de conversion: {stats['taux_conversion']}%")
    print(f"   Revenu total: {stats['total_revenue']} CHF")

    print(f"\n✨ Radar terminé avec succès!")
    print(f"👉 Ouvrez le dashboard CRM: http://127.0.0.1:5000\n")


def main():
    """Point d'entrée principal avec gestion des arguments."""
    parser = argparse.ArgumentParser(
        description="Radar d'Opportunités Commerciales Multi-Plateformes"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Mode test avec données de démonstration (sans API)"
    )

    parser.add_argument(
        "--explain",
        action="store_true",
        help="Diagnostic local: vraie collecte + vrai FILTER, verdict justifié par post, "
             "rien n'est écrit ni envoyé (jamais en CI)"
    )

    args = parser.parse_args()
    if args.explain and args.dry_run:
        parser.error("--explain et --dry-run ne se combinent pas")

    try:
        if args.explain:
            run_explain()
        else:
            run_radar(dry_run=args.dry_run)
    except KeyboardInterrupt:
        print("\n\n⚠️ Radar interrompu par l'utilisateur")
        sys.exit(0)
    except Exception as e:
        print(f"\n❌ Erreur fatale: {str(e)}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

~~~~

## `requirements.txt`

~~~~text
apify-client==2.5.1
google-genai==2.33.0
pydantic==2.14.4
requests==2.34.2
python-dotenv==1.2.4
ddgs==9.16.1
flask==3.1.3
tenacity==9.1.4
cryptography==50.0.2
pytest==9.2.0

~~~~

## `scrapers.py`

~~~~python
"""
Collecte multi-plateformes résiliente (TikTok, Instagram, X/Twitter).
Utilise Apify et DuckDuckGo avec gestion d'erreurs isolée par plateforme.
"""
import re
import time
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type
from apify_client import ApifyClient
try:
    from ddgs import DDGS
except ImportError:
    # Fallback to old package name
    from duckduckgo_search import DDGS
import config
import database


class ScraperError(Exception):
    """Exception de base pour les erreurs de scraping."""
    pass


class RatelimitException(Exception):
    """Exception pour rate limiting DuckDuckGo."""
    pass


# Numéro de tweet dans une URL x.com / twitter.com: .../status/1234567890
_X_STATUS_RE = re.compile(r"/status(?:es)?/(\d+)")


def x_external_id(url: str) -> Optional[str]:
    """Identifiant X stable « x:<numéro /status/> », ou None si l'URL n'en a pas."""
    match = _X_STATUS_RE.search(url or "")
    return f"x:{match.group(1)}" if match else None


# Les identifiants de tweet sont des Snowflake: les 41 bits de poids fort
# donnent l'heure de création en ms depuis l'époque Twitter.
_TWITTER_EPOCH_MS = 1288834974657

# Compteurs du passage en cours (remis à zéro par reset_run_stats)
RUN_STATS = {"ddg_queries": 0, "ddg_results": 0}


def reset_run_stats():
    RUN_STATS.update(ddg_queries=0, ddg_results=0)


def tweet_datetime(external_id: str) -> Optional[datetime]:
    """Date de création (UTC) déduite de l'identifiant « x:<numéro> », ou None."""
    match = re.fullmatch(r"x:(\d+)", external_id or "")
    if not match:
        return None
    snowflake = int(match.group(1))
    if snowflake < (1 << 22):  # identifiant antérieur aux Snowflake (2010)
        return None
    ms = (snowflake >> 22) + _TWITTER_EPOCH_MS
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def newest_tweet(posts: List[Dict[str, Any]]) -> Optional[datetime]:
    """Date du tweet le plus récent d'une liste de posts, ou None."""
    dates = [d for d in (tweet_datetime(p.get("id", "")) for p in posts) if d]
    return max(dates) if dates else None


def format_age(when: Optional[datetime], now: Optional[datetime] = None) -> str:
    """« il y a 3 h 05 min (2026-11-23 06:12 UTC) » ou « aucun tweet »."""
    if when is None:
        return "aucun tweet"
    now = now or datetime.now(timezone.utc)
    minutes = max(0, int((now - when).total_seconds() // 60))
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    age = f"{days} j {hours} h" if days else f"{hours} h {mins:02d} min"
    return f"il y a {age} ({when.strftime('%Y-%m-%d %H:%M')} UTC)"


def _safe_get(data: dict, *keys, default=""):
    """Récupère une valeur imbriquée de manière sécurisée."""
    for key in keys:
        if isinstance(data, dict):
            data = data.get(key, {})
        else:
            return default
    return data if data != {} else default


def check_apify_credit() -> bool:
    """
    Vérifie les crédits Apify restants.
    Retourne False si sous le seuil MIN_APIFY_CREDIT_PCT (en pourcentage).
    """
    if not config.APIFY_TOKEN:
        return False

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        user = client.user("me").get()
        monthly_usage = user.get("usage", {}).get("ACTOR_COMPUTE_UNITS", {})

        # Crédits restants (en pourcentage)
        used = monthly_usage.get("current", 0)
        limit = monthly_usage.get("limit", 0)
        remaining_pct = ((limit - used) / limit * 100) if limit > 0 else 0

        if remaining_pct < config.MIN_APIFY_CREDIT_PCT:
            print(f"  ⚠️ Crédits Apify faibles: {remaining_pct:.1f}% restants (seuil: {config.MIN_APIFY_CREDIT_PCT}%)")
            return False

        return True
    except Exception as e:
        print(f"  ⚠️ Impossible de vérifier les crédits Apify: {e}")
        # En cas d'erreur, on continue (fail open)
        return True


def normalize_item(item: Dict[str, Any], platform: str) -> Optional[Dict[str, Any]]:
    """
    Normalise un item selon la plateforme (gère les variations de champs entre actors).
    Retourne None si l'ID ou l'URL manque.
    """
    # Essayer plusieurs clés pour l'ID
    native_id = item.get("id") or item.get("pk") or item.get("postId") or ""
    if not native_id:
        return None

    # Essayer plusieurs clés pour le texte
    text = (item.get("text") or
            item.get("desc") or
            item.get("caption") or
            item.get("description") or "").strip()

    # Essayer plusieurs clés pour l'URL
    url = (item.get("webVideoUrl") or
           item.get("url") or
           item.get("link") or
           item.get("shortcode", ""))

    if not url:
        return None

    # Essayer plusieurs clés pour l'auteur
    if platform.lower() == "tiktok":
        author = _safe_get(item, "authorMeta", "name") or item.get("author", "unknown")
    elif platform.lower() == "instagram":
        author = item.get("ownerUsername") or item.get("username", "unknown")
    elif platform.lower() == "x":
        author = _safe_get(item, "author", "userName") or item.get("username", "unknown")
    else:
        author = "unknown"

    return {
        "id": database.make_external_id(platform, str(native_id)),
        "platform": platform,
        "text": text,
        "author": author,
        "url": url,
        "created_at": item.get("createTime") or item.get("timestamp") or item.get("createdAt", ""),
        "comments": item.get("commentCount") or item.get("commentsCount") or item.get("replyCount", 0),
        "raw_data": item
    }


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type((ScraperError, ConnectionError))
)
def scrape_tiktok(query: str) -> List[Dict[str, Any]]:
    """
    Collecte sur TikTok via Apify (clockworks/free-tiktok-scraper).
    Limite à 10 résultats récents pour économiser les crédits.
    """
    if not config.APIFY_TOKEN:
        raise ScraperError("APIFY_TOKEN manquant pour TikTok")

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        run_input = {
            "searchQueries": [query],
            "resultsPerPage": config.COLLECTION_LIMITS["tiktok"],
            "shouldDownloadVideos": False,
            "shouldDownloadCovers": False,
            "shouldDownloadSlideshowImages": False
        }

        print(f"  🎵 TikTok: Lancement de la recherche pour '{query}'...")
        run = client.actor(config.APIFY_ACTORS["tiktok"]).call(run_input=run_input)

        results = []
        for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            results.append({
                "id": f"tiktok_{item.get('id', '')}",
                "platform": "TikTok",
                "text": _safe_get(item, "text", default=""),
                "author": _safe_get(item, "authorMeta", "name", default="unknown"),
                "url": _safe_get(item, "webVideoUrl", default=""),
                "created_at": _safe_get(item, "createTime", default=""),
                "comments": item.get("commentCount", 0),
                "raw_data": item
            })

        print(f"  ✅ TikTok: {len(results)} résultats collectés")
        return results

    except Exception as e:
        print(f"  ⚠️ TikTok: Erreur lors de la collecte - {str(e)}")
        raise ScraperError(f"Erreur TikTok: {str(e)}")


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10)
)
def scrape_instagram(hashtags: List[str]) -> List[Dict[str, Any]]:
    """
    Collecte sur Instagram via Apify (instagram-hashtag-scraper).
    Collecte plusieurs hashtags d'intention.
    """
    if not config.APIFY_TOKEN:
        raise ScraperError("APIFY_TOKEN manquant pour Instagram")

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        run_input = {
            "hashtags": hashtags,
            "resultsLimit": config.COLLECTION_LIMITS["instagram"]
        }

        print(f"  📸 Instagram: Lancement de la recherche sur {len(hashtags)} hashtags...")
        run = client.actor(config.APIFY_ACTORS["instagram"]).call(run_input=run_input)

        results = []
        for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            caption = _safe_get(item, "caption", default="")
            results.append({
                "id": f"instagram_{item.get('id', '')}",
                "platform": "Instagram",
                "text": caption,
                "author": _safe_get(item, "ownerUsername", default="unknown"),
                "url": _safe_get(item, "url", default=""),
                "created_at": _safe_get(item, "timestamp", default=""),
                "comments": item.get("commentsCount", 0),
                "raw_data": item
            })

        print(f"  ✅ Instagram: {len(results)} résultats collectés")
        return results

    except Exception as e:
        print(f"  ⚠️ Instagram: Erreur lors de la collecte - {str(e)}")
        raise ScraperError(f"Erreur Instagram: {str(e)}")


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10)
)
def scrape_x_apify(query: str) -> List[Dict[str, Any]]:
    """
    Collecte sur X/Twitter via Apify (mode payant).
    """
    if not config.APIFY_TOKEN:
        raise ScraperError("APIFY_TOKEN manquant pour X (Apify)")

    try:
        client = ApifyClient(config.APIFY_TOKEN)
        run_input = {
            "searchTerms": [query],
            "maxItems": config.COLLECTION_LIMITS["x_twitter"]
        }

        print(f"  🐦 X (Apify): Lancement de la recherche pour '{query}'...")
        run = client.actor(config.APIFY_ACTORS["x_twitter"]).call(run_input=run_input)

        results = []
        skipped = 0
        for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            url = _safe_get(item, "url", default="")
            external_id = x_external_id(url)
            if not external_id:
                skipped += 1  # pas de numéro /status/: résultat ignoré
                continue
            results.append({
                "id": external_id,
                "platform": "X",
                "text": _safe_get(item, "text", default=""),
                "author": _safe_get(item, "author", "userName", default="unknown"),
                "url": url,
                "created_at": _safe_get(item, "createdAt", default=""),
                "comments": item.get("replyCount", 0),
                "raw_data": item
            })

        print(f"  ✅ X (Apify): {len(results)} résultats collectés ({skipped} sans /status/ ignorés)")
        return results

    except Exception as e:
        print(f"  ⚠️ X (Apify): Erreur lors de la collecte - {str(e)}")
        raise ScraperError(f"Erreur X (Apify): {str(e)}")


_NO_RESULTS = "No results found."

try:
    from ddgs.engines import ENGINES as _DDG_ENGINES
    # Moteurs web texte réellement disponibles dans la version installée de ddgs
    # (encyclopédies exclues: inutiles pour des tweets).
    DDG_VALID_ENGINES = set(_DDG_ENGINES["text"]) - {"wikipedia", "grokipedia"}
except Exception:  # ancien paquet duckduckgo_search
    DDG_VALID_ENGINES = None


def _ddg_engines() -> List[str]:
    """Moteurs de config.DDG_BACKENDS, dans l'ordre, sans les noms inconnus.

    Un nom inconnu de ddgs (ex. google, bing, yandex en 9.16) n'est pas une
    erreur pour ddgs: il le saute, et si plus aucun nom n'est valide il passe
    en « auto » (Wikipédia d'abord). On l'écarte donc nous-mêmes, avec un log.
    """
    wanted = [e.strip() for e in config.DDG_BACKENDS.split(",") if e.strip()]
    if DDG_VALID_ENGINES is None:
        return wanted
    engines = [e for e in wanted if e in DDG_VALID_ENGINES]
    unknown = [e for e in wanted if e not in DDG_VALID_ENGINES]
    if unknown:
        print(f"    ⚠️ ddgs: moteur(s) inconnu(s) ou exclu(s) ignoré(s): {', '.join(unknown)} "
              f"(disponibles: {', '.join(sorted(DDG_VALID_ENGINES))})")
    if not engines:
        engines = ["yahoo"]
        print("    ⚠️ ddgs: aucun moteur valide dans DDG_BACKENDS, repli sur yahoo")
    return engines


def _ddg_pass(ddgs_query: str, engines: List[str], limit: int):
    """Un passage: chaque moteur interrogé seul, dans l'ordre; résultats fusionnés."""
    merged: Dict[str, Dict[str, Any]] = {}
    errors = []
    for engine in engines:
        try:
            with DDGS() as ddgs:
                rows = list(ddgs.text(
                    ddgs_query,
                    region="wt-wt",
                    safesearch="off",
                    timelimit="w",  # 7 derniers jours
                    max_results=limit,
                    backend=engine,
                ))
        except Exception as e:
            if str(e) != _NO_RESULTS:
                errors.append(f"{engine}: {type(e).__name__}: {str(e)[:120]}")
            continue
        for row in rows:
            merged.setdefault(row.get("href") or repr(row), row)
        if len(merged) >= limit:
            break
    for message in errors:
        print(f"    ⚠️ ddgs, moteur en échec (ignoré): {message}")
    return list(merged.values())[:limit], len(errors)


def _ddg_text(ddgs_query: str) -> List[Dict[str, Any]]:
    """Recherche ddgs moteur par moteur, dans l'ordre de config.DDG_BACKENDS.

    Pourquoi un appel par moteur: avec plusieurs moteurs dans un même appel,
    ddgs les mélange (l'ordre configuré est ignoré), en lance 4 en parallèle et
    rend la main dès qu'un moteur lève une erreur: un moteur qui échoue vite
    fait perdre les résultats des autres.

    Pourquoi plusieurs passages: diagnostic du 2026-11-23, Yahoo (seul moteur
    qui renvoie des tweets depuis ce poste) répond environ 1 fois sur 3 pour une
    même requête, 0 résultat sinon. Un passage vide est donc rejoué jusqu'à
    config.DDG_EMPTY_RETRIES fois, après config.DDG_RETRY_PAUSE secondes.
    """
    engines = _ddg_engines()
    limit = config.COLLECTION_LIMITS["duckduckgo"]
    retries = config.DDG_EMPTY_RETRIES
    for attempt in range(retries + 1):
        results, failed = _ddg_pass(ddgs_query, engines, limit)
        if results:
            if attempt:
                print(f"    ✅ ddgs: {len(results)} résultat(s) au nouvel essai {attempt}/{retries}")
            return results
        cause = "tous les moteurs en échec" if failed == len(engines) else "0 résultat"
        if attempt < retries:
            print(f"    ↻ ddgs: {cause}, nouvel essai {attempt + 1}/{retries} dans {config.DDG_RETRY_PAUSE} s...")
            time.sleep(config.DDG_RETRY_PAUSE)
        else:
            print(f"    ❌ ddgs: {cause} après {retries} nouvel(s) essai(s), requête abandonnée, on passe à la suite")
    return []


def scrape_x_duckduckgo(query: str) -> List[Dict[str, Any]]:
    """
    Collecte sur X/Twitter via DuckDuckGo (100% gratuit).
    Recherche 'site:x.com + mots-clés' sur les 7 derniers jours, 30 résultats max.
    """
    try:
        ddgs_query = f"site:x.com {query}"
        print(f"  🦆 X (DuckDuckGo): Recherche pour '{ddgs_query}'...")

        search_results = _ddg_text(ddgs_query)

        RUN_STATS["ddg_queries"] += 1
        RUN_STATS["ddg_results"] += len(search_results)

        results = []
        skipped = 0
        for item in search_results:
            # Identifiant tiré du numéro /status/ de l'URL; sinon on ignore
            # (profil, recherche, hashtag... ne sont pas des tweets)
            url = item.get("href", "")
            external_id = x_external_id(url)
            if not external_id:
                skipped += 1
                continue

            results.append({
                "id": external_id,
                "platform": "X",
                "text": item.get("body", ""),
                "author": "unknown",  # DuckDuckGo ne fournit pas l'auteur
                "url": url,
                "created_at": tweet_datetime(external_id).isoformat() if tweet_datetime(external_id) else "",
                "comments": 0,
                "raw_data": item
            })

        print(f"  ✅ X (DuckDuckGo): {len(search_results)} résultats, {len(results)} tweets retenus "
              f"({skipped} sans /status/ ignorés), plus récent: {format_age(newest_tweet(results))}")
        return results

    except Exception as e:
        print(f"  ⚠️ X (DuckDuckGo): Erreur lors de la collecte - {str(e)}")
        # On ne raise pas d'exception pour DuckDuckGo (mode dégradé acceptable)
        return []


def collect_all_platforms(niche_name: str, niche_config: dict, dry_run: bool = False) -> List[Dict[str, Any]]:
    """
    Collecte sur toutes les plateformes pour une niche donnée.
    Gestion d'erreurs isolée : si une plateforme échoue, les autres continuent.
    """
    if dry_run:
        print(f"\n🧪 Mode DRY-RUN: Simulation de collecte pour '{niche_name}'")
        return _generate_demo_data(niche_name)

    all_results = []

    # TikTok (seulement si actif, voir config.ENABLED_PLATFORMS)
    tiktok_keywords = niche_config["keywords"][:2] if config.platform_enabled("tiktok") else []
    for keyword in tiktok_keywords:  # Limite à 2 mots-clés pour économiser
        try:
            results = scrape_tiktok(keyword)
            all_results.extend(results)
            time.sleep(2)  # Rate limiting basique
        except Exception as e:
            print(f"  ❌ TikTok échoué pour '{keyword}': {str(e)}")
            # Continue avec les autres plateformes

    # Instagram (seulement si actif)
    if config.platform_enabled("instagram"):
        try:
            results = scrape_instagram(niche_config["instagram_hashtags"])
            all_results.extend(results)
            time.sleep(2)
        except Exception as e:
            print(f"  ❌ Instagram échoué: {str(e)}")

    # X/Twitter
    x_keywords = niche_config["keywords"][:2] if config.platform_enabled("x") else []
    for keyword in x_keywords:
        try:
            if config.USE_APIFY_X:
                results = scrape_x_apify(keyword)
            else:
                results = scrape_x_duckduckgo(keyword)

            all_results.extend(results)
            time.sleep(2)
        except Exception as e:
            print(f"  ❌ X échoué pour '{keyword}': {str(e)}")

    print(f"  📊 Total collecté pour '{niche_name}': {len(all_results)} posts")
    return all_results


def _generate_demo_data(niche_name: str) -> List[Dict[str, Any]]:
    """Génère des données de démonstration pour le mode --dry-run (aucun appel réseau)."""
    demo_posts = [
        {
            "id": "x:1000000000000000001",
            "platform": "X",
            "text": "What's the best alternative to Notion AI? Need something for my team that's not so expensive. Any recommendations?",
            "author": "demo_user_1",
            "url": "https://x.com/demo/status/1000000000000000001",
            "created_at": "",
            "comments": 15
        },
        {
            "id": "x:1000000000000000002",
            "platform": "X",
            "text": "Quel logiciel pour faire mes factures en freelance ? Mon outil actuel est devenu trop cher.",
            "author": "demo_user_2",
            "url": "https://x.com/demo/status/1000000000000000002",
            "created_at": "",
            "comments": 4
        },
        {
            "id": "x:1000000000000000003",
            "platform": "X",
            "text": "Looking for a tool to schedule posts on X and LinkedIn, Buffer is too expensive for a solo founder.",
            "author": "demo_user_3",
            "url": "https://x.com/demo/status/1000000000000000003",
            "created_at": "",
            "comments": 7
        }
    ]

    print(f"  🧪 Généré {len(demo_posts)} posts de démonstration")
    return demo_posts


if __name__ == "__main__":
    # Test du scraper en mode dry-run
    print("Test du scraper en mode dry-run...")
    test_niche = {
        "keywords": ["test"],
        "instagram_hashtags": ["test"]
    }
    results = collect_all_platforms("Test Niche", test_niche, dry_run=True)
    print(f"\n✅ Test terminé: {len(results)} résultats générés")

~~~~

## `tests/conftest.py`

~~~~python
"""
Fixtures communes.

- Chaque test tourne sur une base SQLite temporaire (jamais le vrai leads.db).
- Le réseau est bloqué: requests, DuckDuckGo et google-genai lèvent une erreur
  si un test oublie de les simuler.
- En fin de session, on vérifie que le vrai leads.db n'a pas bougé.
"""
import hashlib
import os
import sys
import threading

import pytest

# Avant tout import du projet: config.py appelle load_dotenv() à l'import.
# Les tests ne doivent jamais charger les vraies clés de .env.
import dotenv
dotenv.load_dotenv = lambda *args, **kwargs: False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

REAL_DB = os.path.join(ROOT, "leads.db")


def _fingerprint(path):
    if not os.path.exists(path):
        return None
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest(), os.path.getmtime(path)


@pytest.fixture(scope="session", autouse=True)
def real_db_untouched():
    before = _fingerprint(REAL_DB)
    yield
    assert _fingerprint(REAL_DB) == before, "Un test a modifié le vrai leads.db"


class NetworkBlocked(AssertionError):
    pass


def _blocked(*args, **kwargs):
    raise NetworkBlocked(f"Appel réseau interdit en test: {args[:1]}")


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    import config
    import database
    import ai_qualifier

    # Clés factices: jamais les vraies clés de .env (ni relecture de .env)
    import dotenv
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    for var in ("GROQ_API_KEY", "GEMINI_API_KEY", "DEEPSEEK_API_KEY"):
        monkeypatch.setenv(var, "test-key")
    for var in ("FILTER_PROVIDERS", "QUALIFIER_PROVIDERS", "AUDITOR_PROVIDERS", "GEMINI_MODEL"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(config, "APIFY_TOKEN", "")

    db_path = str(tmp_path / "test_leads.db")
    monkeypatch.setattr(config, "DB_PATH", db_path)
    monkeypatch.setattr(database, "_thread_local", threading.local())
    monkeypatch.setattr(ai_qualifier, "_llm_client", None)

    # Réseau bloqué
    import requests
    monkeypatch.setattr(requests, "post", _blocked)
    monkeypatch.setattr(requests, "get", _blocked)
    monkeypatch.setattr(requests.Session, "request", _blocked)
    import scrapers
    monkeypatch.setattr(scrapers, "DDGS", _blocked)
    monkeypatch.setattr(config, "DDG_RETRY_PAUSE", 0)
    import llm_client
    monkeypatch.setattr(llm_client.genai, "Client", _blocked)

    # Pas d'attente réelle
    import time
    monkeypatch.setattr(time, "sleep", lambda *_: None)

    yield db_path

~~~~

## `tests/mutation_check.py`

~~~~python
"""
Contrôle par mutation des tests de non-régression.

Pour chaque correction, on annule le correctif (« mutation ») dans une COPIE
du dépôt placée dans un dossier temporaire, puis on lance le test associé:
il doit échouer. Les fichiers du dépôt ne sont jamais modifiés.

Usage: python tests/mutation_check.py
Code de sortie 0 si toutes les mutations sont détectées (et la copie
non mutée passe), 1 sinon.
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (nom, fichier, texte d'origine, texte muté, tests à lancer)
MUTATIONS = [
    # google-genai, validation stricte, un seul nouvel essai, modèles par défaut
    ("pas de nouvel essai", "llm_client.py",
     "for attempt in (1, 2):", "for attempt in (1,):", "tests/test_llm_client.py"),
    ("deux nouveaux essais", "llm_client.py",
     "for attempt in (1, 2):", "for attempt in (1, 2, 3):", "tests/test_llm_client.py"),
    ("validation non stricte", "llm_client.py",
     "model_config = ConfigDict(strict=True)", "model_config = ConfigDict(strict=False)",
     "tests/test_llm_client.py"),
    ("sans response_schema", "llm_client.py",
     "response_schema=Qualification\n", "response_schema=None\n", "tests/test_llm_client.py"),
    ("ancien modèle FILTER", "llm_client.py",
     '"FILTER": "groq:openai/gpt-oss-20b"', '"FILTER": "groq:llama-3.1-8b-instant"',
     "tests/test_llm_client.py"),
    ("ancien AUDITOR", "llm_client.py",
     '"AUDITOR": "groq:qwen/qwen3.8-27b"', '"AUDITOR": ""', "tests/test_llm_client.py"),
    ("<think> non retiré", "llm_client.py",
     'return re.sub(r"<think>.*?</think>", "", content or "", flags=re.S).strip()',
     'return (content or "").strip()', "tests/test_llm_client.py"),

    # Plafond de coût
    ("prix FILTER remis à 0", "llm_client.py",
     '("groq", "openai/gpt-oss-20b"): (0.075, 0.30),', '("groq", "openai/gpt-oss-20b"): (0.0, 0.0),',
     "tests/test_cost_cap.py"),
    ("prix gpt-oss-120b remis à 0", "llm_client.py",
     '("groq", "openai/gpt-oss-120b"): (0.15, 0.60),', '("groq", "openai/gpt-oss-120b"): (0.0, 0.0),',
     "tests/test_cost_cap.py"),
    ("gpt-oss-120b absent de la table", "llm_client.py",
     '    ("groq", "openai/gpt-oss-120b"): (0.15, 0.60),\n', "", "tests/test_cost_cap.py"),
    ("modèle sans prix compté à 0", "llm_client.py",
     "price = MODEL_PRICES_PER_M.get((provider_name, model_name))",
     "price = MODEL_PRICES_PER_M.get((provider_name, model_name), (0.0, 0.0))", "tests/test_cost_cap.py"),
    ("réflexion Gemini non comptée", "llm_client.py",
     '+ (getattr(usage, "thoughts_token_count", None) or 0)', "+ 0", "tests/test_cost_cap.py"),
    ("raisonnement séparé non compté", "llm_client.py",
     "return prompt_tokens, max(completion_tokens, total - prompt_tokens)",
     "return prompt_tokens, completion_tokens", "tests/test_cost_cap.py"),
    ("démarrage non vérifié", "radar.py",
     "    # Prix des modèles vérifiés avant tout appel (fail closed)\n    try:\n        client = ai_qualifier.init_llm_client()\n",
     "    # Prix des modèles vérifiés avant tout appel (fail closed)\n    try:\n        client = type('C', (), {'max_cost_per_run': '?'})()\n",
     "tests/test_cost_cap.py"),

    # X uniquement
    ("TikTok toujours actif", "radar.py",
     'if config.platform_enabled("tiktok") and has_apify:', "if True:", "tests/test_platforms.py"),
    ("défaut toutes plateformes", "config.py",
     '(os.getenv("ENABLED_PLATFORMS") or "x")', '(os.getenv("ENABLED_PLATFORMS") or "x,tiktok,instagram")',
     "tests/test_platforms.py"),

    # Sans token Apify
    ("Instagram sans token", "radar.py",
     """        elif (query_item["type"] == "instagram_hashtags" and config.platform_enabled("instagram")
              and has_apify):""",
     """        elif query_item["type"] == "instagram_hashtags" and config.platform_enabled("instagram"):""",
     "tests/test_apify_absent.py"),
    ("X via Apify sans token", "radar.py",
     "if config.USE_APIFY_X and has_apify:", "if config.USE_APIFY_X:", "tests/test_apify_absent.py"),
    ("pas de log Apify", "radar.py",
     "    if not dry_run:\n        log_apify_status()\n", "", "tests/test_apify_absent.py"),
    ("alias APIFY_API_TOKEN ignoré", "config.py",
     'os.getenv("APIFY_TOKEN") or os.getenv("APIFY_API_TOKEN") or ""', 'os.getenv("APIFY_TOKEN") or ""',
     "tests/test_apify_absent.py"),

    # Niche unique et prompt
    ("requête manquante", "config.py",
     '            "trop cher",\n', "", "tests/test_niche.py"),
    ("MIN_SCORE à 7", "config.py",
     'MIN_SCORE = int(os.getenv("MIN_SCORE") or "5")', 'MIN_SCORE = int(os.getenv("MIN_SCORE") or "7")',
     "tests/test_niche.py"),
    ("monetization_type libre", "llm_client.py",
     """monetization_type: Literal["Recommandation d'outil", "Prestation"]""", "monetization_type: str",
     "tests/test_niche.py"),
    ("requête prestation manquante", "config.py",
     '            "looking for a freelancer",\n', "", "tests/test_niche.py"),
    ("FILTER refuse les prestataires", "llm_client.py",
     "ou la recherche d'un prestataire, d'un freelance,",
     "(recherche d'un prestataire = 'non'), d'un freelance,",
     "tests/test_niche.py"),
    ("QUALIFIER sans type Prestation", "llm_client.py",
     "ROUTE « Prestation »:", "ROUTE « Autre »:", "tests/test_niche.py"),

    # Brouillons honnêtes, profil et routes
    ("liste d'interdits réduite", "llm_client.py",
     'BANNED_DRAFT_PHRASES = ("years of experience", "années d\'expérience", "notre équipe",\n                        "our team", "agence")',
     'BANNED_DRAFT_PHRASES = ("years of experience",)', "tests/test_drafts.py"),
    ("contrôle d'honnêteté désactivé", "llm_client.py",
     "        if problem:\n            raise ValueError(problem)", "        if False:\n            raise ValueError(problem)",
     "tests/test_drafts.py"),
    ("DM non contrôlé", "llm_client.py",
     "draft_problem(self.monetization_type, self.suggested_reply, self.dm_closing_script)",
     "draft_problem(self.monetization_type, self.suggested_reply)", "tests/test_drafts.py"),
    ("apostrophe typographique ignorée", "llm_client.py",
     'text = " ".join(drafts).lower().replace("\\u2019", "\'")', 'text = " ".join(drafts).lower()', "tests/test_drafts.py"),
    ("offre de service dans une recommandation", "llm_client.py",
     "    if monetization_type == \"Recommandation d'outil\":\n        for phrase in SERVICE_OFFER_PHRASES:",
     "    if False:\n        for phrase in SERVICE_OFFER_PHRASES:", "tests/test_drafts.py"),
    ("profil absent du prompt", "llm_client.py",
     "SON PROFIL, et rien d'autre: {config.USER_PROFILE}.", "SON PROFIL, et rien d'autre: tout.",
     "tests/test_niche.py"),
    ("monteur vidéo routé en Prestation", "llm_client.py",
     "- OU l'auteur cherche un monteur vidéo, un designer ou un rédacteur: ce n'est PAS le profil.",
     "- OU l'auteur cherche un monteur vidéo: « Prestation ».", "tests/test_niche.py"),
    ("requête du profil manquante", "config.py",
     '            "need a scraper",\n', "", "tests/test_niche.py"),

    # Rapport par requête
    ("coût par requête nul", "ai_qualifier.py",
     'stat["cost"] = client.total_cost - cost_before', 'stat["cost"] = 0.0', "tests/test_query_report.py"),
    ("alertes par requête non comptées", "radar.py",
     '_query_stat(opp.get("query", "?"))["alerts"] += 1', "pass", "tests/test_query_report.py"),
    ("DDG par requête non compté", "radar.py",
     'stat["ddg"] += scrapers.RUN_STATS["ddg_results"] - ddg_before', "pass", "tests/test_query_report.py"),

    # Identifiants X
    ("repli ddg_<index>", "scrapers.py",
     "            # (profil, recherche, hashtag... ne sont pas des tweets)\n"
     "            url = item.get(\"href\", \"\")\n"
     "            external_id = x_external_id(url)\n",
     "            # (profil, recherche, hashtag... ne sont pas des tweets)\n"
     "            url = item.get(\"href\", \"\")\n"
     "            external_id = x_external_id(url) or f\"x_ddg_{len(results)}\"\n",
     "tests/test_x_ids.py"),
    ("préfixe x_", "scrapers.py",
     'return f"x:{match.group(1)}" if match else None',
     'return f"x_{match.group(1)}" if match else None', "tests/test_x_ids.py"),

    # Dry-run
    ("dry-run sur la vraie base", "radar.py",
     'config.DB_PATH = os.path.join(tmpdir, "dry_run_leads.db")', "pass", "tests/test_dry_run.py"),
    ("dry-run appelle les LLM", "ai_qualifier.py",
     "            if dry_run:\n                result = demo_qualification",
     "            if False:\n                result = demo_qualification", "tests/test_dry_run.py"),
    ("dry-run envoie Telegram", "radar.py",
     "if to_notify and dry_run:", "if False:", "tests/test_dry_run.py"),

    # Réponses illisibles = erreur
    ("illisible lu comme non", "llm_client.py",
     "    if not match:\n        return None\n    return match.group(1).lower()",
     "    if not match:\n        return False\n    return match.group(1).lower()",
     "tests/test_unreadable_answers.py"),
    ("FILTER: illisible accepté", "llm_client.py",
     "            if is_opportunity is None:\n                # Réponse vide",
     "            if False:\n                # Réponse vide", "tests/test_unreadable_answers.py"),
    ("QUALIFIER: échec marqué vu", "ai_qualifier.py",
     '            print(f"  ❌ QUALIFIER échec")\n',
     '            print(f"  ❌ QUALIFIER échec")\n            seen("error")\n',
     "tests/test_unreadable_answers.py"),

    # Posts déjà vus
    ("vus ignorés", "ai_qualifier.py",
     "if post_id and (database.is_seen(post_id) or database.opportunity_exists(post_id)):",
     "if post_id and database.opportunity_exists(post_id):", "tests/test_seen_posts.py"),
    ("rejet FILTER non mémorisé", "ai_qualifier.py",
     'seen("rejected_filter", reason)', "pass", "tests/test_seen_posts.py"),
    ("erreur mémorisée", "ai_qualifier.py",
     '            print(f"  ❌ FILTER échec (erreur)")\n',
     '            print(f"  ❌ FILTER échec (erreur)")\n            seen("error")\n',
     "tests/test_seen_posts.py"),

    # Telegram
    ("toutes marquées notifiées", "radar.py",
     'sent=opp["db_id"] in sent_ids)', "sent=True)", "tests/test_telegram.py"),
    ("ok:false accepté", "notifier.py",
     'body.get("ok") is not True', "False", "tests/test_telegram.py"),

    # Renvoi des alertes ratées
    ("renvois sans limite SQL", "database.py",
     "AND notify_attempts >= 1 AND notify_attempts <= ?", "AND notify_attempts >= 1 AND notify_attempts <= ? + 1",
     "tests/test_alert_retry.py"),
    ("abandon trop tard", "radar.py",
     "elif retry_number >= max_retries:", "elif retry_number > max_retries:", "tests/test_alert_retry.py"),
    ("abandon non marqué", "radar.py",
     '            database.mark_alert_abandoned(opp["id"])\n', "", "tests/test_alert_retry.py"),
    ("pas de renvoi", "radar.py",
     "total_resent = 0 if dry_run else retry_failed_alerts()", "total_resent = 0",
     "tests/test_alert_retry.py"),
    ("tentative comptée sans Telegram", "radar.py",
     "elif to_notify and not notifier.telegram_configured():", "elif False:",
     "tests/test_alert_retry.py"),

    # Tableau de bord
    ("href non filtré", "dashboard.py",
     "{{ opp.url|safe_url }}", "{{ opp.url }}", "tests/test_dashboard.py"),
    ("onclick avec template literal", "dashboard.py",
     'data-kind="reply" data-text="{{ opp.suggested_reply }}"',
     "onclick=\"copyToClipboard('reply', `{{ opp.suggested_reply }}`)\"", "tests/test_dashboard.py"),
    ("nan/inf acceptés", "dashboard.py",
     "if not math.isfinite(number) or number < 0:", "if number < 0:", "tests/test_dashboard.py"),
    ("somme avec inf", "database.py",
     "COALESCE(SUM(CASE WHEN revenue >= 0 AND revenue < 1e300\n                                  THEN revenue END), 0)",
     "COALESCE(SUM(revenue), 0)", "tests/test_dashboard.py"),
    ("affichage brut du revenu", "dashboard.py",
     'value="{{ opp.revenue|money }}"', 'value="{{ opp.revenue }}"', "tests/test_dashboard.py"),

    # ddgs: un appel par moteur valide, dans l'ordre; passage vide rejoué
    ("tous les moteurs dans un seul appel", "scrapers.py",
     "                    backend=engine,", "                    backend=config.DDG_BACKENDS,",
     "tests/test_ddg_backends.py"),
    ("ancienne liste de moteurs", "config.py",
     '"yahoo,duckduckgo,brave,startpage,mojeek"', '"duckduckgo,bing,brave,google,mojeek,yahoo,yandex"',
     "tests/test_ddg_backends.py"),
    ("noms de moteurs inconnus transmis", "scrapers.py",
     "    engines = [e for e in wanted if e in DDG_VALID_ENGINES]", "    engines = wanted",
     "tests/test_ddg_backends.py"),
    ("pas de repli sans moteur valide", "scrapers.py",
     '        engines = ["yahoo"]\n', '        engines = ["auto"]\n', "tests/test_ddg_backends.py"),
    ("premier moteur en échec = requête perdue", "scrapers.py",
     "                errors.append(f\"{engine}: {type(e).__name__}: {str(e)[:120]}\")\n            continue",
     "                errors.append(f\"{engine}: {type(e).__name__}: {str(e)[:120]}\")\n            break",
     "tests/test_ddg_backends.py"),
    ("résultats des moteurs non fusionnés", "scrapers.py",
     "        if len(merged) >= limit:\n            break", "        if merged:\n            break",
     "tests/test_ddg_backends.py"),
    ("pas d'arrêt à 30", "scrapers.py",
     "        if len(merged) >= limit:\n            break", "        pass", "tests/test_ddg_backends.py"),
    ("passage vide non rejoué", "scrapers.py",
     "    for attempt in range(retries + 1):", "    for attempt in range(1):", "tests/test_ddg_backends.py"),
    ("un nouvel essai de trop", "scrapers.py",
     "    for attempt in range(retries + 1):", "    for attempt in range(retries + 2):",
     "tests/test_ddg_backends.py"),
    ("pas de pause entre les essais", "scrapers.py",
     "            time.sleep(config.DDG_RETRY_PAUSE)\n", "", "tests/test_ddg_backends.py"),
    ("un seul nouvel essai par défaut", "config.py",
     'DDG_EMPTY_RETRIES = int(os.getenv("DDG_EMPTY_RETRIES") or "2")',
     'DDG_EMPTY_RETRIES = int(os.getenv("DDG_EMPTY_RETRIES") or "1")', "tests/test_ddg_backends.py"),
    ("pause nulle par défaut", "config.py",
     'DDG_RETRY_PAUSE = float(os.getenv("DDG_RETRY_PAUSE") or "5")',
     'DDG_RETRY_PAUSE = float(os.getenv("DDG_RETRY_PAUSE") or "0")', "tests/test_ddg_backends.py"),
    ("« No results » compté comme erreur", "scrapers.py",
     "            if str(e) != _NO_RESULTS:\n", "            if True:\n", "tests/test_ddg_backends.py"),
    ("moteur en échec non affiché", "scrapers.py",
     'print(f"    ⚠️ ddgs, moteur en échec (ignoré): {message}")', "pass", "tests/test_ddg_backends.py"),
    ("requête entre guillemets", "scrapers.py",
     'ddgs_query = f"site:x.com {query}"', 'ddgs_query = f\'site:x.com "{query}"\'',
     "tests/test_ddg_backends.py"),
    ("index de rotation brut", "radar.py",
     'rotation_index = int(database.get_state("rotation_index", "0")) % total_queries',
     'rotation_index = int(database.get_state("rotation_index", "0"))', "tests/test_ddg_backends.py"),

    ("fenêtre 24 h", "scrapers.py",
     'timelimit="w",  # 7 derniers jours', 'timelimit="d",', "tests/test_ddg_backends.py"),
    ("15 résultats", "config.py",
     '"duckduckgo": 30', '"duckduckgo": 15', "tests/test_ddg_backends.py"),

    # Mode --explain
    ("--explain autorisé en CI", "radar.py",
     'if os.getenv("GITHUB_ACTIONS") == "true" or os.getenv("CI"):', "if False:", "tests/test_explain.py"),
    ("pseudos affichés", "llm_client.py",
     'text = _HANDLE_RE.sub("@…", text)', "text = text", "tests/test_explain.py"),
    ("liens affichés", "llm_client.py",
     'text = _LINK_RE.sub("[lien]", text or "")', 'text = text or ""', "tests/test_explain.py"),
    ("verdict sur un autre texte", "radar.py",
     "verdict = client.filter(text)", "verdict = client.filter(excerpt)", "tests/test_explain.py"),
    ("extrait de 100 caractères", "radar.py",
     'excerpt = sanitize_for_display(post.get("text", ""))[:200]',
     'excerpt = sanitize_for_display(post.get("text", ""))[:100]', "tests/test_explain.py"),
    ("justification absente", "radar.py",
     "reason = client.explain_filter(text, verdict)", "reason = None", "tests/test_explain.py"),
    ("doublons non retirés", "radar.py",
     'if post["id"] not in seen_ids:', "if True:", "tests/test_explain.py"),

    # Garde-fou de l'AUDITOR (« À vérifier »)
    ("alerte malgré « À vérifier »", "radar.py",
     'if opp["score"] >= config.MIN_SCORE and not opp["review_reason"]',
     'if opp["score"] >= config.MIN_SCORE', "tests/test_audit_gate.py"),
    ("audit < 5 accepté", "ai_qualifier.py",
     "if audit < config.AUDIT_MIN_SCORE:", "if False:", "tests/test_audit_gate.py"),
    ("écart de 4 accepté", "ai_qualifier.py",
     "if gap >= config.AUDIT_MAX_GAP:", "if gap > config.AUDIT_MAX_GAP:", "tests/test_audit_gate.py"),
    ("audit en échec accepté", "ai_qualifier.py",
     'if audit is None or opp.get("confidence") in (None, "unknown"):', "if audit is None:",
     "tests/test_audit_gate.py"),
    ("statut « À vérifier » non stocké", "radar.py",
     'status=config.REVIEW_STATUS if reason else "Nouveau",', 'status="Nouveau",', "tests/test_audit_gate.py"),
    ("« À vérifier » renvoyé", "database.py",
     "\n              AND status != 'À vérifier'", "", "tests/test_audit_gate.py"),
    ("statut refusé par le tableau de bord", "dashboard.py",
     "ALLOWED_STATUSES = ['Nouveau', 'À vérifier',", "ALLOWED_STATUSES = ['Nouveau',", "tests/test_audit_gate.py"),
    ("seuil d'audit à 4", "config.py",
     'AUDIT_MIN_SCORE = int(os.getenv("AUDIT_MIN_SCORE") or "5")',
     'AUDIT_MIN_SCORE = int(os.getenv("AUDIT_MIN_SCORE") or "4")', "tests/test_audit_gate.py"),

    # Cohérence du QUALIFIER, raisons, « À vérifier » forcé, priorité, Shopify
    ("cohérence non vérifiée", "llm_client.py",
     "        if not self.is_opportunity and self.score > 4:", "        if False:", "tests/test_verdict_reasons.py"),
    ("non-opportunité tolérée à 5", "llm_client.py",
     "        if not self.is_opportunity and self.score > 4:", "        if not self.is_opportunity and self.score > 5:", "tests/test_verdict_reasons.py"),
    ("seuil « À vérifier » à 8", "llm_client.py",
     'if not data["is_opportunity"] and data["score"] >= 6:', 'if not data["is_opportunity"] and data["score"] >= 8:', "tests/test_verdict_reasons.py"),
    ("réponse incohérente oubliée", "llm_client.py",
     "                inconsistent = inconsistent_high_score(response.content) or inconsistent", "                pass", "tests/test_verdict_reasons.py"),
    ("incohérent rejeté définitivement", "ai_qualifier.py",
     '        if result.get("inconsistent"):', "        if False:", "tests/test_verdict_reasons.py"),
    ("raison « À vérifier » perdue", "ai_qualifier.py",
     '    if opp.get("forced_review"):\n        return opp["forced_review"]\n', "", "tests/test_verdict_reasons.py"),
    ("raison non stockée dans seen_posts", "ai_qualifier.py",
     "database.mark_seen(post_id, verdict, llm_client.short_reason(reason) or None)",
     "database.mark_seen(post_id, verdict)", "tests/test_verdict_reasons.py"),
    ("raison non nettoyée", "llm_client.py",
     '    return sanitize_for_display(text or "")[:REASON_MAX]', '    return (text or "")[:REASON_MAX]', "tests/test_verdict_reasons.py"),
    ("raison non tronquée", "llm_client.py", "REASON_MAX = 120", "REASON_MAX = 1000", "tests/test_verdict_reasons.py"),
    ("raison du FILTER perdue", "llm_client.py",
     "            self.last_filter_reason = filter_reason(response.content)", '            self.last_filter_reason = ""', "tests/test_verdict_reasons.py"),
    ("log « Score trop faible »", "ai_qualifier.py",
     """print(f"  ❌ QUALIFIER: rejeté ({score}/10) — {reason or 'sans raison donnée'}")""",
     'print(f"  ❌ Score trop faible ({score}/10)")', "tests/test_verdict_reasons.py"),
    ("raison absente du schéma", "llm_client.py",
     "    reason: str = Field(min_length=1)", '    reason: str = ""', "tests/test_verdict_reasons.py"),
    ("review_reason non stocké", "radar.py", "                    review_reason=reason,\n", "", "tests/test_verdict_reasons.py"),
    ("migration seen_posts.reason absente", "database.py",
     'conn.execute("ALTER TABLE seen_posts ADD COLUMN reason TEXT")', "pass", "tests/test_verdict_reasons.py"),
    ("rejet noté >= 6 sans requête", "ai_qualifier.py",
     '                reject["query"] = stat["query"]', "                pass", "tests/test_verdict_reasons.py"),
    ("requêtes prioritaires ignorées", "radar.py",
     '    priority = [{**by_keyword[k], "priority": True} for k in wanted if k in by_keyword][:count]',
     "    priority = []", "tests/test_verdict_reasons.py"),
    ("requêtes prioritaires jamais consommées", "radar.py",
     '        database.set_state("priority_queries", "[]")\n', "", "tests/test_verdict_reasons.py"),
    ("rotation avancée par les prioritaires", "radar.py",
     "new_index = (rotation_index + rotation_slots) % total_queries",
     "new_index = (rotation_index + queries_to_run) % total_queries", "tests/test_verdict_reasons.py"),
    ("requête Shopify remise", "config.py",
     '            "need a website built",\n', '            "need a website built",\n            "need a shopify developer",\n', "tests/test_verdict_reasons.py"),
    ("FILTER cite Shopify", "llm_client.py",
     '"intégration Stripe, correctif ou création de site, montage vidéo, design, "',
     '"intégration Stripe, correctif ou création de site, Shopify, montage vidéo, design, "', "tests/test_verdict_reasons.py"),

    # Logs du passage
    ("résultats DDG non comptés", "scrapers.py",
     'RUN_STATS["ddg_results"] += len(search_results)', 'RUN_STATS["ddg_results"] += 0',
     "tests/test_run_logs.py"),
    ("tweet le plus ancien", "scrapers.py",
     "return max(dates) if dates else None", "return min(dates) if dates else None",
     "tests/test_run_logs.py"),
]


def tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
    # Tous les fichiers suivis (certains tests lisent .github/workflows/radar.yml)
    return [line for line in out.stdout.splitlines() if line]


def make_copy(dest):
    for rel in tracked_files():
        target = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, rel), target)


def run_tests(cwd, target):
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:warnings", "-p", "no:cacheprovider", target],
        cwd=cwd, capture_output=True, text=True,
    )
    return result.returncode


def main():
    failures = 0
    with tempfile.TemporaryDirectory(prefix="radar-mutation-") as base:
        clean = os.path.join(base, "clean")
        make_copy(clean)
        code = run_tests(clean, "tests")
        print(f"{'OK ' if code == 0 else 'KO '} copie non mutée: tests {'verts' if code == 0 else 'en échec'}")
        if code != 0:
            return 1

        for idx, (name, rel, old, new, target) in enumerate(MUTATIONS, 1):
            work = os.path.join(base, f"m{idx}")
            make_copy(work)
            path = os.path.join(work, rel)
            with open(path, encoding="utf-8") as f:
                source = f.read()
            count = source.count(old)
            if count != 1:
                print(f"KO  [{idx:02d}] {name}: texte d'origine trouvé {count} fois dans {rel}")
                failures += 1
                continue
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(source.replace(old, new))
            killed = run_tests(work, target) != 0
            print(f"{'OK ' if killed else 'KO '} [{idx:02d}] {name} ({rel}) -> "
                  f"{'détectée' if killed else 'NON détectée'} par {target}")
            failures += 0 if killed else 1

    print(f"\n{len(MUTATIONS) - failures}/{len(MUTATIONS)} mutations détectées")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

~~~~

## `tests/test_alert_retry.py`

~~~~python
"""Renvoi des alertes ratées: au plus 3 renvois sur les passages suivants, puis abandon dans les logs."""
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import radar

OPP = {
    "score": 9, "monetization_type": "Recommandation d'outil", "estimated_value": "?",
    "summary": "s", "suggested_reply": "r", "dm_closing_script": "d",
    "is_opportunity": True, "niche": "n", "audit_score": 9, "confidence": "high",
}
POST = {"id": "x:1", "platform": "X", "text": "alternative to Notion?", "author": "a",
        "url": "https://x.com/a/status/1"}


class Telegram:
    """Faux Telegram: répond selon la liste `answers` (True = ok), compte les envois."""
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def post(self, *args, **kwargs):
        self.calls += 1
        ok = self.answers.pop(0) if self.answers else False
        body = {"ok": True} if ok else {"ok": False, "description": "Bad Gateway"}
        return SimpleNamespace(status_code=200 if ok else 502, json=lambda: body)


@pytest.fixture
def runs(monkeypatch):
    """Premier passage: un post nouveau. Passages suivants: rien de nouveau."""
    state = {"run": 0}
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)

    def collect(queries):
        state["run"] += 1
        return [dict(POST)] if state["run"] == 1 else []

    monkeypatch.setattr(radar, "collect_queries", collect)
    monkeypatch.setattr(ai_qualifier, "process_posts_batch",
                        lambda posts, niche_name, dry_run=False: [{**p, **OPP} for p in posts])

    def run_once():
        radar.run_radar(dry_run=False)
    return run_once


def _row(db):
    with sqlite3.connect(db) as conn:
        return conn.execute("SELECT notified, notify_attempts FROM opportunities").fetchone()


def test_failed_alert_is_retried_3_times_then_abandoned(monkeypatch, runs, isolated, capsys):
    telegram = Telegram([False] * 10)
    monkeypatch.setattr(requests, "post", telegram.post)

    runs()                        # envoi initial en échec
    assert telegram.calls == 1 and _row(isolated) == (0, 1)
    for expected in (2, 3, 4):    # renvois 1/3, 2/3, 3/3
        runs()
        assert telegram.calls == expected
    assert _row(isolated) == (-1, 4)
    assert "Alerte #1 abandonnée: 4 tentatives en échec (envoi initial + 3 renvois)" in capsys.readouterr().out

    runs()                        # plus aucun renvoi
    runs()
    assert telegram.calls == 4


def test_retry_success_marks_sent_and_stops(monkeypatch, runs, isolated, capsys):
    telegram = Telegram([False, False, True])
    monkeypatch.setattr(requests, "post", telegram.post)

    runs()
    runs()
    runs()                        # renvoi 2/3 accepté
    assert _row(isolated) == (1, 3)
    assert "Alerte #1 envoyée au renvoi 2/3" in capsys.readouterr().out
    runs()
    assert telegram.calls == 3


def test_first_send_ok_is_never_retried(monkeypatch, runs, isolated):
    telegram = Telegram([True])
    monkeypatch.setattr(requests, "post", telegram.post)
    runs()
    runs()
    assert telegram.calls == 1
    assert _row(isolated) == (1, 1)


def test_no_attempt_counted_when_telegram_not_configured(monkeypatch, runs, isolated):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    telegram = Telegram([])
    monkeypatch.setattr(requests, "post", telegram.post)
    runs()
    runs()
    assert telegram.calls == 0
    assert _row(isolated) == (0, 0)


def test_retry_query_respects_the_limit_even_without_abandon_flag(isolated):
    """Garde-fou SQL: une alerte à 4 tentatives (1 + 3 renvois) n'est plus
    proposée, même si elle n'a pas été marquée abandonnée (arrêt du programme
    entre la tentative et l'abandon, ou MAX_ALERT_RETRIES abaissé)."""
    import database
    database.init_database()
    ids = []
    for i in range(1, 6):
        ids.append(database.insert_opportunity(
            external_id=f"x:{i}", platform="X", niche="n", score=9,
            monetization_type="m", estimated_value="?", original_text="t",
            summary="s", suggested_reply="r", dm_closing_script="d",
            url=f"https://x.com/a/status/{i}"))
    with sqlite3.connect(isolated) as conn:
        for opp_id, attempts in zip(ids, (0, 1, 3, 4, 5)):
            conn.execute("UPDATE opportunities SET notify_attempts = ? WHERE id = ?", (attempts, opp_id))
    got = [row["notify_attempts"] for row in database.get_alerts_to_retry(min_score=7, max_retries=3)]
    assert got == [1, 3]

~~~~

## `tests/test_apify_absent.py`

~~~~python
"""Sans token Apify: les sources Apify sont sautées, c'est écrit dans les logs, rien ne plante."""
import ai_qualifier
import config
import radar
import scrapers


def _spies(monkeypatch):
    calls = []
    for name in ("scrape_tiktok", "scrape_instagram", "scrape_x_apify", "scrape_x_duckduckgo"):
        def fake(*args, _name=name, **kwargs):
            calls.append(_name)
            return []
        monkeypatch.setattr(scrapers, name, fake)
    return calls


def test_no_apify_token_skips_apify_sources_and_says_so(monkeypatch, capsys):
    assert config.APIFY_TOKEN == ""  # conftest
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "tiktok", "instagram"})
    monkeypatch.setattr(config, "USE_APIFY_X", True)
    # toutes les requêtes de la rotation, y compris celle des hashtags Instagram
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 9)
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    calls = _spies(monkeypatch)

    radar.run_radar(dry_run=False)  # ne doit pas lever

    out = capsys.readouterr().out
    assert set(calls) == {"scrape_x_duckduckgo"}
    assert "Apify: aucun token" in out
    assert "tiktok, instagram, x (Apify, remplacé par DuckDuckGo)" in out
    assert "RAPPORT FINAL" in out


def test_default_x_only_run_without_apify(monkeypatch, capsys):
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    calls = _spies(monkeypatch)
    radar.run_radar(dry_run=False)
    out = capsys.readouterr().out
    assert set(calls) == {"scrape_x_duckduckgo"}
    assert "Apify: aucun token" in out


def test_apify_api_token_name_is_accepted(monkeypatch):
    import importlib
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    monkeypatch.setenv("APIFY_API_TOKEN", "from-alias")
    reloaded = importlib.reload(config)
    try:
        assert reloaded.APIFY_TOKEN == "from-alias"
    finally:
        monkeypatch.delenv("APIFY_API_TOKEN")
        importlib.reload(config)

~~~~

## `tests/test_audit_gate.py`

~~~~python
"""Garde-fou de l'AUDITOR: pas d'alerte si audit < 5, écart >= 4 points ou audit absent;
l'opportunité est stockée « À vérifier » et visible dans le tableau de bord."""
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import dashboard
import database
import radar

BASE = {
    "monetization_type": "Prestation", "estimated_value": "?", "summary": "s",
    "suggested_reply": "r", "dm_closing_script": "d", "is_opportunity": True, "niche": "n",
}


@pytest.mark.parametrize("score,audit,confidence,blocked", [
    (6, 1, "low", True),       # opportunité #9 du 2026-11-23
    (8, 4, "low", True),       # audit < 5
    (9, 5, "low", True),       # écart de 4
    (5, 9, "low", True),       # écart de 4 dans l'autre sens
    (8, 5, "low", False),      # écart de 3, audit 5
    (5, 5, "high", False),
    (8, 8, "unknown", True),   # audit en échec: audit() recopie le score du QUALIFIER
    (8, None, None, True),     # pas d'audit
])
def test_review_reason(score, audit, confidence, blocked):
    reason = ai_qualifier.review_reason({"score": score, "audit_score": audit, "confidence": confidence})
    assert bool(reason) is blocked


def test_defaults():
    assert (config.AUDIT_MIN_SCORE, config.AUDIT_MAX_GAP, config.REVIEW_STATUS) == (5, 4, "À vérifier")


@pytest.fixture
def run_with(monkeypatch):
    sent = []

    def fake_post(url, json=None, **kwargs):
        sent.append(json["text"])
        return SimpleNamespace(status_code=200, json=lambda: {"ok": True})

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "c")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)

    def run(opps):
        posts = [{"id": f"x:{i}", "platform": "X", "text": f"t{i}", "author": "a",
                  "url": f"https://x.com/a/status/{i}", "query": "q"} for i in range(len(opps))]
        monkeypatch.setattr(radar, "collect_queries", lambda queries: [dict(p) for p in posts])
        monkeypatch.setattr(ai_qualifier, "process_posts_batch",
                            lambda posts, niche_name, dry_run=False: [{**p, **BASE, **o} for p, o in zip(posts, opps)])
        radar.run_radar(dry_run=False)
        return sent
    return run


def _rows(db):
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "SELECT external_id, status, notified, notify_attempts FROM opportunities ORDER BY id").fetchall()


def test_low_audit_is_stored_for_review_without_alert(run_with, isolated, capsys):
    sent = run_with([
        {"score": 8, "audit_score": 8, "confidence": "high"},
        {"score": 6, "audit_score": 1, "confidence": "low"},
    ])
    assert len(sent) == 1
    assert _rows(isolated) == [("x:0", "Nouveau", 1, 1), ("x:1", "À vérifier", 0, 0)]
    out = capsys.readouterr().out
    assert "« À vérifier » (audit 1/10 < 5): pas d'alerte Telegram" in out
    assert "🔎 « À vérifier » (sans alerte): 1" in out
    assert database.get_stats()["a_verifier"] == 1


def test_review_opportunity_is_never_retried(run_with, isolated):
    run_with([{"score": 9, "audit_score": 5, "confidence": "low"}])
    with sqlite3.connect(isolated) as conn:   # même si une tentative avait été comptée
        conn.execute("UPDATE opportunities SET notify_attempts = 1")
    assert database.get_alerts_to_retry(config.MIN_SCORE, config.MAX_ALERT_RETRIES) == []


def test_review_status_in_dashboard(run_with, isolated):
    run_with([{"score": 9, "audit_score": 2, "confidence": "low"}])
    client = dashboard.app.test_client()
    html = client.get("/").get_data(as_text=True)
    assert '<option value="À vérifier">À vérifier</option>' in html
    assert "🔎 À vérifier</option>" in html
    assert "À Vérifier" in html
    assert database.get_all_opportunities(status="À vérifier")[0]["external_id"] == "x:0"
    assert "t0" in client.get("/", query_string={"status": "À vérifier"}).get_data(as_text=True)
    assert "t0" not in client.get("/", query_string={"status": "Nouveau"}).get_data(as_text=True)
    opp_id = database.get_all_opportunities()[0]["id"]
    assert client.post(f"/api/opportunity/{opp_id}/status", json={"status": "Nouveau"}).status_code == 200
    assert client.post(f"/api/opportunity/{opp_id}/status", json={"status": "À vérifier"}).status_code == 200

~~~~

## `tests/test_cost_cap.py`

~~~~python
"""Plafond de coût: prix entrée/sortie par modèle, tokens réels, modèle sans prix refusé."""
from types import SimpleNamespace

import pytest

import llm_client
import radar
from llm_client import LLMClient, UnpricedModelError

M = 1_000_000


def test_prices_of_default_models():
    c = LLMClient()
    got = {(p.name, p.model): (p.input_price_per_m, p.output_price_per_m)
           for provs in c.providers.values() for p in provs}
    assert got == {
        ("groq", "openai/gpt-oss-20b"): (0.075, 0.30),
        ("gemini", "gemini-2.5-flash"): (0.30, 2.50),
        ("groq", "qwen/qwen3.8-27b"): (0.80, 4.00),
    }


def _groq(monkeypatch, usage, content="non"):
    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append(json["model"])
        body = {"choices": [{"message": {"content": content}}], "usage": usage}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    return calls


def test_groq_cost_from_real_tokens(monkeypatch):
    _groq(monkeypatch, {"prompt_tokens": M, "completion_tokens": M, "total_tokens": 2 * M,
                        "completion_tokens_details": {"reasoning_tokens": M // 2}})
    c = LLMClient()
    c.filter("alternative to Notion?")
    # reasoning_tokens est inclus dans completion_tokens: pas compté deux fois
    assert c.total_cost == pytest.approx(0.075 + 0.30)


def test_groq_reasoning_billed_separately_is_counted(monkeypatch):
    _groq(monkeypatch, {"prompt_tokens": M, "completion_tokens": 0, "total_tokens": 2 * M})
    c = LLMClient()
    c.filter("alternative to Notion?")
    assert c.total_cost == pytest.approx(0.075 + 0.30)


def test_gemini_thoughts_count_as_output(monkeypatch):
    class FakeModels:
        def generate_content(self, model, contents, config):
            usage = SimpleNamespace(prompt_token_count=M, candidates_token_count=M,
                                    thoughts_token_count=M, total_token_count=3 * M)
            return SimpleNamespace(text="{}", usage_metadata=usage)

    monkeypatch.setattr(llm_client.genai, "Client", lambda api_key: SimpleNamespace(models=FakeModels()))
    c = LLMClient()
    provider = c.providers["qualifier"][0]
    c._call_gemini(provider, "sys", "user", response_schema=None)
    assert c.total_cost == pytest.approx(0.30 + 2 * 2.50)


def test_cap_stops_calls_once_reached(monkeypatch):
    monkeypatch.setenv("MAX_COST_PER_RUN", "0.5")
    calls = _groq(monkeypatch, {"prompt_tokens": M, "completion_tokens": M, "total_tokens": 2 * M})
    c = LLMClient()
    assert c.max_cost_per_run == 0.5
    assert c.filter("post 1") is False          # 0.375 $
    assert c.filter("post 2") is False          # 0.75 $ >= 0.5 $
    assert c.filter("post 3") is None           # plafond: fail closed, sans appel
    assert c.qualify("post 4", "X", "n") is None
    assert len(calls) == 2


@pytest.mark.parametrize("value", ["groq:llama-3.1-8b-instant", "openai:gpt-4o", "gemini:gemini-9", "groq"])
def test_unpriced_model_refused_at_startup(monkeypatch, value):
    monkeypatch.setenv("FILTER_PROVIDERS", value)
    with pytest.raises(UnpricedModelError):
        LLMClient()


def test_radar_refuses_to_start_with_unpriced_model(monkeypatch, capsys):
    monkeypatch.setenv("AUDITOR_PROVIDERS", "groq:qwen/qwen3.6-27b")
    collected = []
    monkeypatch.setattr(radar, "collect_queries", lambda q: collected.append(q) or [])
    with pytest.raises(SystemExit) as exc:
        radar.run_radar(dry_run=False)
    assert exc.value.code == 1
    assert collected == []
    assert "Démarrage refusé" in capsys.readouterr().out


def test_gpt_oss_120b_as_qualifier_is_priced_and_strictly_validated(monkeypatch):
    """QUALIFIER=groq:openai/gpt-oss-120b (Gemini en 402): prix 0.15/0.60, JSON
    validé strictement par Qualification, demandé en mode json_object."""
    import json as _json
    from tests.test_llm_client import VALID
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:openai/gpt-oss-120b")
    seen = []

    def fake_post(url, headers, json, timeout):
        seen.append(json)
        body = {"choices": [{"message": {"content": _json.dumps(VALID)}}],
                "usage": {"prompt_tokens": M, "completion_tokens": M, "total_tokens": 2 * M}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    c = LLMClient()
    q = c.providers["qualifier"][0]
    assert (q.name, q.model, q.input_price_per_m, q.output_price_per_m) == \
        ("groq", "openai/gpt-oss-120b", 0.15, 0.60)
    assert c.qualify("alternative to Zapier?", "X", "n") == VALID
    assert seen[0]["model"] == "openai/gpt-oss-120b"
    assert seen[0]["response_format"] == {"type": "json_object"}
    assert c.total_cost == pytest.approx(0.15 + 0.60)

~~~~

## `tests/test_dashboard.py`

~~~~python
"""Tableau de bord: failles XSS et revenu « nan »."""
import re
import sqlite3
from html.parser import HTMLParser

import pytest

import dashboard
import database

PAYLOAD_JS = "`${alert('tpl')}`'); alert('quote'); ('"


class Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.handlers, self.hrefs, self.scripts, self.tags = [], [], [], []
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for name, value in attrs:
            if name.startswith("on"):
                self.handlers.append(value or "")
            if name == "href":
                self.hrefs.append(value or "")
        self._in_script = tag == "script"

    def handle_endtag(self, tag):
        self._in_script = False

    def handle_data(self, data):
        if self._in_script:
            self.scripts.append(data)


def _insert(**overrides):
    fields = dict(
        external_id="x:1", platform="X", niche="n", score=9,
        monetization_type="Recommandation d'outil", estimated_value="?",
        original_text="texte", summary="résumé", suggested_reply="r",
        dm_closing_script="d", url="https://x.com/a/status/1",
    )
    fields.update(overrides)
    return database.insert_opportunity(**fields)


@pytest.fixture
def client():
    database.init_database()
    return dashboard.app.test_client()


def _page(client):
    response = client.get("/")
    assert response.status_code == 200
    parser = Collector()
    parser.feed(response.get_data(as_text=True))
    return parser, response.get_data(as_text=True)


def test_no_injection_through_reply_dm_or_url(client):
    _insert(
        url="javascript:alert('url')",
        suggested_reply=PAYLOAD_JS,
        dm_closing_script=PAYLOAD_JS,
        summary="<script>alert('summary')</script>",
    )
    parser, html = _page(client)
    assert not any("alert" in h for h in parser.handlers), parser.handlers
    assert not any("alert" in s for s in parser.scripts)
    assert not any(h.strip().lower().startswith("javascript:") for h in parser.hrefs)
    assert "<script>alert('summary')" not in html
    # Le texte reste copiable tel quel via data-text
    assert "data-text=\"`${alert(&#39;tpl&#39;)}`&#39;); alert(&#39;quote&#39;); (&#39;\"" in html


def test_https_url_is_kept(client):
    _insert(url="https://x.com/a/status/1")
    parser, _ = _page(client)
    assert "https://x.com/a/status/1" in parser.hrefs


@pytest.mark.parametrize("raw", [
    '{"revenue": "nan"}',
    '{"revenue": NaN}',
    '{"revenue": "inf"}',
    '{"revenue": Infinity}',
    '{"revenue": -1}',
    '{"revenue": true}',
    '{"revenue": "abc"}',
    '{}',
    'pas du json',
])
def test_invalid_revenue_rejected(client, raw):
    opp_id = _insert()
    response = client.post(f"/api/opportunity/{opp_id}/revenue", data=raw,
                           content_type="application/json")
    assert response.status_code == 400
    assert database.get_all_opportunities()[0]["revenue"] == 0.0


def test_valid_revenue_saved(client):
    opp_id = _insert()
    response = client.post(f"/api/opportunity/{opp_id}/revenue", json={"revenue": "12.5"})
    assert response.status_code == 200
    assert database.get_stats()["total_revenue"] == 12.5


def test_legacy_non_finite_revenue_never_shows_nan_or_inf(client, isolated):
    _insert(external_id="x:1")
    _insert(external_id="x:2")
    with sqlite3.connect(isolated) as conn:
        conn.execute("UPDATE opportunities SET revenue = ? WHERE external_id = 'x:1'", (float("inf"),))
        conn.execute("UPDATE opportunities SET revenue = NULL WHERE external_id = 'x:2'")
    assert database.get_stats()["total_revenue"] == 0
    _, html = _page(client)
    lowered = html.lower()
    assert not re.search(r"\b(nan|inf|infinity|none)\b", lowered)
    assert "0.00 CHF" in html
    assert 'value="none"' not in lowered and 'value="inf"' not in lowered

~~~~

## `tests/test_ddg_backends.py`

~~~~python
"""ddgs: un appel par moteur valide, dans l'ordre configuré; passage vide rejoué;
un moteur ou une requête en échec ne fait pas tomber la collecte; Wikipédia exclu."""
import pytest
from ddgs.exceptions import DDGSException

import config
import database
import radar
import scrapers

TWEET = {"href": "https://x.com/a/status/1861234567890123456", "body": "best tool for invoices?"}
TWEET2 = {"href": "https://x.com/b/status/1861234567890123999", "body": "need a website built"}
ENGINES = ["yahoo", "duckduckgo", "brave", "startpage", "mojeek"]
NONE = DDGSException("No results found.")


class ScriptedDDGS:
    """Chaque appel à text() consomme une action: une liste de résultats ou une exception.
    Actions épuisées = aucun résultat."""
    def __init__(self, actions, calls):
        self.actions, self.calls = actions, calls

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        self.calls.append(kwargs)
        action = self.actions.pop(0) if self.actions else NONE
        if isinstance(action, Exception):
            raise action
        return list(action)


def _install(monkeypatch, actions):
    calls = []
    monkeypatch.setattr(scrapers, "DDGS", lambda: ScriptedDDGS(actions, calls))
    return calls


def test_defaults(monkeypatch):
    import importlib.util
    for var in ("DDG_BACKENDS", "DDG_EMPTY_RETRIES", "DDG_RETRY_PAUSE"):
        monkeypatch.delenv(var, raising=False)
    spec = importlib.util.spec_from_file_location("config_fresh", config.__file__)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)     # .env n'est pas relu (load_dotenv neutralisé)
    assert fresh.DDG_BACKENDS.split(",") == ENGINES
    assert (fresh.DDG_EMPTY_RETRIES, fresh.DDG_RETRY_PAUSE) == (2, 5)
    assert set(ENGINES) <= scrapers.DDG_VALID_ENGINES


def test_one_valid_engine_per_call_in_configured_order(monkeypatch):
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    assert [c["backend"] for c in calls] == ENGINES


def test_unknown_engine_names_are_skipped_never_auto(monkeypatch, capsys):
    """google, bing, yandex n'existent pas en ddgs 9.16: ddgs les sautait en
    silence, et sans nom valide passait en « auto » (Wikipédia d'abord)."""
    monkeypatch.setattr(config, "DDG_BACKENDS", "google,yahoo,bing,wikipedia,yandex")
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("q")
    assert [c["backend"] for c in calls] == ["yahoo"]
    assert "ignoré(s): google, bing, wikipedia, yandex" in capsys.readouterr().out


def test_no_valid_engine_falls_back_to_yahoo(monkeypatch):
    monkeypatch.setattr(config, "DDG_BACKENDS", "google,auto")
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("q")
    assert [c["backend"] for c in calls] == ["yahoo"]


def test_fast_failing_engine_does_not_lose_the_others(monkeypatch, capsys):
    """Ancien bug: ddgs rendait la main au premier moteur en erreur et perdait
    les résultats des autres -> 0 résultat intermittent."""
    _install(monkeypatch, [DDGSException("DNSError"), [TWEET]])
    posts = scrapers.scrape_x_duckduckgo("best tool for")
    assert [p["id"] for p in posts] == ["x:1861234567890123456"]
    assert "moteur en échec (ignoré): yahoo: DDGSException: DNSError" in capsys.readouterr().out


def test_results_of_all_engines_are_merged_and_deduplicated(monkeypatch):
    _install(monkeypatch, [[TWEET], [TWEET, TWEET2], [], [TWEET2]])
    posts = scrapers.scrape_x_duckduckgo("need a website built")
    assert [p["id"] for p in posts] == ["x:1861234567890123456", "x:1861234567890123999"]


def test_stops_once_thirty_results_collected(monkeypatch):
    many = [{"href": f"https://x.com/u/status/{1861234567890000000 + i}", "body": "b"} for i in range(30)]
    calls = _install(monkeypatch, [many, [TWEET2]])
    assert len(scrapers.scrape_x_duckduckgo("q")) == 30
    assert len(calls) == 1


def test_empty_pass_is_retried_after_a_pause(monkeypatch, capsys):
    """Yahoo répond environ 1 fois sur 3: un passage vide est rejoué."""
    monkeypatch.setattr(config, "DDG_RETRY_PAUSE", 5)
    pauses = []
    monkeypatch.setattr(scrapers.time, "sleep", pauses.append)
    calls = _install(monkeypatch, [NONE] * 5 + [[TWEET]])
    posts = scrapers.scrape_x_duckduckgo("too expensive")
    assert len(posts) == 1
    assert len(calls) == 10            # 2 passages complets de 5 moteurs
    assert pauses == [5]
    out = capsys.readouterr().out
    assert "0 résultat, nouvel essai 1/2 dans 5 s" in out
    assert "1 résultat(s) au nouvel essai 1/2" in out


def test_all_engines_in_error_is_retried(monkeypatch, capsys):
    calls = _install(monkeypatch, [DDGSException("boom")] * 5 + [[TWEET]])
    assert len(scrapers.scrape_x_duckduckgo("best tool for")) == 1
    assert len(calls) == 10
    assert "tous les moteurs en échec, nouvel essai 1/2" in capsys.readouterr().out


def test_empty_three_times_is_abandoned_with_clear_log(monkeypatch, capsys):
    calls = _install(monkeypatch, [NONE] * 15 + [[TWEET]])
    assert scrapers.scrape_x_duckduckgo("need a website built") == []
    assert len(calls) == 15            # 1 passage + 2 nouveaux essais
    out = capsys.readouterr().out
    assert "0 résultat après 2 nouvel(s) essai(s), requête abandonnée" in out
    assert "moteur en échec" not in out


def test_one_failing_query_does_not_stop_the_others(monkeypatch):
    _install(monkeypatch, [DDGSException("x")] * 15 + [[TWEET]])
    queries = radar.build_query_list()[:2]
    posts = radar.collect_queries(queries)
    assert [p["id"] for p in posts] == ["x:1861234567890123456"]


@pytest.mark.parametrize("keyword", ["too expensive", "looking for a video editor", "need a website built"])
def test_query_is_site_x_without_quotes(monkeypatch, keyword):
    seen = []
    monkeypatch.setattr(scrapers, "_ddg_text", lambda q: seen.append(q) or [])
    scrapers.scrape_x_duckduckgo(keyword)
    assert seen == [f"site:x.com {keyword}"]


def test_rotation_index_from_older_longer_list_is_normalised(monkeypatch, capsys):
    """Un index 30 enregistré avec une ancienne liste plus longue (ex. 35 requêtes)."""
    import ai_qualifier
    database.init_database()
    database.set_state("rotation_index", "30")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    played = []
    monkeypatch.setattr(radar, "collect_queries", lambda qs: played.extend(q["keyword"] for q in qs) or [])
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])
    radar.run_radar(dry_run=False)
    keywords = [q["keyword"] for q in radar.build_query_list()]
    assert len(keywords) == 24
    assert "2 requêtes sur 24 (index: 6)" in capsys.readouterr().out
    assert played == keywords[6:8]
    assert database.get_state("rotation_index") == "8"


def test_thirty_results_over_seven_days(monkeypatch):
    calls = _install(monkeypatch, [[TWEET]])
    scrapers.scrape_x_duckduckgo("best tool for")
    assert calls[0]["max_results"] == 30
    assert calls[0]["timelimit"] == "w"

~~~~

## `tests/test_drafts.py`

~~~~python
"""Brouillons honnêtes (aucune expérience, équipe ou agence inventée) et routes du profil."""
import json

import pytest

import config
from llm_client import LLMClient, LLMResponse, draft_problem, parse_qualification
from tests.test_llm_client import VALID

SERVICE = {**VALID, "monetization_type": "Prestation", "niche": "Demande de prestation"}


def test_profile():
    assert config.USER_PROFILE == ("Python, scraping, automatisations (Zapier, Make, n8n), "
                                   "intégration Stripe, petits correctifs web")


@pytest.mark.parametrize("phrase", [
    "years of experience", "années d'expérience", "notre équipe", "our team", "agence",
])
@pytest.mark.parametrize("field", ["suggested_reply", "dm_closing_script"])
def test_invented_experience_team_or_agency_is_refused(phrase, field, capsys):
    draft = {**SERVICE, field: f"Bonjour, avec {phrase.upper()} on règle ça vite."}
    assert parse_qualification(json.dumps(draft)) is None
    assert f"brouillon refusé: contient « {phrase} »" in capsys.readouterr().out


def test_curly_apostrophe_is_caught():
    assert draft_problem("Prestation", "Avec 5 années d’expérience en Python")


def test_honest_service_draft_is_accepted():
    draft = {**SERVICE, "suggested_reply": "I can help: I'd write the scraper in Python with requests."}
    assert parse_qualification(json.dumps(draft))["monetization_type"] == "Prestation"


@pytest.mark.parametrize("offer", ["I can help with that", "DM me", "Je peux vous aider", "contactez-moi"])
def test_tool_recommendation_never_offers_services(offer):
    draft = {**VALID, "suggested_reply": f"Try Submagic for captions. {offer}!"}
    assert parse_qualification(json.dumps(draft)) is None


def test_tool_recommendation_without_offer_is_accepted():
    draft = {**VALID, "suggested_reply": "Try OpusClip: it cuts your long video into shorts automatically."}
    assert parse_qualification(json.dumps(draft)) == draft


def test_refused_draft_gets_one_retry_then_next_answer(monkeypatch):
    bad = {**SERVICE, "suggested_reply": "Our team has 10 years of experience."}
    answers = [json.dumps(bad), json.dumps(SERVICE)]
    calls = []

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        calls.append(messages)
        return LLMResponse(content=answers.pop(0), model="m", provider="groq", tokens_used=0, cost_usd=0.0)

    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:openai/gpt-oss-120b")
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    assert LLMClient().qualify("need a scraper for 200 shops", "X", config.SERVICE_NICHE_NAME) == SERVICE
    assert len(calls) == 2

~~~~

## `tests/test_dry_run.py`

~~~~python
"""--dry-run: aucun appel d'API, aucune écriture dans la base configurée (le vrai leads.db)."""
import os

import config
import llm_client
import notifier
import radar
import requests
import scrapers


def _record_all_external_calls(monkeypatch):
    calls = []

    def spy(name):
        def fake(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"appel interdit en dry-run: {name}")
        return fake

    monkeypatch.setattr(requests, "post", spy("requests.post"))
    monkeypatch.setattr(requests, "get", spy("requests.get"))
    monkeypatch.setattr(scrapers, "DDGS", spy("DDGS"))
    monkeypatch.setattr(scrapers, "ApifyClient", spy("ApifyClient"))
    monkeypatch.setattr(llm_client.genai, "Client", spy("genai.Client"))
    monkeypatch.setattr(llm_client.LLMClient, "filter", spy("LLMClient.filter"))
    monkeypatch.setattr(llm_client.LLMClient, "qualify", spy("LLMClient.qualify"))
    monkeypatch.setattr(llm_client.LLMClient, "audit", spy("LLMClient.audit"))
    monkeypatch.setattr(notifier, "send_telegram_notification", spy("telegram"))
    return calls


def test_dry_run_calls_no_api_and_leaves_configured_db_alone(monkeypatch, capsys, isolated):
    configured_db = isolated  # joue le rôle du vrai leads.db
    calls = _record_all_external_calls(monkeypatch)

    radar.run_radar(dry_run=True)

    out = capsys.readouterr().out
    assert calls == []
    assert not os.path.exists(configured_db), "le dry-run a écrit dans la base configurée"
    assert config.DB_PATH == configured_db
    # Le pipeline a bien tourné jusqu'au bout sur la base temporaire
    assert "Nouvelles opportunités: 3" in out
    assert "alerte(s) Telegram simulée(s)" in out

~~~~

## `tests/test_explain.py`

~~~~python
"""Mode --explain: vraie collecte + vrai FILTER, verdict justifié, rien d'écrit ni d'envoyé."""
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import config
import llm_client
import notifier
import radar
import scrapers

EPOCH_MS = 1288834974657


def _snowflake(when):
    return (int(when.timestamp() * 1000) - EPOCH_MS) << 22


class FakeDDGS:
    def __init__(self, results):
        self.results = results

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return list(self.results)


@pytest.fixture
def explain_env(monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("CI", raising=False)
    now = datetime.now(timezone.utc)
    sid = _snowflake(now - timedelta(minutes=15))
    results = [
        {"href": f"https://x.com/alice/status/{sid}",
         "body": "@alice Looking for a tool to track invoices? Try mine: https://promo.example.com/x " + "z" * 300},
        {"href": f"https://x.com/alice/status/{sid}", "body": "doublon du même tweet"},
        {"href": "https://x.com/bob/status/1861234567890123457", "body": "court"},
    ]
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS(results))

    posted = []

    def fake_post(url, headers, json, timeout):
        posted.append((url, json))
        last = json["messages"][-1]["content"]
        content = ("Autopromotion: @alice vend son propre outil sur promo.example.com"
                   if "Justifie ce verdict" in last else "non")
        body = {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    return SimpleNamespace(posted=posted, text=results[0]["body"])


def test_explain_shows_age_excerpt_verdict_and_reason(explain_env, capsys):
    counts = radar.run_explain()
    out = capsys.readouterr().out
    assert counts == {"oui": 0, "non": 1, "erreur": 0, "ignoré": 1}
    assert "il y a 0 h 15 min" in out
    assert "Looking for a tool to track invoices? Try mine:" in out
    assert "❌ non — Autopromotion" in out
    assert "⏭️ ignoré (texte trop court)" in out
    excerpt = re.search(r"« (.*) »", out).group(1)
    assert len(excerpt) == 200


def test_explain_verdict_comes_from_the_real_filter_prompt(explain_env):
    radar.run_explain()
    first_messages = explain_env.posted[0][1]["messages"]
    assert first_messages == llm_client.filter_messages(explain_env.text)


def test_explain_output_has_no_handle_and_no_link(explain_env, capsys):
    radar.run_explain()
    out = capsys.readouterr().out
    assert "@alice" not in out and "@bob" not in out
    # « site:x.com » (opérateur de recherche dans le log de requête) n'est pas un lien
    assert "http" not in out and "x.com/" not in out
    assert not re.search(r"/status/\d", out)
    assert "promo.example.com" not in out


def test_explain_writes_nothing_and_sends_nothing(explain_env, isolated, monkeypatch):
    def no_telegram(*a, **k):
        raise AssertionError("Telegram appelé")
    monkeypatch.setattr(notifier, "send_telegram_notification", no_telegram)
    monkeypatch.setattr(notifier, "notify_new_opportunities", no_telegram)
    radar.run_explain()
    assert not os.path.exists(isolated), "--explain a créé/écrit la base configurée"
    assert config.DB_PATH == isolated
    assert all("api.groq.com" in url for url, _ in explain_env.posted)


@pytest.mark.parametrize("var,value", [("GITHUB_ACTIONS", "true"), ("CI", "1")])
def test_explain_refused_in_ci(monkeypatch, var, value):
    monkeypatch.setenv(var, value)
    monkeypatch.setattr(scrapers, "DDGS", lambda: pytest.fail("collecte lancée en CI"))
    with pytest.raises(SystemExit) as exc:
        radar.run_explain()
    assert exc.value.code == 2


def test_workflow_never_uses_explain():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, ".github", "workflows", "radar.yml"), encoding="utf-8") as f:
        assert "--explain" not in f.read()


def test_cli_flag(monkeypatch):
    called = []
    monkeypatch.setattr(radar, "run_explain", lambda: called.append("explain"))
    monkeypatch.setattr(radar, "run_radar", lambda dry_run=False: called.append("radar"))
    monkeypatch.setattr(sys, "argv", ["radar.py", "--explain"])
    radar.main()
    assert called == ["explain"]

~~~~

## `tests/test_llm_client.py`

~~~~python
"""Migration google-genai, validation stricte avec un seul nouvel essai, modèles par défaut."""
import json
from types import SimpleNamespace

import llm_client
from llm_client import LLMClient, LLMResponse, Qualification, parse_qualification

VALID = {
    "is_opportunity": True,
    "score": 8,
    "niche": "Demande de recommandation d'outil",
    "monetization_type": "Recommandation d'outil",
    "estimated_value": "20-60$ de commission",
    "summary": "Cherche une alternative moins chère à Notion.",
    "suggested_reply": "Try Obsidian or Anytype.",
    "dm_closing_script": "Je peux t'envoyer un comparatif.",
    "reason": "cherche une alternative à Notion",
}


def _resp(content):
    return LLMResponse(content=content, model="m", provider="gemini", tokens_used=0, cost_usd=0.0)


def test_default_providers():
    c = LLMClient()
    got = {role: [(p.name, p.model) for p in provs] for role, provs in c.providers.items()}
    assert got == {
        "filter": [("groq", "openai/gpt-oss-20b")],
        "qualifier": [("gemini", "gemini-2.5-flash")],
        "auditor": [("groq", "qwen/qwen3.8-27b")],
    }


def test_strict_validation_rejects_string_score_and_missing_field():
    assert parse_qualification(json.dumps(VALID)) == VALID
    assert parse_qualification(json.dumps({**VALID, "score": "8"})) is None
    assert parse_qualification(json.dumps({**VALID, "score": 11})) is None
    missing = dict(VALID)
    del missing["summary"]
    assert parse_qualification(json.dumps(missing)) is None
    assert parse_qualification("pas du json") is None


def test_qualify_retries_exactly_once_then_succeeds(monkeypatch):
    calls = []
    answers = ["{invalide", json.dumps(VALID)]

    def fake_gemini(self, provider, system_prompt, user_prompt, response_schema=None, max_retries=2):
        calls.append(response_schema)
        return _resp(answers[len(calls) - 1])

    monkeypatch.setattr(LLMClient, "_call_gemini", fake_gemini)
    c = LLMClient()
    assert c.qualify("texte", "X", "niche") == VALID
    assert len(calls) == 2
    assert all(schema is Qualification for schema in calls)


def test_qualify_gives_up_after_single_retry(monkeypatch):
    calls = []

    def fake_gemini(self, provider, *a, **k):
        calls.append(1)
        return _resp(json.dumps({**VALID, "score": "8"}))

    monkeypatch.setattr(LLMClient, "_call_gemini", fake_gemini)
    c = LLMClient()
    assert c.qualify("texte", "X", "niche") is None
    assert len(calls) == 2


def test_gemini_call_uses_google_genai_with_response_schema(monkeypatch):
    seen = {}

    class FakeModels:
        def generate_content(self, model, contents, config):
            seen.update(model=model, contents=contents, config=config)
            usage = SimpleNamespace(total_token_count=123)
            return SimpleNamespace(text=json.dumps(VALID), usage_metadata=usage)

    class FakeClient:
        def __init__(self, api_key):
            seen["api_key"] = api_key
            self.models = FakeModels()

    monkeypatch.setattr(llm_client.genai, "Client", FakeClient)
    c = LLMClient()
    assert c.qualify("Need an alternative to Notion", "X", "niche") == VALID
    assert seen["model"] == "gemini-2.5-flash"
    assert seen["config"].response_schema is Qualification
    assert seen["config"].response_mime_type == "application/json"
    assert seen["config"].system_instruction
    assert c.calls_count["qualifier"] == 1


def test_reasoning_block_is_stripped_before_parsing_audit(monkeypatch):
    def fake_post(url, headers, json, timeout):
        body = {"choices": [{"message": {"content": "<think>score 2 ou 3 ?</think>9"}}], "usage": {}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    c = LLMClient()
    assert c.audit("texte", "X", "niche", 8)["audit_score"] == 9

~~~~

## `tests/test_niche.py`

~~~~python
"""Deux niches: recommandation d'outil et prestation; prompts, schéma et MIN_SCORE."""
import json

import pytest

import config
import radar
from llm_client import LLMClient, LLMResponse, parse_qualification
from tests.test_llm_client import VALID

TOOL_KEYWORDS = [
    "alternative à", "alternative to", "quel logiciel pour", "quel outil pour",
    "best tool for", "looking for a tool to", "trop cher", "too expensive",
]
SERVICE_KEYWORDS = [
    "cherche un monteur vidéo", "looking for a video editor",
    "besoin d'un site web", "need a website built",
    "besoin d'aide urgent site", "urgent help with my website",
    "cherche un freelance", "looking for a freelancer",
    "automatiser avec l'IA", "need someone to automate",
    "need help with python script", "need a zapier automation", "need a scraper",
    "stripe integration help", "cherche un développeur python", "besoin d'une automatisation",
]


def test_two_niches_with_fr_en_queries_in_rotation():
    assert list(config.NICHES) == ["Demande de recommandation d'outil", "Demande de prestation"]
    assert config.NICHES[config.NICHE_NAME]["keywords"] == TOOL_KEYWORDS
    assert config.NICHES[config.SERVICE_NICHE_NAME]["keywords"] == SERVICE_KEYWORDS
    assert [q["keyword"] for q in radar.build_query_list()] == TOOL_KEYWORDS + SERVICE_KEYWORDS


def test_min_score_default_is_5():
    assert config.MIN_SCORE == 5


def test_monetization_type_is_tool_or_service_only():
    assert parse_qualification(json.dumps(VALID))["monetization_type"] == "Recommandation d'outil"
    assert parse_qualification(json.dumps({**VALID, "monetization_type": "Prestation"}))
    assert parse_qualification(json.dumps({**VALID, "monetization_type": "Affiliation SaaS"})) is None


def _capture_prompts(monkeypatch):
    seen = {}

    def fake_gemini(self, provider, system_prompt, user_prompt, response_schema=None, max_retries=2):
        seen["system"], seen["user"] = system_prompt, user_prompt
        return LLMResponse(content="{}", model="m", provider="gemini", tokens_used=0, cost_usd=0.0)

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        seen.setdefault("openai", []).append(" ".join(m["content"] for m in messages))
        return LLMResponse(content="non", model="m", provider="groq", tokens_used=0, cost_usd=0.0)

    monkeypatch.setattr(LLMClient, "_call_gemini", fake_gemini)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    return seen


@pytest.mark.parametrize("phrase", [
    "« Recommandation d'outil »", "« Prestation »", "DANS CE PROFIL", config.USER_PROFILE,
    "un monteur vidéo, un designer ou un rédacteur", "Submagic, OpusClip, Descript, CapCut",
    "SANS offrir ses services", "premier client", "dépannage urgent", "Stripe",
])
def test_qualifier_prompt_covers_tools_and_services(monkeypatch, phrase):
    seen = _capture_prompts(monkeypatch)
    LLMClient().qualify("need a shopify developer asap", "X", config.SERVICE_NICHE_NAME)
    assert phrase in seen["system"]
    assert "PAS de leur vendre une prestation" not in seen["system"]


def test_filter_and_audit_prompts_accept_services(monkeypatch):
    seen = _capture_prompts(monkeypatch)
    c = LLMClient()
    c.filter("need a shopify developer asap")
    c.audit("need a shopify developer asap", "X", config.SERVICE_NICHE_NAME, 8)
    filt, audit = seen["openai"]
    for prompt in (filt, audit):
        assert "recommandation d'outil" in prompt
        assert "prestataire" in prompt and "freelance" in prompt
    assert "recherche d'un prestataire = 'non'" not in filt
    assert "Autopromotion" in filt

~~~~

## `tests/test_platforms.py`

~~~~python
"""Mode X uniquement: TikTok et Instagram désactivés par config, code conservé."""
import config
import radar
import scrapers


def _spy(monkeypatch, name, calls):
    def fake(*args, **kwargs):
        calls.append(name)
        return []
    monkeypatch.setattr(scrapers, name, fake)


def _install_spies(monkeypatch):
    calls = []
    for name in ("scrape_tiktok", "scrape_instagram", "scrape_x_duckduckgo", "scrape_x_apify"):
        _spy(monkeypatch, name, calls)
    return calls


def test_default_is_x_only():
    assert config.ENABLED_PLATFORMS == {"x"}


def test_x_only_never_calls_tiktok_or_instagram(monkeypatch):
    calls = _install_spies(monkeypatch)
    queries = radar.build_query_list()
    assert queries and all(q["type"] == "keyword" for q in queries)
    radar.collect_queries(queries)
    scrapers.collect_all_platforms("niche", {"keywords": ["a", "b"], "instagram_hashtags": ["h"]})
    assert "scrape_tiktok" not in calls
    assert "scrape_instagram" not in calls
    assert "scrape_x_duckduckgo" in calls


def test_reenabling_platforms_uses_kept_code(monkeypatch):
    monkeypatch.setattr(config, "ENABLED_PLATFORMS", {"x", "tiktok", "instagram"})
    monkeypatch.setattr(config, "APIFY_TOKEN", "apify-test-token")
    calls = _install_spies(monkeypatch)
    radar.collect_queries(radar.build_query_list())
    assert {"scrape_tiktok", "scrape_instagram", "scrape_x_duckduckgo"} <= set(calls)

~~~~

## `tests/test_query_report.py`

~~~~python
"""Rapport par requête: résultats DDG, tweets retenus, passés au FILTER, qualifiés, alertes, coût."""
import json
from types import SimpleNamespace

import pytest

import config
import llm_client
import radar
import requests
import scrapers
from tests.test_llm_client import VALID

M = 1_000_000
Q1, Q2 = "alternative à", "alternative to"


class FakeDDGS:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        if Q2 in query:   # 'alternative to': 3 résultats dont 1 sans /status/
            return [{"href": "https://x.com/a/status/1861234567890123401", "body": "OUI any alternative to Notion?"},
                    {"href": "https://x.com/b/status/1861234567890123402", "body": "NON we built an alternative to X"},
                    {"href": "https://x.com/c", "body": "profil"}]
        return [{"href": "https://x.com/d/status/1861234567890123403", "body": "NON une alternative à Canva, mon outil"}]


def test_per_query_report(monkeypatch, capsys):
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS())

    def fake_post(url, json=None, headers=None, timeout=None):
        if "api.telegram.org" in url:
            return SimpleNamespace(status_code=200, json=lambda: {"ok": True})
        last = json["messages"][-1]["content"]
        if "Réponds par 'oui' ou 'non'" in last:
            content = "oui" if "OUI" in last else "non"
        else:
            content = "8"
        body = {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": M, "completion_tokens": 0, "total_tokens": M}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(llm_client.LLMClient, "_call_gemini",
                        lambda self, *a, **k: llm_client.LLMResponse(json.dumps({**VALID, "score": 8}), "m", "gemini", 0, 0.0))

    radar.run_radar(dry_run=False)
    out = capsys.readouterr().out

    # FILTER gpt-oss-20b: 1M tokens d'entrée = 0.075 $ par appel; AUDITOR qwen: 0.80 $
    # DDG / tweets / FILTER / qualifiés / à vérifier / alertes / coût
    assert f"'{Q1}': 1 / 1 / 1 / 0 / 0 / 0 / $0.075000" in out
    assert f"'{Q2}': 3 / 2 / 2 / 1 / 0 / 1 / $0.950000" in out
    assert "Coût LLM total du passage: $1.025000" in out

~~~~

## `tests/test_run_logs.py`

~~~~python
"""Logs de chaque passage: nombre de résultats DuckDuckGo et âge du tweet le plus récent."""
from datetime import datetime, timedelta, timezone

import ai_qualifier
import config
import radar
import scrapers

EPOCH_MS = 1288834974657


def snowflake_for(when: datetime) -> int:
    return (int(when.timestamp() * 1000) - EPOCH_MS) << 22


def test_tweet_datetime_decodes_snowflake():
    when = datetime(2026, 11, 22, 21, 30, tzinfo=timezone.utc)
    assert scrapers.tweet_datetime(f"x:{snowflake_for(when)}") == when
    assert scrapers.tweet_datetime("x:123") is None
    assert scrapers.tweet_datetime("tiktok:1") is None


def test_format_age():
    now = datetime(2026, 11, 23, 6, 0, tzinfo=timezone.utc)
    assert scrapers.format_age(now - timedelta(hours=3, minutes=5), now) == \
        "il y a 3 h 05 min (2026-11-23 02:55 UTC)"
    assert scrapers.format_age(now - timedelta(days=2, hours=1), now).startswith("il y a 2 j 1 h")
    assert scrapers.format_age(None) == "aucun tweet"


class FakeDDGS:
    def __init__(self, results):
        self.results = results

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return list(self.results)


def test_run_report_logs_ddg_count_and_newest_tweet_age(monkeypatch, capsys):
    now = datetime.now(timezone.utc)
    newest = now - timedelta(hours=2, minutes=10)
    older = now - timedelta(hours=20)
    results = [
        {"href": f"https://x.com/a/status/{snowflake_for(older)}", "body": "alternative to Notion?"},
        {"href": f"https://x.com/b/status/{snowflake_for(newest)}", "body": "best tool for invoices?"},
        {"href": "https://x.com/c", "body": "profil"},
    ]
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS(results))
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 2)
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])

    radar.run_radar(dry_run=False)

    out = capsys.readouterr().out
    assert "Résultats DuckDuckGo: 6 (sur 2 requête(s))" in out
    assert f"Tweet le plus récent: il y a 2 h 10 min ({newest.strftime('%Y-%m-%d %H:%M')} UTC)" in out
    # et par requête
    assert out.count("X (DuckDuckGo): 3 résultats, 2 tweets retenus") == 2

~~~~

## `tests/test_seen_posts.py`

~~~~python
"""Table des posts déjà vus, y compris les rejetés."""
import sqlite3

import ai_qualifier
import database
from llm_client import LLMClient

QUALIFIED = {
    "is_opportunity": True, "score": 6, "niche": "n", "monetization_type": "Recommandation d'outil",
    "estimated_value": "?", "summary": "s", "suggested_reply": "r", "dm_closing_script": "d",
}
TEXT = "Any good alternative to Notion for a small team?"


def _counting_client(monkeypatch, filter_answer, qualify_answer=None):
    calls = {"filter": 0, "qualify": 0}

    def fake_filter(self, text):
        calls["filter"] += 1
        return filter_answer

    def fake_qualify(self, text, platform, niche):
        calls["qualify"] += 1
        return dict(qualify_answer) if qualify_answer else None

    monkeypatch.setattr(LLMClient, "filter", fake_filter)
    monkeypatch.setattr(LLMClient, "qualify", fake_qualify)
    return calls


def test_seen_posts_table_exists(isolated):
    database.init_database()
    with sqlite3.connect(isolated) as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(seen_posts)")]
    assert cols == ["external_id", "verdict", "first_seen", "reason"]


def test_rejected_post_is_not_requalified(monkeypatch):
    database.init_database()
    calls = _counting_client(monkeypatch, filter_answer=False)
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:1") is None
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:1") is None
    assert calls["filter"] == 1
    assert database.is_seen("x:1")


def test_low_score_post_is_marked_seen(monkeypatch):
    database.init_database()
    calls = _counting_client(monkeypatch, True, {**QUALIFIED, "score": 3})
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:2")
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:2")
    assert calls["qualify"] == 1


def test_qualified_post_is_marked_seen(monkeypatch):
    database.init_database()
    _counting_client(monkeypatch, True, QUALIFIED)
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:3")
    assert database.is_seen("x:3")


def test_api_error_is_not_marked_seen_and_is_retried(monkeypatch):
    database.init_database()
    calls = _counting_client(monkeypatch, filter_answer=None)  # None = erreur (fail closed)
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:4")
    ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:4")
    assert calls["filter"] == 2
    assert not database.is_seen("x:4")

~~~~

## `tests/test_telegram.py`

~~~~python
"""Une alerte n'est marquée comme envoyée que si Telegram a répondu OK."""
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import notifier
import radar

OPP = {
    "score": 9, "platform": "X", "niche": "n", "monetization_type": "Recommandation d'outil",
    "estimated_value": "?", "summary": "s", "suggested_reply": "r", "dm_closing_script": "d",
    "url": "https://x.com/a/status/1", "audit_score": 9, "confidence": "high",
}


def _fake_response(status, body):
    def json():
        if body is None:
            raise ValueError("pas du JSON")
        return body
    return SimpleNamespace(status_code=status, json=json)


@pytest.mark.parametrize("status,body,expected", [
    (200, {"ok": True, "result": {}}, True),
    (200, {"ok": False, "description": "Bad Request: chat not found"}, False),
    (200, None, False),
    (400, {"ok": False, "description": "Bad Request"}, False),
    (500, {"ok": True}, False),
])
def test_send_returns_true_only_on_telegram_ok(monkeypatch, status, body, expected):
    monkeypatch.setattr(requests, "post", lambda *a, **k: _fake_response(status, body))
    assert notifier.send_telegram_notification(OPP) is expected


def test_network_error_is_not_sent_and_token_not_logged(monkeypatch, capsys):
    def boom(url, **kwargs):
        raise requests.exceptions.ConnectionError(f"failed for url: {url}")
    monkeypatch.setattr(requests, "post", boom)
    assert notifier.send_telegram_notification(OPP) is False
    assert config.TELEGRAM_BOT_TOKEN not in capsys.readouterr().out


def _posts():
    return [
        {"id": f"x:{i}", "platform": "X", "text": f"alternative to tool {i}?", "author": "a",
         "url": f"https://x.com/a/status/{i}"}
        for i in (1, 2)
    ]


def test_only_telegram_ok_alerts_are_marked_notified(monkeypatch, isolated):
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)
    monkeypatch.setattr(radar, "collect_queries", lambda queries: _posts())
    monkeypatch.setattr(
        ai_qualifier, "process_posts_batch",
        lambda posts, niche_name, dry_run=False: [{**p, **OPP, "url": p["url"]} for p in posts],
    )
    answers = iter([_fake_response(200, {"ok": True}), _fake_response(200, {"ok": False})])
    monkeypatch.setattr(requests, "post", lambda *a, **k: next(answers))

    radar.run_radar(dry_run=False)

    with sqlite3.connect(isolated) as conn:
        rows = dict(conn.execute("SELECT external_id, notified FROM opportunities"))
    assert rows == {"x:1": 1, "x:2": 0}

~~~~

## `tests/test_unreadable_answers.py`

~~~~python
"""Réponse vide, illisible ou autre que oui/non = erreur (post non marqué vu), FILTER et QUALIFIER."""
from types import SimpleNamespace

import pytest

import ai_qualifier
import database
import llm_client
from llm_client import LLMClient, parse_yes_no

TEXT = "Any good alternative to Notion for a small team?"


@pytest.mark.parametrize("content,expected", [
    ("oui", True), ("Oui.", True), ("**Yes**", True), ("yes, clearly", True),
    ("non", False), ("Non !", False), ("NO", False),
    ("", None), ("   ", None), ("peut-être", None), ("not sure", None),
    ("La réponse est oui", None), ("nonsense", None), (None, None),
])
def test_parse_yes_no(content, expected):
    assert parse_yes_no(content) is expected


def _groq(monkeypatch, contents):
    answers = list(contents)

    def fake_post(url, headers, json, timeout):
        body = {"choices": [{"message": {"content": answers.pop(0) if answers else ""}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(llm_client.requests, "post", fake_post)


@pytest.mark.parametrize("content", ["", "peut-être", "La réponse est oui"])
def test_unreadable_filter_answer_is_an_error_not_a_rejection(monkeypatch, content):
    _groq(monkeypatch, [content])
    assert LLMClient().filter(TEXT) is None


@pytest.mark.parametrize("content", ["", "je ne sais pas"])
def test_unreadable_filter_answer_does_not_mark_post_seen(monkeypatch, content):
    database.init_database()
    _groq(monkeypatch, [content, "non"])
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:9") is None
    assert not database.is_seen("x:9")
    # passage suivant: rejugé, cette fois « non » lisible -> marqué vu
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:9") is None
    assert database.is_seen("x:9")


@pytest.mark.parametrize("content", ["", "pas du json", '{"score": "8"}'])
def test_unreadable_qualifier_answer_does_not_mark_post_seen(monkeypatch, content):
    database.init_database()
    monkeypatch.setattr(LLMClient, "filter", lambda self, text: True)
    monkeypatch.setattr(LLMClient, "_call_gemini",
                        lambda self, *a, **k: llm_client.LLMResponse(content, "m", "gemini", 0, 0.0))
    assert ai_qualifier.qualify_post(TEXT, "X", "n", post_id="x:10") is None
    assert not database.is_seen("x:10")


def test_unreadable_answer_falls_back_to_next_filter_provider(monkeypatch):
    """Réponse illisible du premier fournisseur: on essaie le suivant de la cascade."""
    monkeypatch.setenv("FILTER_PROVIDERS", "groq:openai/gpt-oss-20b,groq:openai/gpt-oss-120b")
    _groq(monkeypatch, ["", "oui"])
    assert LLMClient().filter(TEXT) is True

~~~~

## `tests/test_verdict_reasons.py`

~~~~python
"""Cohérence du QUALIFIER, raisons des rejets, « À vérifier » au lieu d'un rejet
définitif pour une non-opportunité notée >= 6, requêtes prioritaires."""
import json
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import ai_qualifier
import config
import database
import llm_client
import radar
import scrapers
from llm_client import LLMClient, LLMResponse, parse_qualification
from tests.test_llm_client import VALID

SERVICE = {**VALID, "monetization_type": "Prestation", "niche": "Demande de prestation",
           "reason": "demande de scraper Python, dans le profil"}
OUT = {**SERVICE, "is_opportunity": False, "reason": "boutique Shopify complète, hors profil"}


# --- 1. Cohérence ------------------------------------------------------------
@pytest.mark.parametrize("score,valid", [(1, True), (4, True), (5, False), (8, False), (10, False)])
def test_non_opportunity_must_score_1_to_4(score, valid, capsys):
    result = parse_qualification(json.dumps({**OUT, "score": score}))
    assert (result is not None) is valid
    if not valid:
        assert f"verdict incohérent: is_opportunity=false avec un score de {score}/10" in capsys.readouterr().out


def test_reason_is_required():
    assert parse_qualification(json.dumps({k: v for k, v in SERVICE.items() if k != "reason"})) is None


def _scripted_qualifier(monkeypatch, answers, providers="groq:openai/gpt-oss-120b"):
    calls = []

    def fake_openai(self, provider, messages, response_format=None, max_retries=2):
        calls.append(provider.model)
        return LLMResponse(content=json.dumps(answers.pop(0)), model=provider.model,
                           provider="groq", tokens_used=0, cost_usd=0.0)

    monkeypatch.setenv("QUALIFIER_PROVIDERS", providers)
    monkeypatch.setattr(LLMClient, "_call_openai_compatible", fake_openai)
    return calls


def test_inconsistent_answer_is_retried(monkeypatch):
    calls = _scripted_qualifier(monkeypatch, [{**OUT, "score": 8}, {**OUT, "score": 3}])
    assert LLMClient().qualify("need a shopify store", "X", "n")["score"] == 3
    assert len(calls) == 2


def test_inconsistent_answer_falls_back_to_next_provider(monkeypatch):
    calls = _scripted_qualifier(monkeypatch, [{**OUT, "score": 8}] * 2 + [SERVICE],
                                "groq:openai/gpt-oss-120b,groq:openai/gpt-oss-20b")
    assert LLMClient().qualify("need a scraper", "X", "n") == SERVICE
    assert calls == ["openai/gpt-oss-120b"] * 2 + ["openai/gpt-oss-20b"]


def test_always_inconsistent_with_score_6_or_more_is_flagged(monkeypatch):
    _scripted_qualifier(monkeypatch, [{**OUT, "score": 8}, {**OUT, "score": 7}])
    result = LLMClient().qualify("need a shopify store", "X", "n")
    assert result["inconsistent"] is True and result["score"] == 7


def test_always_inconsistent_with_score_5_fails_closed(monkeypatch):
    _scripted_qualifier(monkeypatch, [{**OUT, "score": 5}] * 2)
    assert LLMClient().qualify("need a shopify store", "X", "n") is None


# --- 2 et 3. Passage complet: raisons, « À vérifier », rapport ----------------
TWEETS = {
    "scraper": "x:1861234567890123401",
    "shopify": "x:1861234567890123402",
    "vague": "x:1861234567890123403",
    "promo": "x:1861234567890123404",
    "five": "x:1861234567890123405",
}


class FakeDDGS:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return [{"href": f"https://x.com/u/status/{tid.split(':')[1]}", "body": f"[{name}] post text long enough"}
                for name, tid in TWEETS.items()]


QUALIFIER_ANSWERS = {
    "scraper": SERVICE,
    "shopify": {**OUT, "score": 8},                       # incohérent à chaque essai
    "vague": {**OUT, "score": 3, "reason": "pas de demande, avis de @carol sur https://spam.example.com " + "z" * 200},
    "five": {**OUT, "score": 5},                          # incohérent, score 5: fail closed
}


@pytest.fixture
def full_run(monkeypatch):
    monkeypatch.setenv("QUALIFIER_PROVIDERS", "groq:openai/gpt-oss-120b")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 1)
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS())
    telegram = []

    def fake_post(url, json=None, headers=None, timeout=None):
        if "api.telegram.org" in url:
            telegram.append(json["text"])
            return SimpleNamespace(status_code=200, json=lambda: {"ok": True})
        system, last = json["messages"][0]["content"], json["messages"][-1]["content"]
        name = last.split("[", 1)[1].split("]", 1)[0] if "[" in last else ""
        if "Réponds par 'oui' ou 'non'" in last:
            content = "non — autopromotion de @bob, voir bob.example.com" if name == "promo" else "oui — demande claire"
        elif "ROUTE « Prestation »" in system:
            content = globals()["json_dumps"](QUALIFIER_ANSWERS[name])
        else:
            content = "8"   # AUDITOR
        body = {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 0, "total_tokens": 10}}
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

    monkeypatch.setattr(requests, "post", fake_post)
    return telegram


json_dumps = json.dumps


def _seen(db):
    with sqlite3.connect(db) as conn:
        return {r[0]: (r[1], r[2]) for r in conn.execute("SELECT external_id, verdict, reason FROM seen_posts")}


def _opps(db):
    with sqlite3.connect(db) as conn:
        return {r[0]: (r[1], r[2]) for r in conn.execute(
            "SELECT external_id, status, review_reason FROM opportunities")}


def test_full_run_reasons_review_and_report(full_run, isolated, capsys):
    radar.run_radar(dry_run=False)
    out = capsys.readouterr().out
    seen, opps = _seen(isolated), _opps(isolated)

    # Non-opportunité notée 8 à chaque essai: « À vérifier », jamais un rejet, pas d'alerte
    status, reason = opps[TWEETS["shopify"]]
    assert status == "À vérifier"
    assert reason == "QUALIFIER incohérent: 8/10 mais non-opportunité — boutique Shopify complète, hors profil"
    assert seen[TWEETS["shopify"]][0] == "review"
    assert len(full_run) == 1 and "Shopify" not in full_run[0]

    # Score 5 incohérent à chaque essai: fail closed, ni vu ni stocké
    assert TWEETS["five"] not in seen and TWEETS["five"] not in opps

    # Rejet du QUALIFIER: raison courte, sans pseudo ni lien, <= 120 caractères
    verdict, reason = seen[TWEETS["vague"]]
    assert verdict == "rejected_qualifier"
    assert reason.startswith("pas de demande, avis de @… sur [lien]")
    assert len(reason) == 120 and "@carol" not in reason and "http" not in reason
    assert "❌ QUALIFIER: rejeté (3/10) — pas de demande" in out
    assert "Score trop faible" not in out

    # Rejet du FILTER: raison gardée
    assert seen[TWEETS["promo"]] == ("rejected_filter", "autopromotion de @…, voir [lien]")
    assert "❌ Rejeté par FILTER — autopromotion de @…" in out

    # Rapport: chaque « À vérifier » avec sa raison
    assert "🔎 « À vérifier » ET REJETS NOTÉS ≥ 6" in out
    assert "8/10 « À vérifier »: QUALIFIER incohérent: 8/10 mais non-opportunité" in out


def test_high_score_rejection_is_reported_with_its_query(monkeypatch, capsys):
    """Garde-fou: si un rejet noté >= 6 arrivait quand même, il figure au rapport."""
    database.init_database()
    monkeypatch.setattr(LLMClient, "filter", lambda self, text: True)
    monkeypatch.setattr(LLMClient, "qualify", lambda self, *a: {**VALID, "is_opportunity": False, "score": 7,
                                                               "reason": "hors profil"})
    monkeypatch.setattr(ai_qualifier.time, "sleep", lambda s: None)
    ai_qualifier.HIGH_SCORE_REJECTS.clear()
    ai_qualifier.process_posts_batch([{"id": "x:9", "platform": "X", "text": "need a shopify store asap",
                                       "query": "q9", "url": "u"}], "n")
    assert ai_qualifier.HIGH_SCORE_REJECTS == [{"score": 7, "reason": "hors profil", "query": "q9"}]
    radar.REVIEWS.clear()
    radar.print_review_report()
    assert "rejet 'q9' 7/10: hors profil" in capsys.readouterr().out


# --- Migration d'une base existante -------------------------------------------
def test_existing_database_gets_reason_columns(isolated):
    with sqlite3.connect(isolated) as conn:
        conn.execute("CREATE TABLE seen_posts (external_id TEXT PRIMARY KEY, verdict TEXT NOT NULL, "
                     "first_seen DATETIME DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO seen_posts (external_id, verdict) VALUES ('x:1', 'rejected_filter')")
    database.init_database()
    with sqlite3.connect(isolated) as conn:
        assert "reason" in [r[1] for r in conn.execute("PRAGMA table_info(seen_posts)")]
        assert "review_reason" in [r[1] for r in conn.execute("PRAGMA table_info(opportunities)")]
        assert conn.execute("SELECT verdict, reason FROM seen_posts").fetchall() == [("rejected_filter", None)]


# --- 5 et 6. Rotation: Shopify retiré, requêtes prioritaires -----------------
def test_shopify_queries_removed():
    keywords = [q["keyword"].lower() for q in radar.build_query_list()]
    assert len(keywords) == 24
    assert not [k for k in keywords if "shopify" in k]
    assert "Shopify" not in llm_client.FILTER_SYSTEM and "Shopify" not in llm_client.FILTER_QUESTION


def test_priority_queries_first_then_rotation_resumes(monkeypatch, capsys):
    database.init_database()
    keywords = [q["keyword"] for q in radar.build_query_list()]
    database.set_state("priority_queries", json.dumps(keywords[-2:] + ["requête disparue"]))
    database.set_state("rotation_index", "3")
    monkeypatch.setattr(config, "MAX_QUERIES_PER_RUN", 4)
    played = []
    monkeypatch.setattr(radar, "collect_queries", lambda qs: played.append([q["keyword"] for q in qs]) or [])
    monkeypatch.setattr(ai_qualifier, "process_posts_batch", lambda posts, niche_name, dry_run=False: [])

    radar.run_radar(dry_run=False)
    first = [k for batch in played for k in batch]
    assert first[:2] == keywords[-2:]                       # prioritaires d'abord
    assert sorted(first[2:]) == sorted(keywords[3:5])        # puis la rotation, là où elle était
    assert database.get_state("rotation_index") == "5"       # avancée des 2 seules places de rotation
    assert json.loads(database.get_state("priority_queries")) == []
    assert "⭐ Requêtes prioritaires: 2" in capsys.readouterr().out

    played.clear()
    radar.run_radar(dry_run=False)
    assert sorted(k for batch in played for k in batch) == sorted(keywords[5:9])

~~~~

## `tests/test_x_ids.py`

~~~~python
"""Identifiants X: numéro /status/ de l'URL, préfixe x:, résultat sans numéro ignoré."""
import config
import scrapers

DDG_RESULTS = [
    {"href": "https://x.com/alice/status/1861234567890123456?s=20", "body": "alternative to Notion?"},
    {"href": "https://x.com/bob", "body": "profil, pas un tweet"},
    {"href": "https://twitter.com/carol/status/1860000000000000001", "body": "best tool for invoices"},
    {"href": "https://x.com/search?q=alternative", "body": "page de recherche"},
    {"href": "https://x.com/dave/status/1861234567890123456/photo/1", "body": "même tweet, autre URL"},
]


class FakeDDGS:
    def __init__(self, results):
        self.results = results

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def text(self, query, **kwargs):
        return list(self.results)


def test_x_external_id():
    assert scrapers.x_external_id("https://x.com/a/status/123?s=20") == "x:123"
    assert scrapers.x_external_id("https://x.com/a/status/123/photo/1") == "x:123"
    assert scrapers.x_external_id("https://x.com/a") is None
    assert scrapers.x_external_id("") is None


def test_duckduckgo_ids_from_status_and_skip_others(monkeypatch):
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS(DDG_RESULTS))
    posts = scrapers.scrape_x_duckduckgo("alternative to")
    assert [p["id"] for p in posts] == [
        "x:1861234567890123456",
        "x:1860000000000000001",
        "x:1861234567890123456",
    ]
    assert all(p["platform"] == "X" for p in posts)


def test_duckduckgo_ids_stable_across_runs(monkeypatch):
    """Ancien bug: les résultats sans /status/ recevaient ddg_<index>, donc deux
    posts différents de deux passages partageaient le même identifiant."""
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS([{"href": "https://x.com/u1", "body": "a"}]))
    first = scrapers.scrape_x_duckduckgo("q")
    monkeypatch.setattr(scrapers, "DDGS", lambda: FakeDDGS([{"href": "https://x.com/u2", "body": "b"}]))
    second = scrapers.scrape_x_duckduckgo("q")
    assert first == [] and second == []


def test_apify_ids_from_status_url(monkeypatch):
    items = [
        {"id": "999", "url": "https://x.com/a/status/111", "text": "t1"},
        {"id": "998", "url": "", "text": "sans url"},
    ]

    class FakeClient:
        def __init__(self, token):
            pass

        def actor(self, name):
            class A:
                def call(self, run_input):
                    return {"defaultDatasetId": "d"}
            return A()

        def dataset(self, _id):
            class D:
                def iterate_items(self):
                    return iter(items)
            return D()

    monkeypatch.setattr(config, "APIFY_TOKEN", "t")
    monkeypatch.setattr(scrapers, "ApifyClient", FakeClient)
    posts = scrapers.scrape_x_apify.__wrapped__("q")
    assert [p["id"] for p in posts] == ["x:111"]

~~~~
