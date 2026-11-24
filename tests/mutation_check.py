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
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (nom, fichier, texte d'origine, texte muté, tests à lancer)
MUTATIONS = [
    # google-genai, validation stricte, un seul nouvel essai, modèles par défaut
    ("pas de nouvel essai", "llm_client.py",
     "            # nouvel essai, puis on passe au fournisseur suivant.\n            for attempt in (1, 2):",
     "            # nouvel essai, puis on passe au fournisseur suivant.\n            for attempt in (1,):",
     "tests/test_llm_client.py"),
    ("deux nouveaux essais", "llm_client.py",
     "            # nouvel essai, puis on passe au fournisseur suivant.\n            for attempt in (1, 2):",
     "            # nouvel essai, puis on passe au fournisseur suivant.\n            for attempt in (1, 2, 3):",
     "tests/test_llm_client.py"),
    ("validation non stricte", "llm_client.py",
     '    un score "7" en chaîne est refusé)."""\n    model_config = ConfigDict(strict=True)',
     '    un score "7" en chaîne est refusé)."""\n    model_config = ConfigDict(strict=False)',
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
     'DEFAULT_PLATFORMS = "x,reddit,hn"', 'DEFAULT_PLATFORMS = "x,reddit,hn,tiktok,instagram"',
     "tests/test_platforms.py"),
    ("défaut X seul (sans Reddit ni HN)", "config.py",
     'DEFAULT_PLATFORMS = "x,reddit,hn"', 'DEFAULT_PLATFORMS = "x"', "tests/test_platforms.py"),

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
    ("mot-clé automation_ai manquant", "config.py",
     '"ai agent", "n8n", "make", "zapier",', '"ai agent", "n8n", "zapier",', "tests/test_niche.py"),
    ("subreddit automation_ai manquant", "config.py",
     '"automation", "webscraping", "AI_Agents", "nocode"]', '"automation", "webscraping", "nocode"]', "tests/test_niche.py"),
    ("subreddit b2b_growth manquant", "config.py",
     '"sales", "leadgeneration", "coldemail", "agency"]', '"sales", "leadgeneration", "agency"]', "tests/test_niche.py"),
    ("mot-clé long (phrase exacte)", "config.py",
     '            "lead gen", "leads", "outreach",', '            "need lead generation help", "leads", "outreach",', "tests/test_niche.py"),
    ("MIN_SCORE à 7", "config.py",
     'MIN_SCORE = int(os.getenv("MIN_SCORE") or "5")', 'MIN_SCORE = int(os.getenv("MIN_SCORE") or "7")',
     "tests/test_niche.py"),
    ("monetization_type libre", "llm_client.py",
     """monetization_type: Literal["Recommandation d'outil", "Prestation"]""", "monetization_type: str",
     "tests/test_niche.py"),
    ("mot-clé b2b_growth manquant", "config.py",
     '"clay", "deliverability", "agency",', '"clay", "agency",', "tests/test_niche.py"),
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
    ("correspondance sensible à la casse", "scrapers.py",
     '    return (text or "").lower().replace("\\u2019", "\'")', '    return (text or "").replace("\\u2019", "\'")', "tests/test_niche.py"),
    ("correspondance en sous-chaîne (api dans capital)", "scrapers.py",
     'if needle and re.search(r"(?<!\\w)" + re.escape(needle), lowered):', "if needle and needle in lowered:", "tests/test_niche.py"),
    ("correspondance au mot entier (lead gen ≠ lead generation)", "scrapers.py",
     'if needle and re.search(r"(?<!\\w)" + re.escape(needle), lowered):',
     'if needle and re.search(r"(?<!\\w)" + re.escape(needle) + r"(?!\\w)", lowered):', "tests/test_niche.py"),
    ("QUALIFIER: priorité problème/budget retirée", "llm_client.py",
     "PRIORITÉ (ce qu'on cherche): une personne qui a un problème métier concret, un budget, ou",
     "PRIORITÉ (ce qu'on cherche): une personne,", "tests/test_niche.py"),
    ("QUALIFIER: vendeurs non rejetés", "llm_client.py",
     "- Vendeurs et autopromotion: l'auteur propose ses propres services, son agence ou son produit,",
     "- Autopromotion: l'auteur propose ses propres services ou son produit,", "tests/test_niche.py"),
    ("QUALIFIER: anciennes niches", "llm_client.py",
     '- niche: exactement "automation_ai" (automatisation IA, scraping, n8n/Make/Zapier, API) ou',
     "- niche: \"Demande de recommandation d'outil\" ou", "tests/test_niche.py"),
    ("QUALIFIER: route b2b_growth retirée", "llm_client.py",
     "  une « Prestation ». Sinon recommander 1 ou 2 outils adaptés (ex: HubSpot, Apollo, Clay,",
     "  une « Prestation ». Sinon recommander 1 ou 2 outils adaptés (ex: un CRM,", "tests/test_niche.py"),
    ("FILTER sans B2B", "llm_client.py",
     '"design, rédaction, génération de leads, cold email, CRM) ?")', '"design, rédaction) ?")', "tests/test_niche.py"),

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
     '"help with", "looking for",', '"help with", "looking for", "shopify developer",', "tests/test_verdict_reasons.py"),
    ("FILTER cite Shopify", "llm_client.py",
     '"intégration Stripe, correctif ou création de site, montage vidéo, design, "',
     '"intégration Stripe, correctif ou création de site, Shopify, montage vidéo, design, "', "tests/test_verdict_reasons.py"),

    # QUALIFIER par défaut, langue et Markdown des brouillons
    ("QUALIFIER par défaut remis sur Gemini", "llm_client.py",
     '"QUALIFIER": "groq:openai/gpt-oss-120b",', '"QUALIFIER": "gemini:gemini-2.5-flash",', "tests/test_llm_client.py"),
    ("Markdown accepté", "llm_client.py",
     "    for marker in MARKDOWN_MARKERS:\n        if marker in text:", "    for marker in ():\n        if marker in text:", "tests/test_drafts.py"),
    ("blocs de code acceptés", "llm_client.py",
     'MARKDOWN_MARKERS = ("**", "```")', 'MARKDOWN_MARKERS = ("**",)', "tests/test_drafts.py"),
    ("consigne de langue retirée", "llm_client.py",
     "IMPÉRATIVEMENT écrits dans la même langue que", "écrits dans la langue de ton choix plutôt que", "tests/test_drafts.py"),
    ("consigne anti-Markdown retirée", "llm_client.py",
     "Texte brut naturel uniquement: AUCUN Markdown", "Markdown autorisé si utile: AUCUNE limite", "tests/test_drafts.py"),
    ("message privé remis en français", "llm_client.py",
     "- dm_closing_script: message privé dans la langue du post, en texte brut.",
     "- dm_closing_script: message privé en français.", "tests/test_drafts.py"),

    # Reddit (flux RSS) et Hacker News (Algolia)
    ("Reddit: auteur repris", "scrapers.py",
     '        "author": "unknown",  # jamais stocké (NLPD)\n        "url": url,\n        "created_at": item.get("createdAt") or "",',
     '        "author": item.get("author") or "unknown",\n        "url": url,\n        "created_at": item.get("createdAt") or "",', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: identifiant t3_ gardé", "scrapers.py",
     '    raw = raw[3:] if raw.startswith("t3_") else raw\n', "", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: URLs en chaînes (refusées par l'Actor)", "scrapers.py",
     '        "urls": [{"url": url} for url in reddit_subreddit_urls(subreddits)],', '        "urls": reddit_subreddit_urls(subreddits),',
     "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: tri hot", "scrapers.py", '        "sort": "new",\n', '        "sort": "hot",\n', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: commentaires inclus", "scrapers.py",
     '        "includeComments": False,', '        "includeComments": True,', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: sans filterKeywords", "scrapers.py",
     '        "filterKeywords": [k.lower() for k in keywords if k],\n', "", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: filterKeywords en casse d'origine", "scrapers.py",
     '"filterKeywords": [k.lower() for k in keywords if k],', '"filterKeywords": [k for k in keywords if k],', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: 100 posts par subreddit", "config.py",
     '    "reddit": 20,  # 20 nouveaux posts par subreddit (maxPostsPerSource)',
     '    "reddit": 100,  # 20 nouveaux posts par subreddit (maxPostsPerSource)', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: recherche au lieu de /new/", "scrapers.py",
     'return [f"https://www.reddit.com/r/{sub}/new/" for sub in subreddits]',
     'return [f"https://www.reddit.com/r/{sub}/search/" for sub in subreddits]', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: sans plafond de facturation", "scrapers.py",
     "            max_total_charge_usd=Decimal(str(config.APIFY_REDDIT_MAX_CHARGE_USD)),\n", "", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: sans timeout", "scrapers.py",
     "            timeout_secs=config.APIFY_REDDIT_TIMEOUT_SECS,\n", "", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: pas de filtre local", "scrapers.py",
     "        if not matched:\n            dropped += 1", "        if False:\n            dropped += 1", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: commentaires gardés", "scrapers.py",
     '    if item.get("type") not in (None, "post"):\n        return None\n', "", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: doublons gardés", "scrapers.py",
     '        if not post or post["id"] in seen_ids:', "        if not post:", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: [removed] gardé", "scrapers.py",
     '    if body.strip() in ("[removed]", "[deleted]"):', "    if False:", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: sans token, run quand même", "scrapers.py",
     "    if not config.APIFY_TOKEN:\n        print(\"  ⚠️ Reddit (Apify): APIFY_API_TOKEN absent",
     "    if False:\n        print(\"  ⚠️ Reddit (Apify): APIFY_API_TOKEN absent", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: erreur Apify non rattrapée", "scrapers.py",
     '    except Exception as e:\n        print(f"  ⚠️ Reddit (Apify): erreur',
     '    except KeyError as e:\n        print(f"  ⚠️ Reddit (Apify): erreur', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: run en échec lu quand même", "scrapers.py",
     '        if status != "SUCCEEDED":', '        if False:', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: dataset nommé ignoré", "scrapers.py",
     'dataset_id = (run.get("namedDatasetIds") or {}).get("posts") or run.get("defaultDatasetId")',
     'dataset_id = run.get("defaultDatasetId")', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: un run par requête", "radar.py",
     '            found = scrapers.scrape_reddit_apify(niche_config["keywords"], niche_config["subreddits"])',
     '            found = [p for k in niche_config["keywords"] for p in scrapers.scrape_reddit_apify([k], niche_config["subreddits"])]', "tests/test_reddit_hn_scrapers.py"),
    ("Reddit joué même désactivé", "radar.py",
     "    for niche in niches if config.platform_enabled(\"reddit\") else []:", "    for niche in niches:", "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: subreddits de la mauvaise niche", "radar.py",
     '            found = scrapers.scrape_reddit_apify(niche_config["keywords"], niche_config["subreddits"])',
     '            found = scrapers.scrape_reddit_apify(niche_config["keywords"], config.NICHES["b2b_growth"]["subreddits"])',
     "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: mots-clés de la sélection seulement", "radar.py",
     '            found = scrapers.scrape_reddit_apify(niche_config["keywords"], niche_config["subreddits"])',
     '            found = scrapers.scrape_reddit_apify([q["keyword"] for q in queries if q.get("niche_name") == niche], niche_config["subreddits"])',
     "tests/test_reddit_hn_scrapers.py"),
    ("Reddit: posts non comptés par requête", "radar.py",
     '            _query_stat(post["query"])["reddit"] += 1', "            pass", "tests/test_reddit_hn_scrapers.py"),
    ("HN joué même désactivé", "radar.py",
     '            if config.platform_enabled("hn"):', "            if True:", "tests/test_reddit_hn_scrapers.py"),
    ("Apify non bloqué en test", "tests/conftest.py",
     '    monkeypatch.setattr(scrapers, "ApifyClient", _blocked)  # jamais de run Apify payant\n', "",
     "tests/test_reddit_hn_scrapers.py"),
    ("HN: stories au lieu d'Ask HN et commentaires", "scrapers.py",
     'HN_TAGS = "(ask_hn,comment)"', 'HN_TAGS = "story"', "tests/test_reddit_hn_scrapers.py"),
    ("HN: fenêtre de 30 jours", "scrapers.py", "HN_WINDOW_DAYS = 7", "HN_WINDOW_DAYS = 30", "tests/test_reddit_hn_scrapers.py"),
    ("HN: statut HTTP ignoré", "scrapers.py",
     '        if response.status_code != 200:\n            print(f"  ⚠️ Hacker News: HTTP',
     '        if False:\n            print(f"  ⚠️ Hacker News: HTTP', "tests/test_reddit_hn_scrapers.py"),
    ("HN: délai dépassé non rattrapé", "scrapers.py",
     '    except Exception as e:\n        print(f"  ⚠️ Hacker News: erreur',
     '    except ValueError as e:\n        print(f"  ⚠️ Hacker News: erreur', "tests/test_reddit_hn_scrapers.py"),
    ("HTML non nettoyé", "scrapers.py",
     '    text = html.unescape(_TAG_RE.sub("", text))', "    text = text", "tests/test_reddit_hn_scrapers.py"),
    ("texte non tronqué", "config.py", "MAX_POST_CHARS = 1500", "MAX_POST_CHARS = 15000", "tests/test_reddit_hn_scrapers.py"),
    ("délai HTTP de 60 s", "config.py", "HTTP_TIMEOUT = 15", "HTTP_TIMEOUT = 60", "tests/test_reddit_hn_scrapers.py"),
    ("URL dans les logs d'erreur", "scrapers.py",
     "_URL_RE.sub('[url]', str(e))", "str(e)", "tests/test_reddit_hn_scrapers.py"),
    ("tableau de bord sans filtre Reddit", "dashboard.py",
     '                    <option value="Reddit">Reddit</option>\n', "", "tests/test_reddit_hn_scrapers.py"),
    ("--explain: âge des posts X seulement", "radar.py",
     "scrapers.format_age(scrapers.post_datetime(post))", 'scrapers.format_age(scrapers.tweet_datetime(post["id"]))', "tests/test_reddit_hn_scrapers.py"),

    # Pipeline e-commerce (produits viraux TikTok)
    ("e-com: 50 commentaires par vidéo", "ecommerce.py",
     '        "commentsPerPost": config.ECOMMERCE_MAX_COMMENTS,', '        "commentsPerPost": 50,', "tests/test_ecommerce.py"),
    ("e-com: vidéos téléchargées", "ecommerce.py",
     '        "shouldDownloadVideos": False,', '        "shouldDownloadVideos": True,', "tests/test_ecommerce.py"),
    ("e-com: sans plafond de facturation", "ecommerce.py",
     "            max_total_charge_usd=Decimal(str(config.ECOMMERCE_MAX_CHARGE_USD)),\n", "", "tests/test_ecommerce.py"),
    ("e-com: plafond à 1 $", "config.py",
     'ECOMMERCE_MAX_CHARGE_USD = float(os.getenv("APIFY_ECOM_MAX_COST_USD") or "0.50")',
     'ECOMMERCE_MAX_CHARGE_USD = float(os.getenv("APIFY_ECOM_MAX_COST_USD") or "1.0")', "tests/test_ecommerce.py"),
    ("e-com: plafond sous le minimum Apify lancé quand même", "ecommerce.py",
     "    if config.ECOMMERCE_MAX_CHARGE_USD < config.APIFY_ECOM_MIN_COST_USD:", "    if False:",
     "tests/test_ecommerce.py"),
    ("e-com: ancienne variable de plafond lue", "config.py",
     'float(os.getenv("APIFY_ECOM_MAX_COST_USD") or "0.50")',
     'float(os.getenv("APIFY_ECOM_MAX_COST_USD") or os.getenv("ECOMMERCE_MAX_CHARGE_USD") or "0.50")',
     "tests/test_ecommerce.py"),
    ("e-com: posts de 30 jours", "config.py", "ECOMMERCE_MAX_AGE_DAYS = 7 ", "ECOMMERCE_MAX_AGE_DAYS = 30 ", "tests/test_ecommerce.py"),
    ("e-com: 1 seul signal suffit", "config.py", "ECOMMERCE_MIN_SIGNALS = 2 ", "ECOMMERCE_MIN_SIGNALS = 1 ", "tests/test_ecommerce.py"),
    ("e-com: seuil d'alerte à 7", "config.py", "ECOMMERCE_ALERT_SCORE = 8 ", "ECOMMERCE_ALERT_SCORE = 7 ", "tests/test_ecommerce.py"),
    ("e-com: signaux sensibles à la casse", "ecommerce.py",
     '                      re.IGNORECASE)', "                      0)", "tests/test_ecommerce.py"),
    ("e-com: pluriels non comptés", "ecommerce.py",
     ' + r")(?:s|es)?(?!\\w)",', ' + r")(?!\\w)",', "tests/test_ecommerce.py"),
    ("e-com: déjà vus non écartés", "ecommerce.py",
     'if post["id"] in seen_ids or database.is_seen(post["id"]) or database.product_exists(post["id"]):',
     'if post["id"] in seen_ids or database.product_exists(post["id"]):', "tests/test_ecommerce.py"),
    ("e-com: produits stockés non écartés", "ecommerce.py",
     'if post["id"] in seen_ids or database.is_seen(post["id"]) or database.product_exists(post["id"]):',
     'if post["id"] in seen_ids or database.is_seen(post["id"]):', "tests/test_ecommerce.py"),
    ("e-com: doublons du run gardés", "ecommerce.py", "        seen_ids.add(post[\"id\"])\n", "", "tests/test_ecommerce.py"),
    ("e-com: commentaires non plafonnés", "ecommerce.py",
     "            if owner and len(comments.setdefault(owner, [])) < config.ECOMMERCE_MAX_COMMENTS:",
     "            if owner and comments.setdefault(owner, []) is not None:", "tests/test_ecommerce.py"),
    ("e-com: dataset partagé non réparti", "ecommerce.py",
     "            if len(video_ids) == 1:\n                owner = video_ids[0]",
     "            if True:\n                owner = video_ids[0]", "tests/test_ecommerce.py"),
    ("e-com: pubs gardées", "ecommerce.py",
     '    if video.get("errorCode") or video.get("isAd") or video.get("isSponsored"):',
     '    if video.get("errorCode"):', "tests/test_ecommerce.py"),
    ("e-com: Markdown accepté dans la fiche", "llm_client.py",
     "        for marker in MARKDOWN_MARKERS:\n            if any(marker in t for t in texts):",
     "        for marker in ():\n            if any(marker in t for t in texts):", "tests/test_ecommerce.py"),
    ("e-com: marge sans niveau", "llm_client.py",
     "        if not self.margin_potential.startswith(MARGIN_LEVELS):", "        if False:", "tests/test_ecommerce.py"),
    ("e-com: 2 mots-clés acceptés", "llm_client.py",
     "    search_keywords: List[str] = Field(min_length=3, max_length=3)",
     "    search_keywords: List[str] = Field(min_length=2, max_length=3)", "tests/test_ecommerce.py"),
    ("e-com: pas de nouvel essai", "llm_client.py",
     "        for provider in providers:\n            for attempt in (1, 2):\n                if self.total_cost >= self.max_cost_per_run:\n                    print(f\"  ⚠️ Plafond de coût atteint ({self.max_cost_per_run}$), analyse produit interrompue\")",
     "        for provider in providers:\n            for attempt in (1,):\n                if self.total_cost >= self.max_cost_per_run:\n                    print(f\"  ⚠️ Plafond de coût atteint ({self.max_cost_per_run}$), analyse produit interrompue\")",
     "tests/test_ecommerce.py"),
    ("e-com: contrefaçons non rejetées", "llm_client.py",
     "   - contrefaçon ou marque protégée (logos, licences: Pokémon, Disney, marques auto officielles...)\n", "", "tests/test_ecommerce.py"),
    ("e-com: produits médicaux non rejetés", "llm_client.py",
     "   - produit médical ou de santé, complément alimentaire, médicament\n", "", "tests/test_ecommerce.py"),
    ("Telegram: marqué notifié même en échec", "ecommerce_telegram.py",
     "        if send_message(format_product_message(product, affiliate), feedback_keyboard(product[\"id\"])):\n            database.mark_product_notified(product[\"id\"])",
     "        database.mark_product_notified(product[\"id\"])\n        if send_message(format_product_message(product, affiliate), feedback_keyboard(product[\"id\"])):", "tests/test_ecommerce.py"),
    ("Telegram: renvoyé à chaque passage", "database.py",
     "            WHERE score >= ? AND notified_at IS NULL", "            WHERE score >= ?", "tests/test_ecommerce.py"),
    ("Telegram: réponse ok non vérifiée", "ecommerce_telegram.py", '    if not body.get("ok"):', "    if False:", "tests/test_ecommerce.py"),
    ("Telegram: guillemets du .env gardés", "ecommerce_telegram.py",
     '    return (value or "").strip().strip("\\"\'").strip()', '    return (value or "")', "tests/test_ecommerce.py"),
    ("Telegram: URL non encodée", "ecommerce_telegram.py",
     '    return "https://www.amazon.com/s?k=" + urllib.parse.quote_plus(keyword.strip())',
     '    return "https://www.amazon.com/s?k=" + keyword.strip()', "tests/test_ecommerce.py"),
    ("Telegram: champs non échappés", "ecommerce_telegram.py",
     '    e = lambda key: html.escape(str(product.get(key) or ""))', '    e = lambda key: str(product.get(key) or "")', "tests/test_ecommerce.py"),
    ("Telegram: 403 sans explication", "ecommerce_telegram.py",
     '    403: "le bot ne peut pas vous écrire: envoyez /start à votre bot depuis votre compte Telegram",\n', "", "tests/test_ecommerce.py"),
    ("Telegram: token dans les logs", "ecommerce_telegram.py",
     '    return text.replace(token, "***") if token else text', "    return text", "tests/test_ecommerce.py"),
    ("Telegram: envoyé en dry-run", "ecommerce_telegram.py",
     '    if dry_run:\n        print(f"  🧪 Dry-run: {len(pending)} fiche(s) Telegram simulée(s), rien envoyé")\n        return 0\n', "", "tests/test_ecommerce.py"),
    ("e-com: dry-run sur la vraie base", "ecommerce.py",
     "    if not dry_run:\n        return _run_ecommerce(dry_run=False)", "    if True:\n        return _run_ecommerce(dry_run=dry_run)", "tests/test_ecommerce.py"),
    ("e-com: migration notified_at absente", "database.py",
     '        for column in ("notified_at DATETIME", "category', '        for column in ("category', "tests/test_ecommerce.py"),
    ("e-com: urllib non bloqué en test", "tests/conftest.py",
     '    monkeypatch.setattr(urllib.request, "urlopen", _blocked)  # Telegram e-commerce (urllib)\n', "", "tests/test_ecommerce.py"),

    # Logs du passage
    ("résultats DDG non comptés", "scrapers.py",
     'RUN_STATS["ddg_results"] += len(search_results)', 'RUN_STATS["ddg_results"] += 0',
     "tests/test_run_logs.py"),
    ("tweet le plus ancien", "scrapers.py",
     "return max(dates) if dates else None", "return min(dates) if dates else None",
     "tests/test_run_logs.py"),
    ('affiliation sensible à la casse', 'affiliate_matcher.py',
     'return "\\n".join(parts).lower()',
     'return "\\n".join(parts)',
     'tests/test_affiliate_matcher.py'),
    ('affiliation sur sous-chaîne', 'affiliate_matcher.py',
     'r"(?<!\\w)" + re.escape(keyword) + r"(?:s|es)?(?!\\w)"',
     're.escape(keyword)',
     'tests/test_affiliate_matcher.py'),
    ('affiliation sans vitrine par défaut', 'affiliate_matcher.py',
     '    if affiliates.get("default_showcase"):\n',
     '    if False:\n',
     'tests/test_affiliate_matcher.py'),
    ('affiliation sans modèle de secours', 'affiliate_matcher.py',
     '    elif os.path.isfile(example_path):',
     '    elif False:',
     'tests/test_affiliate_matcher.py'),
    ('affiliation: catégorie ignorée', 'affiliate_matcher.py',
     'str(product.get("category") or ""),',
     '"",',
     'tests/test_affiliate_matcher.py'),
    ('affiliation: chemin relatif au dossier courant', 'affiliate_matcher.py',
     '    return path if os.path.isabs(path) else os.path.join(PROJECT_DIR, path)',
     '    return path',
     'tests/test_affiliate_matcher.py'),
    ('fiche sans bloc affilié', 'ecommerce_telegram.py',
     '        + (f"\\n{affiliate_section(affiliate)}\\n\\n" if affiliate else "")',
     '        + ""',
     'tests/test_ecommerce.py'),
    ('lien Amazon brut proposé en DM', 'ecommerce_telegram.py',
     '    if _is_raw_amazon(url):',
     '    if False:',
     'tests/test_ecommerce.py'),
    ('fiche sans boutons de feedback', 'ecommerce_telegram.py',
     'format_product_message(product, affiliate), feedback_keyboard(product["id"])',
     'format_product_message(product, affiliate), None',
     'tests/test_ecommerce.py'),
    ('vélocité: 1,5 % pile accepté', 'ecommerce.py',
     'and ratio > config.ECOMMERCE_EMERGING_MIN_COMMENT_RATIO',
     'and ratio >= config.ECOMMERCE_EMERGING_MIN_COMMENT_RATIO',
     'tests/test_ecommerce.py'),
    ('vélocité: 72 h acceptées', 'ecommerce.py',
     'age_hours < config.ECOMMERCE_EMERGING_MAX_AGE_HOURS',
     'age_hours <= config.ECOMMERCE_EMERGING_MAX_AGE_HOURS',
     'tests/test_ecommerce.py'),
    ('vélocité: pas de plafond de likes', 'ecommerce.py',
     '<= likes <= config.ECOMMERCE_EMERGING_MAX_LIKES',
     '<= likes',
     'tests/test_ecommerce.py'),
    ('vélocité: pas de tri', 'ecommerce.py',
     '    kept.sort(key=lambda p: (not p["emerging"], -p["comment_ratio"]))\n',
     '',
     'tests/test_ecommerce.py'),
    ("feedback: clics d'autres conversations acceptés", 'ecommerce_telegram.py',
     '        if str(chat) != chat_id:',
     '        if False:',
     'tests/test_ecommerce.py'),
    ('feedback: getUpdates en dry-run', 'ecommerce_telegram.py',
     '    if dry_run:\n        print("  🧪 Dry-run: feedback',
     '    if False:\n        print("  🧪 Dry-run: feedback',
     'tests/test_ecommerce.py'),
    ('feedback: offset non confirmé', 'ecommerce_telegram.py',
     'str(max(ids) + 1)',
     'str(max(ids))',
     'tests/test_ecommerce.py'),
    ('feedback: long polling de 30 s', 'config.py',
     'ECOMMERCE_FEEDBACK_POLL_TIMEOUT = 1 ',
     'ECOMMERCE_FEEDBACK_POLL_TIMEOUT = 30 ',
     'tests/test_ecommerce.py'),
    ('feedback: verdict quelconque accepté', 'database.py',
     '    if verdict not in FEEDBACK_VALUES:\n        return False\n',
     '',
     'tests/test_ecommerce.py'),
    ('exemples rejetés non transmis', 'ecommerce.py',
     'client.qualify_product(llm_text(post), rejected)',
     'client.qualify_product(llm_text(post))',
     'tests/test_ecommerce.py'),
    ('exemples rejetés absents du prompt', 'llm_client.py',
     '    return _PRODUCT_PROMPT + rejected_examples_block(rejected)',
     '    return _PRODUCT_PROMPT',
     'tests/test_ecommerce.py'),
    ("exemples rejetés: plus ancien d'abord", 'database.py',
     'ORDER BY feedback_at DESC, id DESC',
     'ORDER BY feedback_at ASC, id ASC',
     'tests/test_ecommerce.py'),
    ('exemples rejetés: 10 au lieu de 5', 'config.py',
     'ECOMMERCE_REJECTED_EXAMPLES = 5',
     'ECOMMERCE_REJECTED_EXAMPLES = 10',
     'tests/test_ecommerce.py'),
]


def tracked_files():
    # Fichiers suivis ET nouveaux fichiers non ignorés (un test pas encore commité
    # doit être copié, sinon pytest ne le trouve pas). Certains tests lisent
    # .github/workflows/radar.yml.
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                         cwd=ROOT, capture_output=True, text=True, check=True)
    return sorted({line for line in out.stdout.splitlines()
                   if line and os.path.isfile(os.path.join(ROOT, line))})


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


def check_mutation(base, clean, idx, mutation):
    """Applique une mutation dans sa propre copie et lance son test. Retourne (ligne, échec)."""
    name, rel, old, new, target = mutation
    if not os.path.isfile(os.path.join(clean, target)):
        return f"KO  [{idx:02d}] {name}: fichier de test {target} absent de la copie", True
    work = os.path.join(base, f"m{idx}")
    make_copy(work)
    path = os.path.join(work, rel)
    with open(path, encoding="utf-8") as f:
        source = f.read()
    count = source.count(old)
    if count != 1:
        return f"KO  [{idx:02d}] {name}: texte d'origine trouvé {count} fois dans {rel}", True
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(source.replace(old, new))
    code = run_tests(work, target)
    shutil.rmtree(work, ignore_errors=True)
    if code in (4, 5):
        # 4: fichier ou option introuvable, 5: aucun test collecté. Ce n'est
        # pas une détection: le test n'a pas tourné.
        return f"KO  [{idx:02d}] {name}: pytest code {code}, aucun test exécuté ({target})", True
    killed = code != 0
    return (f"{'OK ' if killed else 'KO '} [{idx:02d}] {name} ({rel}) -> "
            f"{'détectée' if killed else 'NON détectée'} par {target}"), not killed


def main():
    # Chaque mutation a sa propre copie: on peut en lancer plusieurs à la fois
    # (l'import des dépendances depuis /mnt/c prend ~40 s par pytest sous WSL).
    jobs = int(os.getenv("MUTATION_JOBS") or "3")
    failures = 0
    with tempfile.TemporaryDirectory(prefix="radar-mutation-") as base:
        clean = os.path.join(base, "clean")
        make_copy(clean)
        code = run_tests(clean, "tests")
        print(f"{'OK ' if code == 0 else 'KO '} copie non mutée: tests {'verts' if code == 0 else 'en échec'}",
              flush=True)
        if code != 0:
            return 1

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = [pool.submit(check_mutation, base, clean, idx, mutation)
                       for idx, mutation in enumerate(MUTATIONS, 1)]
            for future in futures:  # résultats dans l'ordre des mutations
                line, failed = future.result()
                print(line, flush=True)
                failures += int(failed)

    print(f"\n{len(MUTATIONS) - failures}/{len(MUTATIONS)} mutations détectées")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
