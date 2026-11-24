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
