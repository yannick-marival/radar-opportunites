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
