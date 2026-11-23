# Architecture Multi-Fournisseurs LLM

## Vue d'ensemble

Le Radar d'Opportunités utilise maintenant une architecture en **cascade à 3 rôles** pour optimiser les coûts et améliorer la précision de qualification.

```
📥 POST BRUT
     ↓
🔍 FILTER (Groq Qwen - gratuit)
     ↓ (si opportunité potentielle)
🤖 QUALIFIER (Gemini - gratuit jusqu'à 50 req/jour)
     ↓ (si score >= MIN_SCORE)
👁️ AUDITOR (DeepSeek - $0.14/1M tokens)
     ↓
✅ Opportunité qualifiée avec confiance
```

---

## Les 3 Rôles

### 1. **FILTER** - Pré-filtrage Rapide
- **Modèle recommandé**: Groq Qwen 2.5 72B Instruct (gratuit, rapide)
- **Entrée**: Texte brut du post
- **Sortie**: `true` / `false` (opportunité potentielle ?)
- **Prompt**: Question simple oui/non
- **Objectif**: Éliminer 90% du bruit en <1 seconde
- **Coût**: Gratuit (Groq)

**Exemple de configuration**:
```bash
FILTER_PROVIDERS=groq:qwen-2.5-72b-instruct
GROQ_API_KEY=gsk_xxxxx
```

### 2. **QUALIFIER** - Qualification Complète
- **Modèle recommandé**: Gemini 2.5 Flash (gratuit jusqu'à 50 req/jour)
- **Entrée**: Texte du post + contexte (plateforme, niche)
- **Sortie**: JSON complet avec 8 champs
- **Champs retournés**:
  - `is_opportunity` (boolean)
  - `score` (1-10)
  - `niche` (string)
  - `monetization_type` (string)
  - `estimated_value` (string)
  - `summary` (string, français)
  - `suggested_reply` (string, langue originale)
  - `dm_closing_script` (string)
- **Objectif**: Qualification détaillée avec scripts actionnables
- **Coût**: Gratuit (Gemini Flash tier gratuit)

**Exemple de configuration**:
```bash
QUALIFIER_PROVIDERS=gemini:gemini-2.5-flash
GEMINI_API_KEY=AIza_xxxxx
```

### 3. **AUDITOR** - Second Avis
- **Modèle recommandé**: DeepSeek Chat (différente famille d'architecture)
- **Entrée**: Texte du post + score du QUALIFIER
- **Sortie**: JSON avec 3 champs
- **Champs retournés**:
  - `audit_score` (1-10)
  - `confidence` ("high" si écart ≤1, "low" sinon)
  - `auditor_model` (string, nom du modèle)
- **Trigger**: Seulement si `score >= MIN_SCORE` (défaut: 7)
- **Objectif**: Valider les hauts scores, détecter les faux positifs
- **Coût**: ~$0.001 par audit (DeepSeek)

**Exemple de configuration**:
```bash
AUDITOR_PROVIDERS=deepseek:deepseek-chat
DEEPSEEK_API_KEY=sk-xxxxx
MIN_SCORE=7
```

---

## Cascade avec Repli Automatique

Chaque rôle peut avoir **plusieurs providers en cascade**:

```bash
# Format: provider1:model1,provider2:model2
FILTER_PROVIDERS=groq:qwen-2.5-72b-instruct,deepseek:deepseek-chat
```

Si Groq échoue (rate limit, erreur 5xx), DeepSeek sera automatiquement utilisé.

---

## Configuration dans `.env`

```bash
# ═══════════════════════════════════════════════════════════
# ARCHITECTURE LLM MULTI-FOURNISSEURS (Cascade + Second Avis)
# ═══════════════════════════════════════════════════════════

# FILTER: Pré-filtrage rapide (Groq gratuit recommandé)
FILTER_PROVIDERS=groq:qwen-2.5-72b-instruct

# QUALIFIER: Qualification complète (Gemini recommandé)
QUALIFIER_PROVIDERS=gemini:gemini-2.5-flash

# AUDITOR: Second avis d'une famille différente (DeepSeek recommandé)
AUDITOR_PROVIDERS=deepseek:deepseek-chat

# Clés API (clés propres à ce projet, séparées de VERITY+)
GROQ_API_KEY=your_groq_api_key_here
GEMINI_API_KEY=your_gemini_api_key_here
DEEPSEEK_API_KEY=your_deepseek_api_key_here

# Plafond de coût par passage (sécurité)
MAX_COST_PER_RUN=1.0

# Minimum score threshold pour AUDITOR et Telegram
MIN_SCORE=7
```

---

## Obtenir les Clés API

### Groq (FILTER - gratuit)
1. Aller sur https://console.groq.com
2. Créer un compte gratuit
3. Générer une clé API
4. Modèle: `qwen-2.5-72b-instruct` (gratuit, 30 req/min)

### Gemini (QUALIFIER - gratuit)
1. Aller sur https://aistudio.google.com/apikey
2. Se connecter avec un compte Google
3. Créer une clé API
4. Modèle: `gemini-2.5-flash` (gratuit jusqu'à 50 req/jour)

### DeepSeek (AUDITOR - payant)
1. Aller sur https://platform.deepseek.com
2. Créer un compte
3. Recharger ~$5 (suffisant pour 1 mois)
4. Générer une clé API
5. Modèle: `deepseek-chat` ($0.14/1M tokens)

---

## Économies Réalisées

**Avant (Gemini seul)**:
- 24 posts/passage × 4 passages/jour = 96 qualifications/jour
- Quota gratuit épuisé en ~12 heures

**Après (Cascade)**:
- **FILTER élimine 90%** → ~10 posts passent au QUALIFIER
- 10 qualifications/passage × 4 passages/jour = 40 qualifications/jour
- Quota Gemini gratuit suffit pour toute la journée
- **AUDITOR** appelé seulement pour les hauts scores (~2-3 fois/jour)

**Coût total estimé**: < $0.05/jour (seulement DeepSeek pour les audits)

---

## Métriques de Confiance

L'AUDITOR compare son score avec celui du QUALIFIER:

| Écart de score | Confiance | Interprétation                          |
|----------------|-----------|------------------------------------------|
| 0-1 point      | 🟢 `high` | Les deux modèles sont d'accord          |
| ≥2 points      | 🟡 `low`  | Désaccord, opportunité à vérifier manuellement |

**Affichage**:
- **Dashboard**: Badge coloré "👁️ Audit: X/10 🟢"
- **Telegram**: Ligne supplémentaire "Audit: X/10 🟢 (confiance: high)"
- **Logs**: `(audit: 8/10, confiance: high)`

---

## Règles NLPD (Conformité RGPD)

⚠️ **CRITIQUE**: Aucun pseudo d'auteur n'est jamais envoyé aux fournisseurs LLM.

**Ce qui est envoyé**:
- ✅ Texte du post (contenu public)
- ✅ Plateforme (TikTok, Instagram, X)
- ✅ Niche (catégorie)

**Ce qui n'est JAMAIS envoyé**:
- ❌ Pseudo de l'auteur
- ❌ ID du post natif
- ❌ Métadonnées de compte

Voir `llm_client.py` lignes 5-7 pour la documentation du respect NLPD.

---

## Tests

### Test du FILTER seul
```bash
python3 -c "
from llm_client import LLMClient
client = LLMClient()
result = client.filter('Looking for video editor, budget $500')
print(f'FILTER: {result}')
"
```

### Test du QUALIFIER seul
```bash
python3 -c "
from llm_client import LLMClient
client = LLMClient()
result = client.qualify('Looking for video editor, budget $500', 'TikTok', 'Montage Vidéo')
print(f'QUALIFIER: {result}')
"
```

### Test du cascade complet
```bash
python3 ai_qualifier.py
```

### Test du pipeline complet (dry-run)
```bash
python3 radar.py --dry-run
```

---

## Logs et Monitoring

Chaque passage affiche:
```
🤖 Qualification IA de 10 posts pour 'Montage Vidéo / UGC'...
  [1/10] Analyse en cours...
  🔍 Filter (groq/qwen-2.5-72b-instruct): ✅ Opportunité
  🤖 Qualifier (gemini/gemini-2.5-flash): Score 8/10
  👁️ Auditor (deepseek/deepseek-chat): 8/10 (confiance: high)
 ✅ Score 8/10 (audit: 8/10, confiance: high) - Opportunité retenue

  📊 Résultat: 3/10 opportunités qualifiées
  💰 Coût total: $0.0012
  📞 Appels: Filter=10, Qualifier=4, Auditor=3
```

---

## Fallback et Fail-Safe

### Si FILTER échoue
- ⚠️ Log warning
- ✅ Continue vers QUALIFIER (fail open, ne rejette pas)

### Si QUALIFIER échoue
- ⚠️ Log warning
- ✅ Utilise `_fallback_qualification()` (score conservateur de 6/10)

### Si AUDITOR échoue
- ⚠️ Log warning
- ✅ Continue sans audit (pas bloquant)
- Champs retournés: `{audit_score: score, confidence: "unknown"}`

### Si plafond de coût atteint
- ⚠️ Log warning pour chaque rôle
- FILTER: fail open (accepte)
- QUALIFIER: skip (retourne None)
- AUDITOR: skip (retourne score d'origine)

---

## Architecture des Fichiers

```
radar-opportunites/
├── llm_client.py              # 🆕 Client multi-fournisseurs (3 rôles)
├── ai_qualifier.py            # 🔄 Refactorisé pour utiliser llm_client
├── database.py                # 🔄 Ajout colonnes audit_score, confidence, auditor_model
├── radar.py                   # 🔄 Passe les champs audit à insert_opportunity()
├── notifier.py                # 🔄 Affiche audit dans notifications Telegram
├── dashboard.py               # 🔄 Affiche badge audit dans l'UI
└── .env.example               # 🔄 Configuration multi-fournisseurs
```

---

## Migration depuis l'ancienne version

**Aucune action requise** pour les bases existantes:
- `database.py` ajoute automatiquement les colonnes manquantes via `ALTER TABLE`
- Les opportunités existantes auront `audit_score=NULL, confidence=NULL`
- Le dashboard affiche le badge audit seulement si disponible

---

## Questions Fréquentes

**Q: Puis-je désactiver FILTER ou AUDITOR ?**
R: Oui, laissez la variable d'environnement vide:
```bash
FILTER_PROVIDERS=   # Pas de pré-filtrage
AUDITOR_PROVIDERS=  # Pas de second avis
```

**Q: Puis-je utiliser un autre modèle que ceux recommandés ?**
R: Oui, tant qu'il est compatible:
- **OpenAI-compatible** (Groq, DeepSeek): via API OpenAI format
- **Gemini**: via SDK Google

**Q: Que se passe-t-il si mon quota Gemini gratuit est dépassé ?**
R: Le système bascule automatiquement sur `_fallback_qualification()` (score conservateur de 6/10).

**Q: Les clés API sont-elles partagées avec VERITY+ ?**
R: **Non**, ce sont des clés séparées. Voir `.env.example` ligne 19.

---

## Prochaines Évolutions

- [ ] Support d'Anthropic Claude (API compatible OpenAI via AWS Bedrock)
- [ ] Support d'OpenAI GPT-4o mini (pour comparaison)
- [ ] Export des métriques de confiance vers CSV
- [ ] Dashboard: graphique de distribution des confidences
