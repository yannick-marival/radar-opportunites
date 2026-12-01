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

# ---------------------------------------------------------------------------
# Pipeline e-commerce (produits viraux TikTok): radar.py --ecommerce
# ---------------------------------------------------------------------------
APIFY_TIKTOK_ACTOR_ID = os.getenv("APIFY_TIKTOK_ACTOR_ID") or "clockworks/tiktok-scraper"
# Recherche de VIDÉOS (searchQueries + searchSection "/video") filtrée sur la dernière
# semaine (videoSearchDateFilter): les hashtags n'ont ni tri ni filtre de date et
# renvoyaient surtout des vidéos de 2022 (19 sur 20 de plus de 7 jours, run du 2026-11-24).
ECOMMERCE_SEARCH_QUERIES = [
    q.strip() for q in (os.getenv("ECOMMERCE_SEARCH_QUERIES")
                        or "tiktok made me buy it,cool gadgets you need,didnt know i needed,problem solving products").split(",")
    if q.strip()
]
TIKTOK_SEARCH_DATE_FILTERS = ("ALL_TIME", "PAST_24_HOURS", "PAST_WEEK", "PAST_MONTH", "LAST_3_MONTHS",
                              "LAST_6_MONTHS")  # valeurs du schéma d'entrée de l'Actor
ECOMMERCE_SEARCH_DATE_FILTER = os.getenv("ECOMMERCE_SEARCH_DATE_FILTER") or "PAST_MONTH"
ECOMMERCE_RESULTS_PER_QUERY = int(os.getenv("ECOMMERCE_RESULTS_PER_QUERY") or "10")  # resultsPerPage
ECOMMERCE_MAX_COMMENTS = int(os.getenv("ECOMMERCE_MAX_COMMENTS") or "5")  # commentsPerPost
# Fenêtre élargie de 7 à 30 jours le 2026-12-01 (run 46625316050: 2 vidéos analysées sur 24).
# Seules les vidéos dont la date est connue et plus ancienne sont écartées: date absente = gardée.
ECOMMERCE_MAX_AGE_DAYS = 30          # filtre Python sur createTimeISO
# Prix par événement de clockworks/tiktok-scraper (pricingInfo du run du 2026-11-24, en $):
# l'estimation du coût d'un run en dépend. Les commentaires coûtent le plus cher: 323
# commentaires = 0,40 $ sur un run de 0,50 $.
TIKTOK_EVENT_PRICES = {"actor-start": 0.001, "result": 0.0037, "filter-applied": 0.0013,
                       "comment-dataset-item": 0.00125}
# Plafond de facturation Apify par run TikTok (max_total_charge_usd). L'API refuse moins de
# 0,50 $ pour clockworks/tiktok-scraper (« Maximum cost per run is less than the allowed
# minimum of $0.50 »). Apify arrête le run au plafond: au-delà, les vidéos sont perdues.
APIFY_ECOM_MIN_COST_USD = 0.50
ECOMMERCE_MAX_CHARGE_USD = float(os.getenv("APIFY_ECOM_MAX_COST_USD") or "0.50")
ECOMMERCE_TIMEOUT_SECS = int(os.getenv("ECOMMERCE_TIMEOUT_SECS") or "300")
# Occurrences de signaux d'achat exigées dans les commentaires avant tout appel IA. 1 par
# défaut: avec 5 commentaires par vidéo, en exiger 2 écartait 22 vidéos récentes sur 36
# (run du 2026-11-25).
ECOMMERCE_MIN_BUY_SIGNALS = int(os.getenv("ECOMMERCE_MIN_BUY_SIGNALS") or "1")
ECOMMERCE_ALERT_SCORE = int(os.getenv("ECOMMERCE_ALERT_SCORE") or "7")  # fiche Telegram si score >= 7
# Signaux d'achat cherchés dans les COMMENTAIRES seulement (insensible à la casse): la légende
# est écrite par le créateur (« link in bio », « prices », « storefront »), ce n'est pas une
# preuve de demande. Les réponses du créateur dans ses propres commentaires sont écartées.
ECOMMERCE_BUY_SIGNALS = ["where to buy", "need this", "link", "buy", "price", "amazon",
                         "lien", "acheter", "prix", "want",
                         # formulations courantes des acheteurs TikTok
                         "how much", "ordered", "worth it", "need", "shop", "store",
                         "drop the link", "got mine"]
# Compilations multi-produits d'influenceurs, écartées avant tout appel IA (run du
# 2026-11-24: 7 vidéos notées 2-3/10 sur 8 étaient de ce type). Légende contenant:
# - un nombre >= 3 suivi d'au plus 3 mots puis finds / must-haves / products / gadgets...
#   (« 20 Amazon finds », « 20 UNIQUE AMAZON MUST-HAVES »);
# - « storefront » (vitrine du créateur) ou « promo code(s) ».
ECOMMERCE_COMPILATION_MIN_COUNT = 3
ECOMMERCE_COMPILATION_NOUNS = ["finds", "must-haves", "must haves", "musthaves", "products", "gadgets",
                               "items", "things", "essentials", "deals"]
ECOMMERCE_COMPILATION_WORDS = ["storefront", "promo code", "promo codes"]
# Pub déguisée: légende avec un marqueur de sponsoring (mot entier, « #adhd » n'en est pas un)
ECOMMERCE_SPONSOR_MARKERS = ["#ad", "#sponsored", "paid partnership", "commission earned"]
# Score de vélocité (pré-filtre mathématique, avant IA): une vidéo récente au fort taux
# de commentaires mais aux likes encore modérés est une tendance naissante, analysée en premier.
ECOMMERCE_EMERGING_MAX_AGE_HOURS = 72
ECOMMERCE_EMERGING_MIN_COMMENT_RATIO = 0.015   # commentaires / likes > 1,5 %
ECOMMERCE_EMERGING_MIN_LIKES = 2000
ECOMMERCE_EMERGING_MAX_LIKES = 50000
# Repli quand la vidéo n'a aucun commentaire compté (commentCount 0 ou absent): partages /
# likes, puis vues par heure si les partages manquent aussi. Sur le run du 2026-11-24, le
# ratio partages / likes est bien plus haut que celui des commentaires (souvent 10 à 60 %).
ECOMMERCE_EMERGING_MIN_SHARE_RATIO = 0.15      # partages / likes > 15 %
ECOMMERCE_EMERGING_MIN_VIEWS_PER_HOUR = 1000   # vues / âge en heures
# Apprentissage: derniers produits rejetés (bouton « ❌ Rejeter ») montrés au QUALIFIER
ECOMMERCE_REJECTED_EXAMPLES = 5
# Délai minimal entre deux analyses LLM e-commerce (limites par minute de Groq: au-delà de
# 7 analyses d'affilée, des 429 le 2026-11-24)
ECOMMERCE_LLM_MIN_INTERVAL_SECS = float(os.getenv("ECOMMERCE_LLM_MIN_INTERVAL_SECS") or "4")
ECOMMERCE_FEEDBACK_POLL_TIMEOUT = 1  # secondes de long polling getUpdates (court)
# Liens d'affiliation: affiliates.json (personnel, ignoré par git), sinon le modèle
AFFILIATES_PATH = os.getenv("AFFILIATES_PATH") or "affiliates.json"
AFFILIATES_EXAMPLE_PATH = "affiliates.example.json"

# Database
DB_PATH = "leads.db"

# Gouvernance financière (budget.py, weekly_report.py)
# Budget de dépense (Apify + LLM) sur 7 jours glissants, tous modes confondus. Un run
# Apify payant est sauté si dépense des 7 jours + plafond du run > ce budget; les
# sources gratuites et l'analyse LLM continuent.
WEEKLY_MAX_BUDGET_USD = float(os.getenv("WEEKLY_MAX_BUDGET_USD") or "2.0")
# --weekly-report: opportunités comptées dans le coût par opportunité et le Top 3
WEEKLY_REPORT_MIN_SCORE = int(os.getenv("WEEKLY_REPORT_MIN_SCORE") or "7")

# Pipeline gratuit --trends (trends.py): Reddit JSON public, API officielle Hacker News,
# indice Google Suggest. Aucun Apify, aucune clé.
def _switch(name: str) -> bool:
    """Interrupteur désactivé par défaut: « 1 », « true », « yes » ou « oui » l'activent."""
    return (os.getenv(name) or "false").strip().lower() in ("1", "true", "yes", "oui")


def _csv(value: str):
    return [v.strip() for v in value.split(",") if v.strip()]


TRENDS_PRODUCT_SUBS = _csv(os.getenv("TRENDS_PRODUCT_SUBS")
                           or "BuyItForLife,ShutUpAndTakeMyMoney,GoodValue,amazonfinds")
TRENDS_SAAS_SUBS = _csv(os.getenv("TRENDS_SAAS_SUBS") or "SomebodyMakeThis,microsaas,SaaS,Entrepreneur")
# Reddit via l'API officielle OAuth (appli « script » sur reddit.com/prefs/apps, jeton
# « application only », lecture seule). Sans identifiants: Reddit ignoré, le reste continue.
REDDIT_CLIENT_ID = (os.getenv("REDDIT_CLIENT_ID") or "").strip().strip('"').strip("'")
REDDIT_CLIENT_SECRET = (os.getenv("REDDIT_CLIENT_SECRET") or "").strip().strip('"').strip("'")
# Repli PAYANT, désactivé par défaut: sans identifiants OAuth (création d'appli Reddit
# refusée « max clients have been reached », constaté le 2026-11-28), lire les listes
# /hot/ des mêmes subreddits via l'Actor Reddit d'Apify (APIFY_REDDIT_ACTOR_ID).
TRENDS_REDDIT_VIA_APIFY = (os.getenv("TRENDS_REDDIT_VIA_APIFY") or "false").strip().lower() in ("1", "true", "yes", "oui")
TRENDS_APIFY_REDDIT_POSTS_PER_SUB = int(os.getenv("TRENDS_APIFY_REDDIT_POSTS_PER_SUB") or "15")
TRENDS_APIFY_REDDIT_MAX_CHARGE_USD = float(os.getenv("TRENDS_APIFY_REDDIT_MAX_CHARGE_USD") or "0.15")
TRENDS_REDDIT_LISTINGS = ["hot", "new"]
# X (Twitter) via l'Actor X d'Apify (APIFY_ACTORS["x_twitter"], payé au tweet), PAYANT et
# désactivé par défaut. Un run par famille (produits / idées d'outils), TRENDS_X_ITEMS_PER_QUERY
# tweets par requête (20 au minimum pour l'Actor), plafond TRENDS_X_MAX_CHARGE_USD par passage.
TRENDS_X_VIA_APIFY = (os.getenv("TRENDS_X_VIA_APIFY") or "false").strip().lower() in ("1", "true", "yes", "oui")
TRENDS_X_PRODUCT_QUERIES = _csv(os.getenv("TRENDS_X_PRODUCT_QUERIES")
                                or "tiktok made me buy it,best purchase this year,where can I buy")
TRENDS_X_SAAS_QUERIES = _csv(os.getenv("TRENDS_X_SAAS_QUERIES")
                             or "someone should build,is there an app that,I would pay for a tool")
TRENDS_X_ITEMS_PER_QUERY = max(20, int(os.getenv("TRENDS_X_ITEMS_PER_QUERY") or "20"))
TRENDS_X_MAX_CHARGE_USD = float(os.getenv("TRENDS_X_MAX_CHARGE_USD") or "0.06")
TRENDS_X_MIN_LIKES = 20                  # X: likes >= 20 (0 tweet à 50 le 2026-11-29) ...
TRENDS_X_SAAS_MIN_LIKES = 10             # (idées d'outils: >= 10, ces tweets ont peu de likes)
TRENDS_X_MIN_REPLIES = 10                # ... ou >= 10 réponses
TRENDS_REDDIT_LIMIT = 25                 # posts par liste
# Hacker News et Product Hunt: en pause par défaut depuis le 2026-11-30 (bruit: aucune
# opportunité >= 7/10, et chaque post retenu prend un appel LLM et une place du plafond
# d'analyses). « true » (variable GitHub) pour les réactiver.
TRENDS_HACKER_NEWS = _switch("TRENDS_HACKER_NEWS")
TRENDS_PRODUCT_HUNT = _switch("TRENDS_PRODUCT_HUNT")
TRENDS_HN_LISTS = [("showstories", "Show HN"), ("askstories", "Ask HN")]
TRENDS_HN_MAX_ITEMS = 30                 # items lus par liste (un appel chacun)
TRENDS_MAX_AGE_HOURS = 72
TRENDS_REDDIT_MIN_SCORE = 40             # Reddit: score >= 40 ...
TRENDS_REDDIT_MIN_COMMENTS = 12          # ... ou >= 12 commentaires
TRENDS_HN_MIN_SCORE = 30
TRENDS_MAX_ANALYSES = int(os.getenv("TRENDS_MAX_ANALYSES") or "10")  # analyses LLM par passage
TRENDS_ALERT_SCORE = int(os.getenv("TRENDS_ALERT_SCORE") or "7")     # fiche Telegram si score >= 7
# Indice d'arbitrage: (pays gl, langue hl), États-Unis en premier (référence). Mot-clé anglais
# pour hl=en, français pour hl=fr: un mot anglais donne les mêmes suggestions partout.
TRENDS_SUGGEST_MARKETS = [("us", "en"), ("ch", "fr"), ("fr", "fr")]
TRENDS_REQUEST_PAUSE_SECS = 1            # entre deux requêtes Reddit ou Google
TRENDS_USER_AGENT = "radar-opportunites/1.0 (trends; personal research script)"
# Flux RSS sans clé: Product Hunt (nouveaux produits et outils) et Google News US
# (tendances produits grand public). Sans votes ni commentaires: ils échappent au seuil
# d'engagement, mais au plus TRENDS_RSS_MAX_PER_SOURCE analyses par flux et par passage,
# en plus de TRENDS_MAX_ANALYSES.
TRENDS_PRODUCT_HUNT_FEED = "https://www.producthunt.com/feed"
TRENDS_GNEWS_URL = "https://news.google.com/rss/search"
# Une seule recherche par défaut, resserrée sur les signaux de rupture ou de viralité
# (opérateur OR de Google News; les virgules séparent plusieurs recherches).
TRENDS_GNEWS_QUERIES = _csv(os.getenv("TRENDS_GNEWS_QUERIES")
                            or '"sold out" gadget OR "viral on TikTok" product OR "everyone is buying"')
# Google Trends, flux RSS officiel des recherches en forte hausse, un flux par pays
# (sans clé). Sujets culturels, jeux, sorties, événements commerciaux ou saisonniers:
# le QUALIFIER cherche les produits dérivés légaux, accessoires ou logiciels à promouvoir.
TRENDS_GTRENDS_URL = "https://trends.google.com/trending/rss"
TRENDS_GTRENDS_GEOS = [g.upper() for g in _csv(os.getenv("TRENDS_GTRENDS_GEOS") or "CH,US")]
TRENDS_GTRENDS_NEWS = 3                  # titres d'actualité liés transmis au LLM
# Garde-fous en code après la qualification IA (guardrails.py). Marques et licences
# protégées: fiche plafonnée à 6/10 (jamais envoyée) et risque ajouté. Liste remplaçable
# par PROTECTED_BRANDS (virgules).
PROTECTED_BRANDS = _csv(os.getenv("PROTECTED_BRANDS") or (
    "Disney,Marvel,Spider-Man,Pixar,Star Wars,DC Comics,Batman,Superman,Harry Potter,Warner Bros,"
    "Nintendo,Pokémon,Super Mario,Zelda,Sony,PlayStation,Xbox,Apple,iPhone,AirPods,iPad,Samsung,"
    "Lego,Barbie,Mattel,Hasbro,Hello Kitty,Sanrio,Minecraft,Fortnite,Roblox,GTA,Grand Theft Auto,"
    "Rockstar Games,Call of Duty,Nike,Adidas,Gucci,Louis Vuitton,Chanel,Rolex,Dyson,Labubu,Pop Mart,"
    "Funko,NFL,NBA,FIFA,UEFA,Champions League,Bundesliga,Premier League,Ligue 1,LaLiga,FC Bayern,Bayern,"
    "HSV,Borussia Dortmund,Real Madrid,FC Barcelona,Barca,Manchester United,Manchester City,Liverpool FC,"
    "Chelsea FC,Juventus,PSG,Paris Saint-Germain,Olympique de Marseille"))
GUARD_BRAND_MAX_SCORE = 6
GUARD_US_ONLY_MAX_SCORE = 6              # précommande ou édition limitée US, non affiliable en Europe
GUARD_PERSON_MAX_SCORE = 6               # sujet Google Trends = nom de personne sans sortie produit
GUARD_COMMERCIAL_EVENTS = ["black friday", "cyber monday", "prime day", "singles day", "christmas",
                           "noël", "weihnachten", "halloween", "valentine", "saint valentin",
                           "mother's day", "father's day", "fête des mères", "fête des pères",
                           "back to school", "rentrée", "soldes"]
IMPULSE_PRICE_MAX_USD = float(os.getenv("IMPULSE_PRICE_MAX_USD") or "150")  # avertissement au-delà
IMPULSE_PRICE_RANGE_USD = "15-80 $"      # zone d'achat impulsif TikTok (texte de l'avertissement)
# Garde-fou marge (CFO): prix estimé < 10 $ (commission de quelques centimes) ou disponibilité
# EU/CH non vérifiée -> note plafonnée à 6, sous le seuil d'envoi de 7.
GUARD_MARGIN_MAX_SCORE = 6
CFO_MIN_PRICE_USD = 10.0
# Garde-fou gain minime: gain estimé par vente (montant après « soit » ou « marge » dans
# unit_economics, borne haute) < 2 CHF -> note plafonnée à 6. CHF, EUR et USD comparés tels
# quels (ordre de grandeur). Constaté le 2026-11-28: CD noté 7/10 pour 0,6-1 CHF par vente.
GUARD_MIN_GAIN_PER_SALE = float(os.getenv("GUARD_MIN_GAIN_PER_SALE") or "2")
GUARD_LOW_GAIN_MAX_SCORE = 6
# « Potentiel Boutique » si marge nette prudente > 12 CHF ET marché CH/FR vierge, sinon « Affiliation rapide »
BOUTIQUE_MIN_NET_MARGIN_CHF = 12.0
# Suivi UTM ajouté au lien vitrine Beacons des fiches (utm_campaign = radar-<id de la fiche>).
# Un lien par plateforme (libellé, utm_source) pour distinguer les clics TikTok, YouTube et Instagram dans Beacons.
STOREFRONT_UTM = {"utm_medium": "video"}
STOREFRONT_UTM_SOURCES = (("TikTok", "tiktok"), ("YouTube", "youtube"), ("Instagram", "instagram"))
# Pack de publication des fiches Telegram (lot 6). Vitrine quand affiliates.json est
# absent (GitHub Actions) ou qu'aucune règle ne correspond.
DEFAULT_STOREFRONT_URL = os.getenv("DEFAULT_STOREFRONT_URL") or "https://beacons.ai/yanpolak"
PUBLISH_LINKS = [("CapCut", "https://www.capcut.com/editor"),
                 ("TikTok", "https://www.tiktok.com/tiktokstudio/upload"),
                 ("YouTube Studio", "https://studio.youtube.com"),
                 ("Instagram", "https://www.instagram.com/")]
# Voix off MP3 gratuite (edge-tts) envoyée après chaque fiche >= VOICE_OVER_MIN_SCORE
VOICE_OVER_AUDIO = (os.getenv("VOICE_OVER_AUDIO") or "true").strip().lower() in ("1", "true", "yes", "oui")
VOICE_OVER_MIN_SCORE = 7
TTS_VOICE = os.getenv("TTS_VOICE") or "fr-FR-HenriNeural"
TTS_TIMEOUT_SECS = 60
TRENDS_RSS_MAX_PER_SOURCE = int(os.getenv("TRENDS_RSS_MAX_PER_SOURCE") or "5")  # par flux (et par pays)
TRENDS_RSS_MAX_BYTES = 2_000_000         # flux plus gros refusé

# Usine de lancement (launchpad.py): kit prêt à déployer si score >= LAUNCH_MIN_SCORE, dans
# LAUNCHES_DIR (relatif au dossier du projet, ignoré par git)
LAUNCHES_DIR = os.getenv("LAUNCHES_DIR") or "launches"
# Fiches Telegram: liens de vérification (Meta Ad Library CH, Google Trends CH, AliExpress)
# à partir de ce score
VERIFY_LINKS_MIN_SCORE = int(os.getenv("VERIFY_LINKS_MIN_SCORE") or "7")
# Prix réels constatés (price_probe.py): une recherche DuckDuckGo gratuite avant chaque
# analyse produit; les prix CHF/EUR/USD des résultats sont donnés au QUALIFIER
PRICE_LOOKUP = (os.getenv("PRICE_LOOKUP") or "true").lower() == "true"
PRICE_SEARCH_RESULTS = 10
PRICE_MAX_RESULTS = 8
PRICE_MIN_AMOUNT = 0.5
PRICE_MAX_AMOUNT = 10000
LAUNCH_MIN_SCORE = int(os.getenv("LAUNCH_MIN_SCORE") or "7")
