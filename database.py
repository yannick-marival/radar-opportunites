"""
Gestion de la base de données SQLite thread-safe avec WAL mode.
"""
import math
import json
import sqlite3
import threading
from datetime import datetime
from typing import Optional, List, Dict, Any
from contextlib import contextmanager
import config

# Thread-local storage pour les connexions
_thread_local = threading.local()


# Fiche de monétisation (lot 3): vide pour les lignes d'avant le lot 3
MONETIZATION_KEYS = ("opportunity_type", "unit_economics", "arbitrage_ch_fr", "monetization_action_plan",
                     "script_hook", "script_demo", "script_cta")
MONETIZATION_COLUMNS = tuple(f"{key} TEXT NOT NULL DEFAULT ''" for key in MONETIZATION_KEYS)
# Pack de publication (lot 6): vide pour les lignes plus anciennes
PACK_KEYS = ("exact_name", "availability_eu", "availability_detail", "screen_text", "voice_over", "post_caption")
PACK_COLUMNS = tuple(f"{key} TEXT NOT NULL DEFAULT ''" for key in PACK_KEYS)
# Kit de lancement (lot 4): liste JSON des fichiers générés dans launches/
LAUNCH_COLUMN = "launch_kit TEXT NOT NULL DEFAULT '[]'"


def close_connection():
    """Ferme la connexion du thread courant (elle sera rouverte à la demande)."""
    conn = getattr(_thread_local, "connection", None)
    if conn is not None:
        conn.close()
        del _thread_local.connection
    _thread_local.path = None


def _get_connection():
    """Obtient une connexion thread-safe à la base de données.

    Si config.DB_PATH a changé (dry-run, tests), l'ancienne connexion est
    fermée et une nouvelle est ouverte sur le bon fichier."""
    if getattr(_thread_local, "path", None) != config.DB_PATH:
        close_connection()
    if not hasattr(_thread_local, "connection"):
        _thread_local.path = config.DB_PATH
        _thread_local.connection = sqlite3.connect(
            config.DB_PATH,
            check_same_thread=False,
            timeout=30.0
        )
        _thread_local.connection.row_factory = sqlite3.Row
        # Activer WAL mode pour de meilleures performances en lecture/écriture concurrente
        _thread_local.connection.execute("PRAGMA journal_mode=WAL")
        _thread_local.connection.execute("PRAGMA synchronous=NORMAL")
    return _thread_local.connection


@contextmanager
def get_db():
    """Context manager pour obtenir une connexion à la base de données."""
    conn = _get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_database():
    """Initialise la base de données avec le schéma des opportunités."""
    with get_db() as conn:
        # Table des opportunités
        conn.execute("""
            CREATE TABLE IF NOT EXISTS opportunities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT UNIQUE NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                platform TEXT NOT NULL,
                niche TEXT NOT NULL,
                score INTEGER NOT NULL,
                monetization_type TEXT NOT NULL,
                estimated_value TEXT NOT NULL,
                original_text TEXT NOT NULL,
                summary TEXT NOT NULL,
                suggested_reply TEXT NOT NULL,
                dm_closing_script TEXT NOT NULL,
                url TEXT NOT NULL,
                status TEXT DEFAULT 'Nouveau',
                revenue REAL DEFAULT 0.0,
                notified INTEGER DEFAULT 0,
                notify_attempts INTEGER DEFAULT 0,
                audit_score INTEGER,
                confidence TEXT,
                auditor_model TEXT
            )
        """)

        # Migration: ajouter les colonnes audit si elles n'existent pas
        # (pour les bases existantes créées avant l'ajout de ces champs)
        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN audit_score INTEGER")
        except sqlite3.OperationalError:
            pass  # La colonne existe déjà

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN confidence TEXT")
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN auditor_model TEXT")
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN notify_attempts INTEGER DEFAULT 0")
        except sqlite3.OperationalError:
            pass

        try:
            conn.execute("ALTER TABLE opportunities ADD COLUMN review_reason TEXT")
        except sqlite3.OperationalError:
            pass

        # Table d'état pour la rotation des requêtes
        conn.execute("""
            CREATE TABLE IF NOT EXISTS state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Posts déjà vus, y compris ceux rejetés (évite de les requalifier).
        # Identifiant, verdict et raison courte (120 caractères, sans pseudo ni
        # lien): pas de texte ni d'auteur (NLPD).
        conn.execute("""
            CREATE TABLE IF NOT EXISTS seen_posts (
                external_id TEXT PRIMARY KEY,
                verdict TEXT NOT NULL,
                first_seen DATETIME DEFAULT CURRENT_TIMESTAMP,
                reason TEXT
            )
        """)
        try:
            conn.execute("ALTER TABLE seen_posts ADD COLUMN reason TEXT")
        except sqlite3.OperationalError:
            pass

        # Index pour les requêtes fréquentes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_external_id ON opportunities(external_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_platform ON opportunities(platform)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON opportunities(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_score ON opportunities(score DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_notified ON opportunities(notified)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_created_at ON opportunities(created_at)")

        # Pipeline e-commerce (produits viraux TikTok). Pas d'auteur ni de
        # commentaire stocké (NLPD): seulement la légende, l'analyse et le lien.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ecommerce_products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT UNIQUE NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                platform TEXT NOT NULL,
                url TEXT NOT NULL,
                caption TEXT NOT NULL,
                buy_signals INTEGER NOT NULL,
                score INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                demand_proof TEXT NOT NULL,
                margin_potential TEXT NOT NULL,
                marketing_angle TEXT NOT NULL,
                search_keywords TEXT NOT NULL,
                video_hook TEXT NOT NULL,
                risks TEXT NOT NULL
            )
        """)
        # Migrations sûres: chaque colonne est ajoutée seulement si elle manque
        for column in ("notified_at DATETIME", "category TEXT NOT NULL DEFAULT ''",
                       "likes INTEGER", "comment_count INTEGER", "comment_ratio REAL",
                       "emerging INTEGER NOT NULL DEFAULT 0",
                       "feedback TEXT", "feedback_at DATETIME", *MONETIZATION_COLUMNS, LAUNCH_COLUMN,
                       *PACK_COLUMNS, "confidence TEXT NOT NULL DEFAULT ''", "business_model TEXT NOT NULL DEFAULT ''",
                       "published_at DATETIME"):
            try:
                conn.execute(f"ALTER TABLE ecommerce_products ADD COLUMN {column}")
            except sqlite3.OperationalError:
                pass

        _ensure_run_costs(conn)

        # Pipeline --trends. Aucun pseudo d'auteur stocké (NLPD): titre, analyse, lien.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT UNIQUE NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                source TEXT NOT NULL,
                community TEXT NOT NULL,
                kind TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                points INTEGER NOT NULL,
                comments INTEGER NOT NULL,
                score INTEGER NOT NULL,
                opportunity_type TEXT NOT NULL,
                name TEXT NOT NULL,
                keyword TEXT NOT NULL,
                keyword_fr TEXT NOT NULL,
                demand_signal TEXT NOT NULL,
                risks TEXT NOT NULL,
                arbitrage TEXT NOT NULL,
                suggest_counts TEXT NOT NULL,
                notified_at DATETIME
            )
        """)

        for column in (*MONETIZATION_COLUMNS, LAUNCH_COLUMN, *PACK_COLUMNS):
            if column.startswith("opportunity_type"):
                continue  # déjà dans le schéma de trends
            try:
                conn.execute(f"ALTER TABLE trends ADD COLUMN {column}")
            except sqlite3.OperationalError:
                pass

        # Purge automatique des opportunités anciennes (NLPD compliance)
        purge_old_opportunities(conn)

        conn.commit()
        print("✅ Base de données initialisée avec succès")


def opportunity_exists(external_id: str) -> bool:
    """Vérifie si une opportunité existe déjà (déduplication)."""
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT 1 FROM opportunities WHERE external_id = ? LIMIT 1",
            (external_id,)
        )
        return cursor.fetchone() is not None


def is_seen(external_id: str) -> bool:
    """True si le post a déjà été traité (retenu ou rejeté)."""
    with get_db() as conn:
        cursor = conn.execute(
            "SELECT 1 FROM seen_posts WHERE external_id = ? LIMIT 1",
            (external_id,)
        )
        return cursor.fetchone() is not None


def mark_seen(external_id: str, verdict: str, reason: Optional[str] = None):
    """Enregistre un post comme vu avec son verdict et une raison courte
    (120 caractères, sans pseudo ni lien). Le premier verdict reste."""
    with get_db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO seen_posts (external_id, verdict, reason) VALUES (?, ?, ?)",
            (external_id, verdict, reason)
        )


def insert_opportunity(
    external_id: str,
    platform: str,
    niche: str,
    score: int,
    monetization_type: str,
    estimated_value: str,
    original_text: str,
    summary: str,
    suggested_reply: str,
    dm_closing_script: str,
    url: str,
    audit_score: Optional[int] = None,
    confidence: Optional[str] = None,
    auditor_model: Optional[str] = None,
    status: str = "Nouveau",
    review_reason: Optional[str] = None
) -> Optional[int]:
    """Insère une nouvelle opportunité si elle n'existe pas déjà."""
    if opportunity_exists(external_id):
        return None

    with get_db() as conn:
        cursor = conn.execute("""
            INSERT INTO opportunities (
                external_id, platform, niche, score, monetization_type,
                estimated_value, original_text, summary, suggested_reply,
                dm_closing_script, url, audit_score, confidence, auditor_model, status, review_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            external_id, platform, niche, score, monetization_type,
            estimated_value, original_text, summary, suggested_reply,
            dm_closing_script, url, audit_score, confidence, auditor_model, status, review_reason
        ))
        conn.commit()
        return cursor.lastrowid


def get_unnotified_opportunities(min_score: int) -> List[Dict[str, Any]]:
    """Récupère les opportunités non notifiées avec un score >= min_score."""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT * FROM opportunities
            WHERE notified = 0 AND score >= ?
            ORDER BY score DESC, created_at DESC
        """, (min_score,))
        return [dict(row) for row in cursor.fetchall()]


def mark_as_notified(opportunity_id: int):
    """Marque une opportunité comme notifiée."""
    with get_db() as conn:
        conn.execute(
            "UPDATE opportunities SET notified = 1 WHERE id = ?",
            (opportunity_id,)
        )
        conn.commit()


# notified: 0 = à envoyer / en échec, 1 = envoyée (Telegram OK), -1 = abandonnée
def record_alert_attempt(opportunity_id: int, sent: bool) -> int:
    """Compte une tentative d'envoi; marque envoyée si Telegram a répondu OK.
    Retourne le nombre total de tentatives."""
    with get_db() as conn:
        conn.execute("""
            UPDATE opportunities
            SET notify_attempts = COALESCE(notify_attempts, 0) + 1,
                notified = CASE WHEN ? THEN 1 ELSE notified END
            WHERE id = ?
        """, (1 if sent else 0, opportunity_id))
        row = conn.execute(
            "SELECT notify_attempts FROM opportunities WHERE id = ?", (opportunity_id,)
        ).fetchone()
        return row["notify_attempts"] if row else 0


def get_alerts_to_retry(min_score: int, max_retries: int) -> List[Dict[str, Any]]:
    """Alertes déjà tentées au moins une fois, non envoyées, avec des renvois restants."""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT * FROM opportunities
            WHERE notified = 0 AND score >= ?
              AND notify_attempts >= 1 AND notify_attempts <= ?
              AND status != 'À vérifier'
            ORDER BY created_at, id
        """, (min_score, max_retries))
        return [dict(row) for row in cursor.fetchall()]


def mark_alert_abandoned(opportunity_id: int):
    """Plus aucun renvoi pour cette alerte."""
    with get_db() as conn:
        conn.execute("UPDATE opportunities SET notified = -1 WHERE id = ?", (opportunity_id,))


def get_all_opportunities(
    platform: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 100
) -> List[Dict[str, Any]]:
    """Récupère toutes les opportunités avec filtres optionnels."""
    query = "SELECT * FROM opportunities WHERE 1=1"
    params = []

    if platform:
        query += " AND platform = ?"
        params.append(platform)

    if status:
        query += " AND status = ?"
        params.append(status)

    query += " ORDER BY score DESC, created_at DESC LIMIT ?"
    params.append(limit)

    with get_db() as conn:
        cursor = conn.execute(query, params)
        return [dict(row) for row in cursor.fetchall()]


def update_opportunity_status(opportunity_id: int, status: str):
    """Met à jour le statut d'une opportunité."""
    with get_db() as conn:
        conn.execute(
            "UPDATE opportunities SET status = ? WHERE id = ?",
            (status, opportunity_id)
        )
        conn.commit()


def update_opportunity_revenue(opportunity_id: int, revenue: float):
    """Met à jour le revenu généré par une opportunité (nombre fini >= 0)."""
    if isinstance(revenue, bool) or not isinstance(revenue, (int, float)) \
            or not math.isfinite(revenue) or revenue < 0:
        raise ValueError(f"Revenu invalide: {revenue!r}")
    with get_db() as conn:
        conn.execute(
            "UPDATE opportunities SET revenue = ? WHERE id = ?",
            (revenue, opportunity_id)
        )
        conn.commit()


def get_stats() -> Dict[str, Any]:
    """Calcule les statistiques globales."""
    with get_db() as conn:
        cursor = conn.execute("""
            SELECT
                COUNT(*) as total,
                COUNT(CASE WHEN status = 'Nouveau' THEN 1 END) as nouveaux,
                COUNT(CASE WHEN status = 'À vérifier' THEN 1 END) as a_verifier,
                COUNT(CASE WHEN status IN ('Contacté', 'En discussion') THEN 1 END) as en_cours,
                COUNT(CASE WHEN status = 'Gagné' THEN 1 END) as gagnes,
                COUNT(CASE WHEN status = 'Perdu' THEN 1 END) as perdus,
                COALESCE(SUM(CASE WHEN revenue >= 0 AND revenue < 1e300
                                  THEN revenue END), 0) as total_revenue
            FROM opportunities
        """)
        row = cursor.fetchone()

        total = row["total"]
        gagnes = row["gagnes"]
        taux_conversion = (gagnes / total * 100) if total > 0 else 0

        return {
            "total": total,
            "nouveaux": row["nouveaux"],
            "a_verifier": row["a_verifier"],
            "en_cours": row["en_cours"],
            "gagnes": gagnes,
            "perdus": row["perdus"],
            "taux_conversion": round(taux_conversion, 1),
            "total_revenue": round(row["total_revenue"], 2)
        }


def purge_old_opportunities(conn=None):
    """Purge les opportunités 'Nouveau', 'À vérifier' et 'Perdu' de plus de 90 jours (NLPD)."""
    if conn is None:
        with get_db() as conn:
            return purge_old_opportunities(conn)

    cursor = conn.execute("""
        DELETE FROM opportunities
        WHERE status IN ('Nouveau', 'À vérifier', 'Perdu')
        AND created_at < datetime('now', '-90 days')
    """)
    deleted = cursor.rowcount
    if deleted > 0:
        print(f"🗑️ Purge automatique: {deleted} opportunité(s) supprimée(s) (>90 jours)")
    conn.execute("DELETE FROM seen_posts WHERE first_seen < datetime('now', '-90 days')")
    try:
        conn.execute("DELETE FROM ecommerce_products WHERE created_at < datetime('now', '-90 days')")
    except sqlite3.OperationalError:
        pass  # table pas encore créée (première initialisation)
    try:
        conn.execute("DELETE FROM trends WHERE created_at < datetime('now', '-90 days')")
    except sqlite3.OperationalError:
        pass
    return deleted


def product_exists(external_id: str) -> bool:
    """Produit e-commerce déjà stocké (déduplication)."""
    with get_db() as conn:
        return conn.execute("SELECT 1 FROM ecommerce_products WHERE external_id = ? LIMIT 1",
                            (external_id,)).fetchone() is not None


def insert_product(product: Dict[str, Any]) -> Optional[int]:
    """Stocke un produit analysé; None s'il existe déjà (même external_id)."""
    if product_exists(product["external_id"]):
        return None
    with get_db() as conn:
        cursor = conn.execute("""
            INSERT INTO ecommerce_products (
                external_id, platform, url, caption, buy_signals, score, product_name,
                demand_proof, margin_potential, marketing_angle, search_keywords, video_hook, risks,
                category, likes, comment_count, comment_ratio, emerging,
                opportunity_type, unit_economics, arbitrage_ch_fr, monetization_action_plan,
                script_hook, script_demo, script_cta, confidence, business_model, {pack}
            ) VALUES ({marks})
        """.format(pack=", ".join(PACK_KEYS), marks=", ".join(["?"] * (27 + len(PACK_KEYS)))), (
            product["external_id"], product["platform"], product["url"], product["caption"],
            product["buy_signals"], product["score"], product["product_name"], product["demand_proof"],
            product["margin_potential"], product["marketing_angle"],
            json.dumps(product["search_keywords"], ensure_ascii=False), product["video_hook"],
            product["risks"], product.get("category") or "", product.get("likes"),
            product.get("comment_count"), product.get("comment_ratio"), int(bool(product.get("emerging"))),
            *(product.get(key) or "" for key in MONETIZATION_KEYS),
            product.get("confidence") or "", product.get("business_model") or "",
            *(product.get(key) or "" for key in PACK_KEYS),
        ))
        conn.commit()
        return cursor.lastrowid


def products_to_notify(min_score: int) -> List[Dict[str, Any]]:
    """Produits notés >= min_score et jamais notifiés (notified_at vide)."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM ecommerce_products
            WHERE score >= ? AND notified_at IS NULL
            ORDER BY score DESC, id
        """, (min_score,)).fetchall()
    products = []
    for row in rows:
        product = dict(row)
        product["search_keywords"] = json.loads(product["search_keywords"] or "[]")
        products.append(product)
    return products


def mark_product_notified(product_id: int):
    """Marque un produit comme notifié (seulement après un OK de Telegram)."""
    with get_db() as conn:
        conn.execute("UPDATE ecommerce_products SET notified_at = datetime('now') WHERE id = ?",
                     (product_id,))
        conn.commit()


FEEDBACK_VALUES = ("approved", "rejected")


def set_product_feedback(product_id: int, verdict: str) -> bool:
    """Verdict de l'utilisateur (boutons Telegram « ✅ Pépite » / « ❌ Rejeter »).
    Le dernier clic l'emporte. False si le verdict est inconnu ou le produit absent."""
    if verdict not in FEEDBACK_VALUES:
        return False
    with get_db() as conn:
        cursor = conn.execute(
            "UPDATE ecommerce_products SET feedback = ?, feedback_at = datetime('now') WHERE id = ?",
            (verdict, product_id))
        conn.commit()
        return cursor.rowcount == 1


def mark_product_published(product_id: int) -> bool:
    """Bouton Telegram « 📤 Publié »: la fiche a vraiment été publiée (mesure de
    conversion). Le premier clic fait foi. False si le produit est absent."""
    with get_db() as conn:
        cursor = conn.execute(
            "UPDATE ecommerce_products SET published_at = COALESCE(published_at, datetime('now')) WHERE id = ?",
            (product_id,))
        conn.commit()
        return cursor.rowcount == 1


def recent_rejected_products(limit: int) -> List[Dict[str, Any]]:
    """Derniers produits marqués « rejected » (plus récent d'abord), pour le QUALIFIER."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT product_name, category, search_keywords FROM ecommerce_products
            WHERE feedback = 'rejected'
            ORDER BY feedback_at DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()
    products = []
    for row in rows:
        product = dict(row)
        product["search_keywords"] = json.loads(product["search_keywords"] or "[]")
        products.append(product)
    return products


# --- Tendances (--trends) ------------------------------------------------------

def trend_exists(external_id: str) -> bool:
    with get_db() as conn:
        return conn.execute("SELECT 1 FROM trends WHERE external_id = ?", (external_id,)).fetchone() is not None


def insert_trend(trend: Dict[str, Any]) -> Optional[int]:
    """Stocke une tendance analysée. None si elle existe déjà."""
    with get_db() as conn:
        try:
            cursor = conn.execute("""
                INSERT INTO trends (external_id, source, community, kind, url, title, points, comments, score,
                                    opportunity_type, name, keyword, keyword_fr, demand_signal, risks, arbitrage,
                                    suggest_counts, unit_economics, arbitrage_ch_fr, monetization_action_plan,
                                    script_hook, script_demo, script_cta, {pack})
                VALUES ({marks})
            """.format(pack=", ".join(PACK_KEYS), marks=", ".join(["?"] * (23 + len(PACK_KEYS)))), (trend["external_id"], trend["source"], trend["community"], trend["kind"], trend["url"],
                  trend["title"], trend["points"], trend["comments"], trend["score"], trend["opportunity_type"],
                  trend["name"], trend["keyword"], trend["keyword_fr"], trend["demand_signal"], trend["risks"], trend["arbitrage"],
                  json.dumps(trend.get("suggest_counts") or {}),
                  *(trend.get(key) or "" for key in MONETIZATION_KEYS[1:]),
                  *(trend.get(key) or "" for key in PACK_KEYS)))
        except sqlite3.IntegrityError:
            return None
        conn.commit()
        return cursor.lastrowid


def trends_to_notify(min_score: int) -> List[Dict[str, Any]]:
    """Tendances notées >= min_score et jamais notifiées."""
    with get_db() as conn:
        rows = conn.execute("""
            SELECT * FROM trends WHERE score >= ? AND notified_at IS NULL ORDER BY score DESC, id
        """, (min_score,)).fetchall()
    trends = []
    for row in rows:
        trend = dict(row)
        trend["suggest_counts"] = json.loads(trend["suggest_counts"] or "{}")
        trends.append(trend)
    return trends


def set_launch_kit(table: str, external_id: str, paths: List[str]):
    """Fichiers du kit de lancement d'un produit (ecommerce_products) ou d'une tendance (trends)."""
    if table not in ("ecommerce_products", "trends"):
        raise ValueError(f"table inconnue: {table}")
    with get_db() as conn:
        conn.execute(f"UPDATE {table} SET launch_kit = ? WHERE external_id = ?", (json.dumps(paths), external_id))
        conn.commit()


def mark_trend_notified(trend_id: int):
    """Marque une tendance comme notifiée (seulement après un OK de Telegram)."""
    with get_db() as conn:
        conn.execute("UPDATE trends SET notified_at = datetime('now') WHERE id = ?", (trend_id,))
        conn.commit()


# --- Comptabilité des passages (budget.py) ------------------------------------

def _ensure_run_costs(conn):
    """Table run_costs: un passage réel par ligne, sans pseudo ni texte de post."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS run_costs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            mode TEXT NOT NULL,
            apify_cost_usd REAL NOT NULL DEFAULT 0,
            llm_cost_usd REAL NOT NULL DEFAULT 0,
            items_analyzed INTEGER NOT NULL DEFAULT 0,
            alerts_sent INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_run_costs_timestamp ON run_costs(timestamp)")


def record_run_cost(mode: str, apify_cost_usd: float, llm_cost_usd: float,
                    items_analyzed: int, alerts_sent: int):
    """Enregistre le coût d'un passage (date UTC)."""
    with get_db() as conn:
        _ensure_run_costs(conn)
        conn.execute("""
            INSERT INTO run_costs (mode, apify_cost_usd, llm_cost_usd, items_analyzed, alerts_sent)
            VALUES (?, ?, ?, ?, ?)
        """, (mode, float(apify_cost_usd or 0), float(llm_cost_usd or 0), int(items_analyzed or 0),
              int(alerts_sent or 0)))
        conn.commit()


def _ensure_source_costs(conn):
    """Table source_costs: part du coût d'un passage par source (bilan du dimanche)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS source_costs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            mode TEXT NOT NULL,
            source TEXT NOT NULL,
            apify_cost_usd REAL NOT NULL DEFAULT 0,
            llm_cost_usd REAL NOT NULL DEFAULT 0
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_source_costs_timestamp ON source_costs(timestamp)")


def record_source_costs(mode: str, costs: Dict[str, Dict[str, float]]):
    """Une ligne par source du passage: {source: {"apify": $, "llm": $}} (date UTC)."""
    with get_db() as conn:
        _ensure_source_costs(conn)
        conn.executemany("""
            INSERT INTO source_costs (mode, source, apify_cost_usd, llm_cost_usd) VALUES (?, ?, ?, ?)
        """, [(mode, source, float(c.get("apify") or 0), float(c.get("llm") or 0)) for source, c in costs.items()])
        conn.commit()


def costs_since_days(days: int) -> float:
    """Dépense totale (Apify + LLM) des passages des `days` derniers jours."""
    with get_db() as conn:
        _ensure_run_costs(conn)
        row = conn.execute("""
            SELECT COALESCE(SUM(apify_cost_usd + llm_cost_usd), 0) AS total FROM run_costs
            WHERE timestamp >= datetime('now', ?)
        """, (f"-{int(days)} days",)).fetchone()
    return float(row["total"])


def get_state(key: str, default: str = "0") -> str:
    """Récupère une valeur d'état."""
    with get_db() as conn:
        cursor = conn.execute("SELECT value FROM state WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row["value"] if row else default


def set_state(key: str, value: str):
    """Définit une valeur d'état."""
    with get_db() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO state (key, value, updated_at)
            VALUES (?, ?, datetime('now'))
        """, (key, value))
        conn.commit()


def make_external_id(platform: str, native_id: str) -> str:
    """Crée un external_id préfixé par la plateforme."""
    return f"{platform.lower()}:{native_id}"


if __name__ == "__main__":
    # Test de la base de données
    init_database()
    print("Test d'insertion...")

    test_id = insert_opportunity(
        external_id=make_external_id("tiktok", "test_123"),
        platform="TikTok",
        niche="Test",
        score=8,
        monetization_type="Prestation",
        estimated_value="500$",
        original_text="Test post",
        summary="Test résumé",
        suggested_reply="Test réponse",
        dm_closing_script="Test DM",
        url="https://example.com"
    )

    if test_id:
        print(f"✅ Opportunité de test insérée (ID: {test_id})")
        stats = get_stats()
        print(f"✅ Stats: {stats}")
    else:
        print("⚠️ L'opportunité existe déjà (normal si re-exécuté)")
