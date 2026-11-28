"""
Bilan hebdomadaire (radar.py --weekly-report): dépenses des 7 derniers jours
(table run_costs), coût par opportunité notée >= WEEKLY_REPORT_MIN_SCORE, décompte par
source de --trends et --ecommerce (éléments stockés, notés >= WEEKLY_REPORT_MIN_SCORE, fiches
envoyées, coût de la table source_costs) et Top 3 des meilleures opportunités (radar,
e-commerce et --trends confondus), envoyé sur Telegram.

Avec --dry-run: le bilan est affiché, rien n'est envoyé, et leads.db est ouvert en
lecture seule (aucune écriture, aucune migration).
"""
import html
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import config
import database
import ecommerce_telegram

TITLE_MAX_CHARS = 80


def _since(now: datetime) -> str:
    return (now - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")


def _rows(conn, sql: str, params: tuple) -> List[Dict[str, Any]]:
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    except sqlite3.OperationalError:
        return []  # table absente (base ancienne, ouverte en lecture seule)


def by_source(conn, since: str, min_score: int) -> List[Dict[str, Any]]:
    """Par source (« Reddit », « X », « TikTok »...): éléments stockés, notés >= min_score,
    fiches envoyées et coût de la semaine. Les plus chères d'abord, puis les plus utiles."""
    rows: Dict[str, Dict[str, Any]] = {}

    def row(source: str) -> Dict[str, Any]:
        return rows.setdefault(source, {"source": source, "stored": 0, "hits": 0, "sent": 0, "cost": 0.0})

    for table, column in (("trends", "source"), ("ecommerce_products", "platform")):
        for r in _rows(conn, f"""
            SELECT {column} AS source, COUNT(*) AS stored, COALESCE(SUM(score >= ?), 0) AS hits,
                   COALESCE(SUM(notified_at IS NOT NULL), 0) AS sent
            FROM {table} WHERE created_at >= ? GROUP BY {column}
        """, (min_score, since)):
            target = row(r["source"])
            for key in ("stored", "hits", "sent"):
                target[key] += r[key]
    for r in _rows(conn, """
        SELECT source, COALESCE(SUM(apify_cost_usd + llm_cost_usd), 0) AS cost
        FROM source_costs WHERE timestamp >= ? GROUP BY source
    """, (since,)):
        row(r["source"])["cost"] += r["cost"]
    for r in rows.values():
        r["cost_per_hit"] = r["cost"] / r["hits"] if r["hits"] else None
    return sorted(rows.values(), key=lambda r: (-r["cost"], -r["hits"], r["source"]))


def collect(conn, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Chiffres de la semaine glissante (7 x 24 h avant now, UTC)."""
    now = now or datetime.now(timezone.utc)
    since = _since(now)
    min_score = config.WEEKLY_REPORT_MIN_SCORE
    by_mode = _rows(conn, """
        SELECT mode, COUNT(*) AS runs, COALESCE(SUM(apify_cost_usd), 0) AS apify,
               COALESCE(SUM(llm_cost_usd), 0) AS llm
        FROM run_costs WHERE timestamp >= ? GROUP BY mode ORDER BY mode
    """, (since,))
    opportunities = _rows(conn, """
        SELECT summary AS name, score, url, platform AS source, created_at FROM opportunities
        WHERE created_at >= ? AND score >= ?
    """, (since, min_score))
    products = _rows(conn, """
        SELECT product_name AS name, score, url, 'E-commerce ' || platform AS source, created_at
        FROM ecommerce_products WHERE created_at >= ? AND score >= ?
    """, (since, min_score))
    # Meilleur score d'abord; à score égal, la plus récente
    trends = _rows(conn, """
        SELECT name, score, url, 'Tendance ' || source AS source, created_at
        FROM trends WHERE created_at >= ? AND score >= ?
    """, (since, min_score))
    conversion = _rows(conn, """
        SELECT COUNT(*) AS sent, COALESCE(SUM(published_at IS NOT NULL), 0) AS published
        FROM ecommerce_products WHERE notified_at >= ?
    """, (since,))
    best = sorted(opportunities + products + trends, key=lambda o: o["created_at"] or "", reverse=True)
    best.sort(key=lambda o: o["score"], reverse=True)
    apify = sum(m["apify"] for m in by_mode)
    llm = sum(m["llm"] for m in by_mode)
    count = len(opportunities) + len(products) + len(trends)
    total = apify + llm
    return {"since": since, "until": now.strftime("%Y-%m-%d %H:%M:%S"), "by_mode": by_mode,
            "apify": apify, "llm": llm, "total": total, "runs": sum(m["runs"] for m in by_mode),
            "count": count, "cost_per_opportunity": total / count if count else None,
            "top": best[:3], "min_score": min_score, "sources": by_source(conn, since, min_score),
            "cards_sent": conversion[0]["sent"] if conversion else 0,
            "cards_published": conversion[0]["published"] if conversion else 0}


def _title(text: str) -> str:
    text = " ".join(str(text or "").split()) or "(sans titre)"
    return text if len(text) <= TITLE_MAX_CHARS else text[:TITLE_MAX_CHARS - 1] + "…"


def format_report(data: Dict[str, Any]) -> str:
    """Message Telegram (HTML échappé)."""
    lines = ["📊 <b>Bilan hebdomadaire du radar</b>",
             f"Du {data['since'][:16]} au {data['until'][:16]} (UTC)", "",
             f"💰 Dépenses: <b>{data['total']:.4f} $</b> (Apify {data['apify']:.4f} $, "
             f"LLM {data['llm']:.4f} $) sur {data['runs']} passage(s)"]
    for mode in data["by_mode"]:
        lines.append(f"  • {html.escape(mode['mode'])}: {mode['runs']} passage(s), "
                     f"{mode['apify'] + mode['llm']:.4f} $")
    lines.append(f"🧮 Budget: {data['total']:.2f} $ sur {config.WEEKLY_MAX_BUDGET_USD:.2f} $ "
                 f"(WEEKLY_MAX_BUDGET_USD)")
    lines.append("")
    if data["count"] and not data["runs"]:
        # Passages d'avant la comptabilité (ou tous en dry-run): un coût de 0 $ serait faux
        lines.append(f"🎯 Opportunités ≥ {data['min_score']}/10: {data['count']}, coût par opportunité "
                     f"non calculable (aucun passage enregistré dans run_costs cette semaine)")
    elif data["count"]:
        lines.append(f"🎯 Opportunités ≥ {data['min_score']}/10: {data['count']}, coût par opportunité "
                     f"<b>{data['cost_per_opportunity']:.4f} $</b>")
    else:
        lines.append(f"🎯 Aucune opportunité ≥ {data['min_score']}/10 cette semaine")
    sent, published = data.get("cards_sent", 0), data.get("cards_published", 0)
    if sent:
        lines.append(f"📤 Conversion: <b>{published}</b> fiche(s) publiée(s) sur {sent} envoyée(s) "
                     f"({published / sent:.0%})")
    else:
        lines.append("📤 Conversion: aucune fiche e-commerce envoyée cette semaine")
    if data.get("sources"):
        lines.append(f"🔎 <b>Par source</b> (stockés, ≥ {data['min_score']}/10, fiches envoyées, coût)")
        for s in data["sources"]:
            if s["cost_per_hit"] is not None:
                per_hit = f", {s['cost_per_hit']:.4f} $ par ≥ {data['min_score']}/10"
            else:
                per_hit = f", rien ≥ {data['min_score']}/10 pour ce coût" if s["cost"] else ""
            lines.append(f"  • {html.escape(str(s['source']))}: {s['stored']} stocké(s), {s['hits']} ≥ "
                         f"{data['min_score']}/10, {s['sent']} fiche(s), {s['cost']:.4f} ${per_hit}")
    if data["top"]:
        lines.append("🏆 <b>Top 3</b>")
        for rank, item in enumerate(data["top"], 1):
            link = ecommerce_telegram._link(item["url"], "lien") if str(item["url"] or "").startswith("http") else ""
            lines.append(f"{rank}. <b>{html.escape(_title(item['name']))}</b> — {item['score']}/10 "
                         f"({html.escape(str(item['source']))}) {link}".rstrip())
    return "\n".join(lines)


def _readonly_connection(path: str):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def run_weekly_report(dry_run: bool = False, now: Optional[datetime] = None) -> bool:
    """Construit et envoie le bilan. Dry-run: affiché seulement, leads.db en lecture seule.
    True si le bilan est envoyé (ou affiché en dry-run)."""
    print("📊 BILAN HEBDOMADAIRE" + (" — DRY-RUN: rien n'est envoyé, base en lecture seule" if dry_run else ""))
    if dry_run:
        if not os.path.isfile(config.DB_PATH):
            print(f"  ℹ️ {config.DB_PATH} absent: aucun passage enregistré")
            data = collect(sqlite3.connect(":memory:"), now)
        else:
            with closing(_readonly_connection(config.DB_PATH)) as conn:
                data = collect(conn, now)
        print(format_report(data))
        return True
    database.init_database()
    with database.get_db() as conn:
        data = collect(conn, now)
    text = format_report(data)
    print(text)
    sent = ecommerce_telegram.send_message(text)
    print("  ✅ Bilan envoyé sur Telegram" if sent else "  ⚠️ Bilan non envoyé sur Telegram")
    return sent
