"""
Notifications Telegram du pipeline e-commerce (produits viraux TikTok).

- API HTTP officielle (https://api.telegram.org/bot{token}/sendMessage) via
  urllib de la bibliothèque standard: aucune dépendance.
- Une fiche n'est envoyée que si score >= config.ECOMMERCE_ALERT_SCORE (.env, 7 par défaut) et si le
  produit n'a jamais été notifié (colonne notified_at, remplie seulement quand
  Telegram répond OK).
- Token ou chat_id absent, erreur réseau ou réponse refusée: avertissement dans
  le log, jamais de plantage. Le token n'apparaît jamais dans les logs.
- Chaque fiche porte un lien d'affiliation (affiliate_matcher, affiliates.json) avec
  des appels à l'action prêts à copier, et deux boutons « ✅ Pépite » / « ❌ Rejeter ».
- poll_feedback(), au début de chaque passage --ecommerce: UN appel getUpdates
  (gratuit, long polling d'1 s) lit les clics depuis le dernier passage et enregistre
  le verdict dans leads.db. Aucun appel en dry-run. Seuls les clics venant de
  TELEGRAM_CHAT_ID comptent. Telegram ne garde les clics que 24 h.
"""
import html
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

import affiliate_matcher
import config
import database
import guardrails
import launchpad

TELEGRAM_BASE = "https://api.telegram.org/bot{token}/{method}"
TELEGRAM_API = TELEGRAM_BASE.replace("{method}", "sendMessage")
TIMEOUT_SECS = 15
FEEDBACK_OFFSET_KEY = "telegram_feedback_offset"
FEEDBACK_BUTTONS = (("✅ Pépite", "approved"), ("❌ Rejeter", "rejected"))
MAX_MESSAGE = 4096

# Explication des refus fréquents de l'API Telegram
_HINTS = {
    401: "token refusé: vérifiez TELEGRAM_BOT_TOKEN (sans espace ni guillemet)",
    400: "requête refusée: vérifiez TELEGRAM_CHAT_ID (sans espace ni guillemet)",
    403: "le bot ne peut pas vous écrire: envoyez /start à votre bot depuis votre compte Telegram",
    409: "un webhook est actif sur ce bot: getUpdates impossible (supprimez le webhook)",
}


def _clean(value: Optional[str]) -> str:
    """Valeur de .env sans espaces ni guillemets autour (« "123" » -> « 123 »)."""
    return (value or "").strip().strip("\"'").strip()


def credentials() -> tuple:
    return _clean(config.TELEGRAM_BOT_TOKEN), _clean(config.TELEGRAM_CHAT_ID)


def _redact(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


def aliexpress_url(keyword: str) -> str:
    return "https://www.aliexpress.com/wholesale?SearchText=" + urllib.parse.quote_plus(keyword.strip())


def amazon_url(keyword: str) -> str:
    return "https://www.amazon.com/s?k=" + urllib.parse.quote_plus(keyword.strip())


def meta_ad_library_url(keyword: str) -> str:
    """Bibliothèque publicitaire Meta: pubs actives en Suisse pour ce mot-clé."""
    return "https://www.facebook.com/ads/library/?" + urllib.parse.urlencode({
        "active_status": "active", "ad_type": "all", "country": "CH", "media_type": "all",
        "q": keyword.strip(), "search_type": "keyword_unordered"})


def google_trends_ch_url(keyword: str) -> str:
    return "https://trends.google.com/trends/explore?" + urllib.parse.urlencode({"geo": "CH", "q": keyword.strip()})


def verification_section(score: Any, keyword_ch: Optional[str], keyword_supplier: Optional[str]) -> str:
    """Trois liens de vérification en un clic pour une opportunité notée >=
    VERIFY_LINKS_MIN_SCORE: concurrence publicitaire et demande en Suisse (mot-clé
    français si disponible), prix fournisseur (mot-clé anglais). Vide sinon."""
    keyword_ch = str(keyword_ch or "").strip()
    keyword_supplier = str(keyword_supplier or "").strip() or keyword_ch
    if int(score or 0) < config.VERIFY_LINKS_MIN_SCORE or not keyword_ch:
        return ""
    return "\n".join([
        "✅ <b>Vérifier en 1 clic</b>",
        f"📣 Concurrence pub : {_link(meta_ad_library_url(keyword_ch), f'Meta Ad Library CH « {keyword_ch} »')}",
        f"📊 Demande suisse : {_link(google_trends_ch_url(keyword_ch), f'Google Trends CH « {keyword_ch} »')}",
        f"🏭 Prix fournisseur : {_link(aliexpress_url(keyword_supplier), f'AliExpress « {keyword_supplier} »')}",
    ])


def _link(url: str, label: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'


def _is_raw_amazon(url: str) -> bool:
    host = urllib.parse.urlparse(url).netloc.lower()
    return any(part in host for part in ("amazon.", "amzn."))


def affiliate_section(affiliate: Optional[Dict[str, Any]]) -> str:
    """Bloc « Lien affilié prêt à partager » avec appels à l'action à copier (balises
    <code>: copie en un toucher). Vide si aucun lien ne correspond."""
    if not affiliate:
        return ""
    url = affiliate["url"]
    safe_url = html.escape(url, quote=True)
    lines = [f"🔗 <b>Lien affilié prêt à partager</b> — {html.escape(affiliate['label'])}",
             _link(url, url)]
    if affiliate.get("demo"):
        lines.append("⚠️ Lien de démonstration: copiez affiliates.example.json en affiliates.json avec vos liens")
    lines.append("📋 TikTok / Reels (le lien reste dans la bio): <code>Link in bio 🔗</code>")
    if _is_raw_amazon(url):
        lines.append("📋 Reddit / X: lien Amazon brut, à mettre dans votre vitrine, jamais en DM ni en commentaire")
    else:
        lines.append("📋 Reddit / X: d'abord une vraie réponse utile, puis "
                     f"<code>I keep the links for this kind of product here: {safe_url}</code>")
    lines.append("🚫 Jamais de lien Amazon brut en DM ou en commentaire: toujours la vitrine.")
    return "\n".join(lines)


def monetization_section(item: Dict[str, Any], with_type: bool = True) -> str:
    """Fiche de monétisation (lot 3). Lignes vides omises (produits d'avant le lot 3).
    with_type=False: le type est déjà affiché ailleurs (fiche tendance)."""
    e = lambda key: html.escape(str(item.get(key) or "").strip())
    fields = ((("Type", "opportunity_type"),) if with_type else ()) + (
        ("Unit economics", "unit_economics"), ("Arbitrage CH/FR", "arbitrage_ch_fr"),
        ("Action sous 48 h", "monetization_action_plan"))
    lines = [f"💼 <b>{label} :</b> {e(key)}" for label, key in fields if e(key)]
    script = [(label, e(key)) for label, key in (("Hook", "script_hook"), ("Démo", "script_demo"),
                                                 ("CTA", "script_cta")) if e(key)]
    if script:
        lines.append("🎬 <b>Script 15 s prêt à tourner</b>")
        lines += [f"{label} : <code>{text}</code>" for label, text in script]
    return "\n".join(lines)


def velocity_line(product: Dict[str, Any]) -> str:
    likes = product.get("likes")
    if not likes:
        return ""
    ratio = float(product.get("comment_ratio") or 0)
    stats = f"{int(likes)} likes, {int(product.get('comment_count') or 0)} commentaires ({ratio:.1%})"
    if product.get("emerging"):
        return f"🚀 <b>Tendance naissante :</b> {stats}\n"
    return f"📈 <b>Engagement :</b> {stats}\n"


def feedback_keyboard(product_id: Any) -> Dict[str, Any]:
    """Boutons inline « ✅ Pépite » / « ❌ Rejeter » (callback_data « fb:<verdict>:<id> »)."""
    return {"inline_keyboard": [[{"text": text, "callback_data": f"fb:{verdict}:{product_id}"}
                                 for text, verdict in FEEDBACK_BUTTONS]]}


def format_product_message(product: Dict[str, Any], affiliate: Optional[Dict[str, Any]] = None) -> str:
    """Fiche produit en HTML Telegram: tous les textes échappés, liens de sourcing encodés,
    lien d'affiliation (si une règle ou la vitrine correspond) avant les liens de sourcing."""
    e = lambda key: html.escape(str(product.get(key) or ""))
    keywords: List[str] = [k for k in (product.get("search_keywords") or []) if str(k).strip()]
    aliexpress = " · ".join(_link(aliexpress_url(k), k) for k in keywords) or "—"
    amazon = " · ".join(_link(amazon_url(k), k) for k in keywords) or "—"
    video = _link(product["url"], "Ouvrir la vidéo") if product.get("url") else "—"
    check = verification_section(product.get("score"), keywords[0], keywords[0]) if keywords else ""
    message = (
        f"🔥 <b>Produit viral détecté</b> — {int(product.get('score') or 0)}/10\n"
        f"{velocity_line(product)}\n"
        f"<b>Produit :</b> {e('product_name')}\n"
        f"<b>Preuve de demande :</b> {e('demand_proof')}\n"
        f"<b>Marge :</b> {e('margin_potential')}\n"
        f"<b>Angle marketing :</b> {e('marketing_angle')}\n"
        f"<b>Accroche vidéo :</b> {e('video_hook')}\n"
        f"<b>Risques :</b> {e('risks')}\n"
        + (f"{html.escape(guardrails.price_warning(product))}\n" if guardrails.price_warning(product) else "")
        + (f"\n{monetization_section(product)}\n" if monetization_section(product) else "")
        + (f"\n{launchpad.kit_section(launchpad.decode_paths(product.get('launch_kit')))}\n"
           if launchpad.decode_paths(product.get("launch_kit")) else "")
        + f"\n🎬 <b>Vidéo source :</b> {video}\n"
        + (f"\n{affiliate_section(affiliate)}\n" if affiliate else "")
        + (f"\n{check}\n" if check else "")
        + "\n"
        + f"🔎 <b>Sourcing (ajouter le produit à votre vitrine) :</b>\n"
        f"🛒 <b>AliExpress :</b> {aliexpress}\n"
        f"📦 <b>Amazon :</b> {amazon}"
    )
    if len(message) > MAX_MESSAGE:
        message = message[:MAX_MESSAGE - 1] + "…"
    return message


def _call(token: str, method: str, payload: Dict[str, Any], timeout: float) -> Optional[Dict[str, Any]]:
    """Appel de l'API Bot. Corps JSON si « ok »: true, sinon None (avertissement sans token)."""
    request = urllib.request.Request(TELEGRAM_BASE.format(token=token, method=method),
                                     data=json.dumps(payload).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        hint = _HINTS.get(e.code, "réponse refusée")
        print(f"  ⚠️ Telegram: HTTP {e.code}, {hint}")
        return None
    except Exception as e:
        print(f"  ⚠️ Telegram: erreur réseau {type(e).__name__}: {_redact(str(e), token)[:120]}")
        return None
    if not body.get("ok"):
        print(f"  ⚠️ Telegram: réponse refusée ({_redact(str(body.get('description', '?')), token)[:120]})")
        return None
    return body


def send_message(text: str, reply_markup: Optional[Dict[str, Any]] = None) -> bool:
    """Envoie un message HTML. True seulement si Telegram répond « ok »: true."""
    token, chat_id = credentials()
    if not token or not chat_id:
        print("  ⚠️ Telegram: TELEGRAM_BOT_TOKEN ou TELEGRAM_CHAT_ID absent, fiche non envoyée")
        return False
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return _call(token, "sendMessage", payload, TIMEOUT_SECS) is not None


def parse_feedback(data: Any) -> Optional[tuple]:
    """« fb:approved:12 » -> ("approved", 12). None pour tout autre bouton (dont la démo)."""
    parts = str(data or "").split(":")
    if len(parts) != 3 or parts[0] != "fb" or parts[1] not in database.FEEDBACK_VALUES or not parts[2].isdigit():
        return None
    return parts[1], int(parts[2])


def poll_feedback(dry_run: bool = False) -> int:
    """Lit les clics « ✅ Pépite » / « ❌ Rejeter » depuis le dernier passage: UN appel
    getUpdates (gratuit, long polling court), offset gardé dans leads.db (state).
    Retourne le nombre de verdicts enregistrés. Dry-run: aucun appel réseau."""
    if dry_run:
        print("  🧪 Dry-run: feedback Telegram non lu (aucun appel getUpdates)")
        return 0
    token, chat_id = credentials()
    if not token or not chat_id:
        return 0
    try:
        offset = int(database.get_state(FEEDBACK_OFFSET_KEY, "0") or 0)
    except ValueError:
        offset = 0
    poll = config.ECOMMERCE_FEEDBACK_POLL_TIMEOUT
    body = _call(token, "getUpdates",
                 {"offset": offset, "timeout": poll, "allowed_updates": ["callback_query"]},
                 TIMEOUT_SECS + poll)
    if body is None:
        return 0
    updates = [u for u in body.get("result") or [] if isinstance(u, dict)]
    recorded = 0
    for update in updates:
        query = update.get("callback_query") or {}
        chat = ((query.get("message") or {}).get("chat") or {}).get("id")
        if str(chat) != chat_id:
            continue  # clic venu d'une autre conversation: ignoré
        parsed = parse_feedback(query.get("data"))
        if parsed and database.set_product_feedback(parsed[1], parsed[0]):
            recorded += 1
    ids = [u["update_id"] for u in updates if isinstance(u.get("update_id"), int)]
    if ids:
        database.set_state(FEEDBACK_OFFSET_KEY, str(max(ids) + 1))  # clics confirmés: jamais relus
    if recorded:
        print(f"  🗳️ Feedback Telegram: {recorded} verdict(s) enregistré(s)")
    return recorded


def notify_products(dry_run: bool = False) -> int:
    """Envoie les fiches des produits notés >= seuil jamais notifiés. Retourne le
    nombre de fiches acceptées par Telegram. En dry-run: rien n'est envoyé ni marqué."""
    pending = database.products_to_notify(config.ECOMMERCE_ALERT_SCORE)
    if not pending:
        print(f"  ℹ️ Aucune fiche à envoyer (score < {config.ECOMMERCE_ALERT_SCORE}/10 ou déjà notifiée)")
        return 0
    if dry_run:
        print(f"  🧪 Dry-run: {len(pending)} fiche(s) Telegram simulée(s), rien envoyé")
        return 0
    sent = 0
    affiliates = affiliate_matcher.load_affiliates()
    for product in pending:
        affiliate = affiliate_matcher.match_affiliate(product, affiliates) if affiliates else None
        if send_message(format_product_message(product, affiliate), feedback_keyboard(product["id"])):
            database.mark_product_notified(product["id"])
            sent += 1
            print(f"  📢 Fiche envoyée: #{product['id']} {product['product_name'][:60]} ({product['score']}/10)")
    return sent


DEMO_PRODUCT = {
    "score": 9,
    "product_name": "Organiseur de câbles magnétique (DÉMO)",
    "category": "Bureau",
    "demand_proof": "Fiche de démonstration envoyée par --test-telegram, aucune vraie vidéo analysée.",
    "margin_potential": "Moyen: achat 2-4 $, revente 12-18 $",
    "marketing_angle": "Avant/après d'un bureau en désordre rangé en 5 secondes.",
    "search_keywords": ["magnetic cable organizer", "desk cable clips", "cable management magnetic"],
    "video_hook": "Your desk will never look messy again",
    "risks": "aucun (démonstration)",
    "opportunity_type": "Affiliation Rapide",
    "unit_economics": "Commission 3-5 % sur 15 $, soit 0,5-0,75 $ par vente (démonstration)",
    "arbitrage_ch_fr": "Produit simple, livrable en Suisse et en France, peu de vidéos francophones (hypothèse)",
    "monetization_action_plan": "Ajouter le produit à la vitrine Beacons et publier la vidéo du script",
    "script_hook": "Ton bureau ne sera plus jamais en désordre",
    "script_demo": "Avant/après: les câbles se clipsent sur l'aimant en 5 secondes",
    "script_cta": "Le lien affilié est dans ma bio #pub",
    "url": "https://www.tiktok.com/",
    "likes": 8000, "comment_count": 240, "comment_ratio": 0.03, "emerging": True,
}

# Lien affilié de la fiche de démonstration, toujours affiché par --test-telegram
# (même sans affiliates.json), pour voir le bloc tel qu'il apparaîtra.
DEMO_AFFILIATE = {"url": "https://beacons.ai/votre-profil#tech", "label": "Bureau & Tech (DÉMO)",
                  "matched": None, "demo": True}


def send_test_card() -> bool:
    """--test-telegram: fiche de démonstration. Aucun appel Apify, aucune écriture en base."""
    print("📨 Envoi d'une fiche produit de démonstration sur Telegram...")
    affiliate = affiliate_matcher.match_affiliate(DEMO_PRODUCT) or DEMO_AFFILIATE
    ok = send_message(format_product_message(DEMO_PRODUCT, affiliate), feedback_keyboard("demo"))
    print("✅ Fiche reçue par Telegram: vérifiez votre téléphone" if ok
          else "❌ Fiche non envoyée (voir l'avertissement ci-dessus)")
    return ok
