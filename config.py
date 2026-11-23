"""
Configuration centrale : niches, mots-clés et paramètres du radar d'opportunités.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# Configuration des 5 niches lucratives avec mots-clés multilingues
NICHES = {
    "Montage Vidéo / UGC": {
        "keywords": [
            "looking for a video editor",
            "need a tiktok editor",
            "hiring short form editor",
            "cherche monteur tiktok",
            "need ugc creator",
            "looking for content creator"
        ],
        "instagram_hashtags": ["needavideoeditor", "videoeditorneeded", "ugccreator", "contentcreator"]
    },
    "Urgence E-commerce / Shopify": {
        "keywords": [
            "shopify help",
            "shopify bug",
            "store not converting",
            "need a shopify developer",
            "problème shopify",
            "shopify expert needed"
        ],
        "instagram_hashtags": ["shopifyhelp", "shopifydeveloper", "ecommercehelp", "shopifysupport"]
    },
    "Automatisation IA / No-Code": {
        "keywords": [
            "automate my workflow",
            "looking for AI automation",
            "anyone know n8n",
            "need a make.com expert",
            "automatiser mon business",
            "zapier alternative"
        ],
        "instagram_hashtags": ["aiautomation", "nocode", "automation", "workflowautomation"]
    },
    "Création Web / Landing Page": {
        "keywords": [
            "need a landing page",
            "looking for web designer",
            "roast my landing page",
            "besoin d'un site web",
            "need a website fast",
            "website designer needed"
        ],
        "instagram_hashtags": ["webdesignneeded", "landingpage", "websitedesign", "webdeveloper"]
    },
    "Affiliation Outils IA / SaaS": {
        "keywords": [
            "alternative to",
            "best AI tool for",
            "quel outil ia pour",
            "meilleur logiciel pour",
            "looking for a tool",
            "recommend a tool for"
        ],
        "instagram_hashtags": ["aitool", "saastools", "productivity", "businesstools"]
    }
}

# API Keys et Tokens
APIFY_TOKEN = os.getenv("APIFY_TOKEN", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash"
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# Configuration
USE_APIFY_X = os.getenv("USE_APIFY_X", "false").lower() == "true"
MIN_SCORE = int(os.getenv("MIN_SCORE") or "7")
MAX_QUERIES_PER_RUN = int(os.getenv("MAX_QUERIES_PER_RUN") or "6")
MIN_APIFY_CREDIT_PCT = float(os.getenv("MIN_APIFY_CREDIT_PCT") or "10")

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

# Limites de collecte (pour économiser les crédits Apify)
COLLECTION_LIMITS = {
    "tiktok": 10,  # 10 résultats récents par requête
    "instagram": 15,  # 15 posts par hashtag
    "x_twitter": 20,  # 20 tweets récents
    "duckduckgo": 15  # 15 résultats de recherche
}

# Database
DB_PATH = "leads.db"
