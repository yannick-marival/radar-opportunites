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
    # (montage vidéo, site web, Shopify, automatisation IA)
    SERVICE_NICHE_NAME: {
        "keywords": [
            "cherche un monteur vidéo",
            "looking for a video editor",
            "besoin d'un site web",
            "need a website built",
            "cherche un développeur Shopify",
            "need a shopify developer",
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
        "instagram_hashtags": ["needavideoeditor", "shopifyhelp", "webdesignneeded", "aiautomation"]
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
