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
