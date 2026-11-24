"""
Configuration centrale : niches, mots-clés et paramètres du radar d'opportunités.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Deux niches. Chaque niche a ses subreddits (lus en /new/ par l'Actor Reddit)
# et des mots-clés courts (1 à 2 mots), utilisés:
# - comme requêtes de la rotation pour X (ddgs) et Hacker News (Algolia);
# - comme filterKeywords de l'Actor Reddit puis comme pré-filtre local
#   (insensible à la casse, au début d'un mot: « api » trouve « APIs » mais pas
#   « capital »). Un seul mot-clé suffit; le FILTER puis le QUALIFIER jugent
#   l'intention réelle.
AUTOMATION_NICHE = "automation_ai"
GROWTH_NICHE = "b2b_growth"
NICHES = {
    AUTOMATION_NICHE: {
        "label": "Automatisation IA & Scraping",
        "subreddits": ["n8n", "Make", "zapier", "automation", "webscraping", "AI_Agents", "nocode"],
        "keywords": [
            "automate", "automation", "workflow", "scraper", "scraping", "api", "webhook",
            "ai agent", "n8n", "make", "zapier", "integration", "hire", "freelance",
            "consultant", "help with", "looking for",
        ],
        # Utilisé seulement si Instagram est réactivé (ENABLED_PLATFORMS)
        "instagram_hashtags": ["aiautomation", "nocode", "webscraping"],
    },
    GROWTH_NICHE: {
        "label": "Acquisition B2B & Lead Gen",
        "subreddits": ["SaaS", "Entrepreneur", "smallbusiness", "sales", "leadgeneration", "coldemail", "agency"],
        "keywords": [
            "lead gen", "leads", "outreach", "cold email", "clients", "crm", "hubspot", "apollo",
            "clay", "deliverability", "agency", "looking for", "recommend", "alternative",
            "budget", "pay for",
        ],
        "instagram_hashtags": ["leadgeneration", "coldemail", "b2bsales"],
    },
}


def niche_label(niche: str) -> str:
    """Libellé lisible d'une niche (« automation_ai » -> « Automatisation IA & Scraping »)."""
    return NICHES.get(niche, {}).get("label", niche)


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

# Plateformes actives (séparées par des virgules): x, reddit, hn, tiktok, instagram.
# Par défaut X, Reddit (flux RSS publics) et Hacker News (API Algolia), sans clé.
# Le code TikTok/Instagram (Apify) est conservé: pour le réactiver, ajouter
# tiktok,instagram à ENABLED_PLATFORMS.
DEFAULT_PLATFORMS = "x,reddit,hn"


def parse_platforms(value) -> set:
    """« x, Reddit » -> {"x", "reddit"}; vide ou absent -> DEFAULT_PLATFORMS."""
    return {p.strip().lower() for p in (value or DEFAULT_PLATFORMS).split(",") if p.strip()}


ENABLED_PLATFORMS = parse_platforms(os.getenv("ENABLED_PLATFORMS"))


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

# Reddit via Apify (la recherche et les flux RSS anonymes de Reddit renvoient
# 404/429 depuis ce poste, constaté le 2026-11-24). Listes /r/<sub>/new/ des
# subreddits de chaque niche (NICHES), un run par niche et par passage.
APIFY_REDDIT_ACTOR_ID = os.getenv("APIFY_REDDIT_ACTOR_ID") or "prodiger/reddit-scraper"
# Garde-fous de coût et de durée d'un run Reddit (Actor payé au post)
APIFY_REDDIT_MAX_CHARGE_USD = float(os.getenv("APIFY_REDDIT_MAX_CHARGE_USD") or "0.25")
APIFY_REDDIT_TIMEOUT_SECS = int(os.getenv("APIFY_REDDIT_TIMEOUT_SECS") or "180")
# User-Agent explicite et générique (Hacker News)
HTTP_USER_AGENT = "radar-opportunites/1.0 (personal lead research script)"
HTTP_TIMEOUT = 15  # secondes, Hacker News
# Texte d'un post Reddit ou Hacker News envoyé au FILTER, en caractères
MAX_POST_CHARS = 1500

# Limites de collecte (pour économiser les crédits Apify)
COLLECTION_LIMITS = {
    "tiktok": 10,  # 10 résultats récents par requête
    "instagram": 15,  # 15 posts par hashtag
    "x_twitter": 20,  # 20 tweets récents
    "duckduckgo": 30,  # 30 résultats de recherche par requête
    "reddit": 20,  # 20 nouveaux posts par subreddit (maxPostsPerSource)
    "hn": 30,  # 30 Ask HN ou commentaires par requête
}

# Database
DB_PATH = "leads.db"
