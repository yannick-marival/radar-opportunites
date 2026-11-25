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
import budget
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
║  X, Reddit, Hacker News (voir ENABLED_PLATFORMS)     ║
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
    if config.platform_enabled("reddit"):
        skipped.append("reddit")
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
    return QUERY_STATS.setdefault(keyword, {"ddg": 0, "tweets": 0, "reddit": 0, "hn": 0, "filter": 0,
                                            "qualified": 0, "review": 0, "alerts": 0,
                                            "cost": 0.0})


def print_query_report():
    if not QUERY_STATS:
        return
    print(f"\n📊 PAR REQUÊTE (résultats DDG / tweets retenus / posts Reddit / posts HN / "
          f"passés au FILTER / qualifiés / à vérifier / alertes / coût)")
    for keyword, s in QUERY_STATS.items():
        print(f"   '{keyword}': {s['ddg']} / {s['tweets']} / {s['reddit']} / {s['hn']} / "
              f"{s['filter']} / {s['qualified']} / "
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

            # Hacker News (API Algolia): même requête, même rotation; une
            # source en échec n'arrête pas les autres
            if config.platform_enabled("hn"):
                try:
                    found = scrapers.scrape_hackernews(keyword)
                except Exception as e:
                    print(f"    ⚠️ hn échec: {str(e)[:80]}")
                    found = []
                for post in found:
                    post["query"] = keyword
                raw_posts.extend(found)
                _query_stat(keyword)["hn"] += len(found)

        elif (query_item["type"] == "instagram_hashtags" and config.platform_enabled("instagram")
              and has_apify):
            # Instagram: une seule requête par niche avec tous les hashtags
            hashtags = query_item["niche_config"]["instagram_hashtags"]
            print(f"  📸 Instagram: {len(hashtags)} hashtags")
            try:
                raw_posts.extend(scrapers.scrape_instagram(hashtags))
            except Exception as e:
                print(f"    ⚠️ Instagram échec: {str(e)[:80]}")

    # Reddit (Apify): UN seul run par niche présente dans les requêtes
    # sélectionnées, sur les subreddits de la niche et avec TOUS ses mots-clés
    # (les listes /new/ ne dépendent pas de la requête); chaque post garde le
    # mot-clé qu'il contient comme requête d'origine.
    niches = []
    for q in queries:
        if q["type"] == "keyword" and q.get("niche_name") in config.NICHES and q["niche_name"] not in niches:
            niches.append(q["niche_name"])
    for niche in niches if config.platform_enabled("reddit") else []:
        niche_config = config.NICHES[niche]
        try:
            found = scrapers.scrape_reddit_apify(niche_config["keywords"], niche_config["subreddits"])
        except Exception as e:
            print(f"    ⚠️ reddit échec: {str(e)[:80]}")
            found = []
        for post in found:
            _query_stat(post["query"])["reddit"] += 1
        raw_posts.extend(found)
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
        age = f"{post.get('platform', '?')} · {scrapers.format_age(scrapers.post_datetime(post))}"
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


# Compteurs du passage réel, enregistrés dans run_costs même après une erreur
RUN_TOTALS = {"analyzed": 0, "alerts": 0}


def _record_radar_run():
    """Coût du passage (Apify + LLM) dans run_costs. Le client LLM n'existe pas si le
    démarrage a été refusé: coût LLM 0."""
    client = ai_qualifier._llm_client
    try:
        budget.record_run("radar", client.total_cost if client else 0.0,
                          RUN_TOTALS["analyzed"], RUN_TOTALS["alerts"])
    except Exception as e:
        print(f"⚠️ Coût du passage non enregistré dans run_costs: {e}")


def run_radar(dry_run: bool = False):
    """
    Exécute un cycle complet du radar d'opportunités avec rotation des requêtes.

    Args:
        dry_run: Si True, données de démonstration, aucun appel d'API (ni
            collecte, ni LLM, ni Telegram) et base SQLite temporaire: le vrai
            leads.db n'est ni lu ni écrit.
    """
    if not dry_run:
        budget.reset_session()
        RUN_TOTALS.update(analyzed=0, alerts=0)
        try:
            return _run_radar(dry_run=False)
        finally:
            _record_radar_run()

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
    if config.platform_enabled("reddit") or config.platform_enabled("hn"):
        print(f"👽 Posts Reddit: {scrapers.RUN_STATS['reddit_posts']} · "
              f"🟧 Posts Hacker News: {scrapers.RUN_STATS['hn_posts']}")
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
        print(f"💵 Coût Apify du passage: ${budget.SESSION['apify_usd']:.4f}")
    # Lu par _record_radar_run (passage réel seulement; en dry-run rien n'est enregistré)
    RUN_TOTALS.update(analyzed=total_collected, alerts=total_notified + total_resent)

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

    parser.add_argument(
        "--ecommerce",
        action="store_true",
        help="Pipeline e-commerce: produits viraux TikTok (Apify), pré-filtre des signaux d'achat, "
             "analyse de rentabilité, fiche Telegram si score >= ECOMMERCE_ALERT_SCORE, 7 par défaut (avec --dry-run: démo, aucun appel)"
    )

    parser.add_argument(
        "--trends",
        action="store_true",
        help="Pipeline gratuit: tendances Reddit (JSON public) et Hacker News (API officielle), indice "
             "Google Suggest US vs CH/FR, fiche Telegram si score >= TRENDS_ALERT_SCORE (avec --dry-run: démo)"
    )

    parser.add_argument(
        "--weekly-report",
        action="store_true",
        help="Bilan des 7 derniers jours sur Telegram: dépenses (run_costs), coût par opportunité "
             ">= WEEKLY_REPORT_MIN_SCORE et Top 3 (avec --dry-run: affiché, rien envoyé, base en lecture seule)"
    )

    parser.add_argument(
        "--test-telegram",
        action="store_true",
        help="Envoie une fiche produit de démonstration sur Telegram (ni Apify, ni leads.db)"
    )

    args = parser.parse_args()
    if args.explain and args.dry_run:
        parser.error("--explain et --dry-run ne se combinent pas")
    if args.test_telegram and (args.dry_run or args.explain or args.ecommerce):
        parser.error("--test-telegram s'utilise seul")
    if args.ecommerce and args.explain:
        parser.error("--ecommerce et --explain ne se combinent pas")
    if args.weekly_report and (args.ecommerce or args.explain or args.test_telegram):
        parser.error("--weekly-report se combine seulement avec --dry-run")
    if args.trends and (args.ecommerce or args.explain or args.test_telegram or args.weekly_report):
        parser.error("--trends se combine seulement avec --dry-run")

    try:
        if args.test_telegram:
            import ecommerce_telegram
            sys.exit(0 if ecommerce_telegram.send_test_card() else 1)
        elif args.trends:
            import trends
            trends.run_trends(dry_run=args.dry_run)
        elif args.weekly_report:
            import weekly_report
            sys.exit(0 if weekly_report.run_weekly_report(dry_run=args.dry_run) else 1)
        elif args.ecommerce:
            import ecommerce
            ecommerce.run_ecommerce(dry_run=args.dry_run)
        elif args.explain:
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
