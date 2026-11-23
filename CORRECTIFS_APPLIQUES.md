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
