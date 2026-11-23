# 🎯 Radar d'Opportunités Commerciales

Système automatisé de détection et qualification d'opportunités B2B/affiliation sur **TikTok, Instagram et X (Twitter)**.

## ✨ Fonctionnalités

- 📡 **Collecte multi-plateformes** : TikTok, Instagram, X via Apify + DuckDuckGo (gratuit)
- 🤖 **Qualification IA** : Filtre automatique des vraies opportunités avec Google Gemini
- 💬 **Réponses générées** : Scripts de réponse publique + DM prêts à copier-coller
- 📊 **CRM intégré** : Dashboard web pour gérer vos opportunités
- 📢 **Alertes Telegram** : Notifications instantanées des opportunités high-score
- ☁️ **Automatisation GitHub Actions** : Exécution gratuite 24h/24 toutes les 3h
- 💰 **Focus ROI** : 5 niches à forte marge (prestation + affiliation)

## 🚀 Démarrage Rapide

### 1. Installation

```bash
# Cloner le projet
cd radar-opportunites

# Créer un environnement virtuel
python -m venv .venv
source .venv/bin/activate  # Sur Windows: .venv\Scripts\activate

# Installer les dépendances
pip install -r requirements.txt
```

### 2. Configuration des clés API

Copiez `.env.example` vers `.env` et remplissez vos clés :

```bash
cp .env.example .env
```

**Clés requises :**
- `APIFY_TOKEN` : https://console.apify.com/account/integrations (compte gratuit)
- `GEMINI_API_KEY` : https://aistudio.google.com/apikey (gratuit)
- `TELEGRAM_BOT_TOKEN` : Créez un bot avec @BotFather sur Telegram
- `TELEGRAM_CHAT_ID` : Envoyez un message à @userinfobot pour obtenir votre ID

**Optionnel :**
- `USE_APIFY_X=false` : Utilise DuckDuckGo gratuit pour X au lieu d'Apify
- `MIN_SCORE=7` : Score minimum pour recevoir une notification

### 3. Test en mode démo

```bash
python radar.py --dry-run
```

✅ Teste tout le pipeline avec des données simulées (sans API)

### 4. Première collecte réelle

```bash
python radar.py
```

Le radar va :
1. Collecter sur TikTok, Instagram et X
2. Qualifier chaque post avec Gemini
3. Stocker les opportunités dans `leads.db`
4. Envoyer des notifications Telegram

### 5. Lancer le dashboard CRM

```bash
python dashboard.py
```

👉 Ouvrez http://127.0.0.1:5000 dans votre navigateur

## 📊 Dashboard CRM

Interface web moderne pour gérer vos opportunités :

- **KPIs en temps réel** : Total, Taux de conversion, Revenu généré
- **Filtres** : Par plateforme, statut, score
- **Actions rapides** :
  1. Ouvrir le post original
  2. Copier la réponse publique
  3. Copier le script DM
- **Suivi** : Changement de statut (Nouveau → Contacté → Gagné)
- **Comptabilité** : Tracking du revenu généré

## ☁️ Automatisation GitHub Actions

Le workflow `.github/workflows/radar.yml` exécute le radar automatiquement.

### Configuration des secrets GitHub

1. Allez dans votre repo GitHub → **Settings** → **Secrets and variables** → **Actions**
2. Ajoutez ces secrets :
   - `APIFY_TOKEN`
   - `GEMINI_API_KEY`
   - `TELEGRAM_BOT_TOKEN`
   - `TELEGRAM_CHAT_ID`
   - `USE_APIFY_X` (optionnel, défaut: `false`)
   - `MIN_SCORE` (optionnel, défaut: `7`)

Le radar s'exécutera toutes les 3h et commitera `leads.db` automatiquement.

## 🎯 Les 5 Niches Configurées

1. **Montage Vidéo / UGC** : Monétisation par drop-servicing ($300-1000/projet)
2. **Urgence E-commerce / Shopify** : Développement rapide ($500-2000)
3. **Automatisation IA / No-Code** : Make.com, n8n, Zapier ($1000-1500)
4. **Création Web / Landing Page** : Sites vitrine ($300-800)
5. **Affiliation Outils IA / SaaS** : Commissions récurrentes ($30-100/mois)

## 🔧 Structure du Projet

```
radar-opportunites/
├── config.py              # Configuration des niches et API
├── database.py            # Gestion SQLite (thread-safe, WAL mode)
├── scrapers.py            # Collecte TikTok, Instagram, X
├── ai_qualifier.py        # Qualification IA avec Gemini
├── notifier.py            # Notifications Telegram
├── radar.py               # Orchestrateur principal
├── dashboard.py           # Interface CRM Flask
├── leads.db               # Base de données SQLite
├── requirements.txt       # Dépendances Python
├── .env                   # Vos clés API (non versionné)
└── .github/workflows/
    └── radar.yml          # Automatisation CI/CD
```

## 🛠️ Commandes Utiles

```bash
# Test du scraper sans API
python scrapers.py

# Test de l'IA de qualification
python ai_qualifier.py

# Test de notification Telegram
python notifier.py

# Test de la base de données
python database.py

# Mode démo complet
python radar.py --dry-run

# Collecte réelle
python radar.py

# Dashboard CRM
python dashboard.py
```

## 💡 Conseils d'Utilisation

### Répondre aux opportunités
1. Ouvrez le dashboard : http://127.0.0.1:5000
2. Cliquez sur "Ouvrir le post" pour voir l'original
3. Copiez la "Réponse suggérée" et postez-la en commentaire
4. Quand la personne répond, copiez le "Script DM" pour closer
5. Mettez à jour le statut et le revenu dans le CRM

### Optimiser la collecte
- **Économiser les crédits Apify** : Utilisez `USE_APIFY_X=false` pour X
- **Cibler les opportunités** : Ajustez `MIN_SCORE` selon votre sélectivité
- **Personnaliser les niches** : Éditez `config.py` avec vos propres mots-clés

### Éviter le shadowban
- ❌ **NE JAMAIS** mettre de lien dans la réponse publique
- ✅ Apportez de la valeur immédiate (micro-conseil)
- ✅ Invitez naturellement en DM
- ✅ Envoyez le lien d'affiliation/offre en privé uniquement

## 📈 Métriques de Succès

Avec ce système, vous devriez viser :
- **10-20 opportunités qualifiées/jour** (score ≥7)
- **Taux de réponse : 20-30%** (1 réponse sur 3-5 messages)
- **Taux de conversion : 10-20%** (1 vente sur 5-10 discussions)
- **Revenu mensuel : 2000-5000 CHF** (10-15 ventes/mois)

## ❓ Support & Troubleshooting

### "APIFY_TOKEN manquant"
→ Vérifiez que `.env` existe et contient votre token Apify

### "Rate limit exceeded"
→ Si vous utilisez le plan gratuit Apify, espacez vos collectes (toutes les 3h minimum)

### "Aucune opportunité détectée"
→ Normal au début. L'IA est stricte et rejette 80-90% du bruit. Continuez les collectes.

### Le dashboard ne charge pas
→ Vérifiez que `leads.db` existe. Lancez d'abord `python radar.py --dry-run`

## 📄 Licence

Ce projet est destiné à un usage personnel/commercial. Respectez les ToS des plateformes (TikTok, Instagram, X).

---

**🎯 Bon hunting d'opportunités !**
