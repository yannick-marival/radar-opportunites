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
import os
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

import affiliate_matcher
import config
import database
import guardrails
import launchpad
import voice_audio

TELEGRAM_BASE = "https://api.telegram.org/bot{token}/{method}"
TELEGRAM_API = TELEGRAM_BASE.replace("{method}", "sendMessage")
TIMEOUT_SECS = 15
AUDIO_TIMEOUT_SECS = 60
FEEDBACK_OFFSET_KEY = "telegram_feedback_offset"
FEEDBACK_BUTTONS = (("✅ Pépite", "approved"), ("❌ Rejeter", "rejected"), ("📤 Publié", "published"))
PUBLISHED = "published"  # pas un verdict: fiche réellement publiée (mesure de conversion)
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
    """Une ligne, trois liens de vérification en un clic pour une opportunité notée >=
    VERIFY_LINKS_MIN_SCORE: concurrence publicitaire et demande en Suisse (mot-clé
    français si disponible), prix fournisseur (mot-clé anglais). Vide sinon."""
    keyword_ch = str(keyword_ch or "").strip()
    keyword_supplier = str(keyword_supplier or "").strip() or keyword_ch
    if int(score or 0) < config.VERIFY_LINKS_MIN_SCORE or not keyword_ch:
        return ""
    return ("🔍 <b>Vérifier en 1 clic :</b> "
            f"{_link(meta_ad_library_url(keyword_ch), 'Meta Ads CH')} · "
            f"{_link(google_trends_ch_url(keyword_ch), 'Google Trends CH')} · "
            f"{_link(aliexpress_url(keyword_supplier), 'AliExpress')}")


def publish_line() -> str:
    """Liens directs vers les outils gratuits de montage et de publication."""
    return "🚀 <b>Publier :</b> " + " · ".join(_link(url, label) for label, url in config.PUBLISH_LINKS)


def display_name(item: Dict[str, Any]) -> str:
    """Nom exact (marque d'origine) si le QUALIFIER l'a identifié, sinon le nom générique."""
    exact = " ".join(str(item.get("exact_name") or "").split())
    if exact and exact.lower() != "inconnu":
        return exact
    return str(item.get("name") or item.get("product_name") or "").strip()


def pack_section(item: Dict[str, Any], affiliate: Optional[Dict[str, Any]] = None) -> str:
    """Pack vidéo prêt à copier (balises <code>: copie en un toucher). Anciennes fiches
    sans pack: texte écran et voix off tirés du script, légende = hook + #pub."""
    clean = lambda key: " ".join(str(item.get(key) or "").split())
    hook = clean("script_hook")
    screen = clean("screen_text") or " ".join(hook.split()[:6])
    voice = voice_audio.voice_text(item)
    caption = clean("post_caption") or (f"{hook} #pub" if hook else "")
    lines = ["🎬 <b>PACK VIDÉO PRÊT À PUBLIER (15 s)</b>"]
    for emoji, label, text in (("📺", "Texte écran", screen), ("🎙️", "Voix off", voice), ("📝", "Légende", caption)):
        if text:
            lines.append(f"{emoji} <b>{label} :</b> <code>{html.escape(text)}</code>")
    shop = affiliate_matcher.storefront(affiliate)
    label = "" if shop["default"] or shop["label"] == "Vitrine" else f" ({html.escape(shop['label'])})"
    lines.append(f"🔗 <b>Vitrine{label} :</b> {storefront_links(shop['url'], item.get('id'))}")
    return "\n".join(lines)


def is_beacons(url: str) -> bool:
    host = urllib.parse.urlsplit(url).netloc.lower()
    return host == "beacons.ai" or host.endswith(".beacons.ai")


def storefront_links(url: str, product_id: Any = None) -> str:
    """Vitrine Beacons: un lien par plateforme (config.STOREFRONT_UTM_SOURCES, « TikTok · YouTube »),
    chacun avec son utm_source. Un autre lien (Amazon, AliExpress) reste un seul lien sans UTM."""
    if not is_beacons(url):
        return _link(url, url)
    return " · ".join(_link(with_utm(url, product_id, source), label)
                      for label, source in config.STOREFRONT_UTM_SOURCES)


def with_utm(url: str, product_id: Any = None, source: str = "tiktok") -> str:
    """Paramètres UTM (utm_source, config.STOREFRONT_UTM, utm_campaign radar-<id>) ajoutés à un
    lien Beacons seulement: un lien affilié Amazon ou AliExpress reste tel quel."""
    if not is_beacons(url):
        return url
    parts = urllib.parse.urlsplit(url)
    campaign = f"radar-{product_id}" if str(product_id or "").isdigit() else "radar"
    query = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    keys = {k for k, _ in query}
    utm = {"utm_source": source, **config.STOREFRONT_UTM, "utm_campaign": campaign}
    query += [(k, v) for k, v in utm.items() if k not in keys]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))


def _link(url: str, label: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'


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
    """Boutons inline « ✅ Pépite » / « ❌ Rejeter » / « 📤 Publié » (callback_data « fb:<verdict>:<id> »)."""
    return {"inline_keyboard": [[{"text": text, "callback_data": f"fb:{verdict}:{product_id}"}
                                 for text, verdict in FEEDBACK_BUTTONS]]}


# Garde-fou marques protégées: tous les textes de la fiche, pack vidéo compris
PRODUCT_BRAND_FIELDS = ["product_name", "exact_name", "search_keywords", "availability_detail", "screen_text", "voice_over", "post_caption", "script_hook", "script_demo", "script_cta"]


def format_product_message(product: Dict[str, Any], affiliate: Optional[Dict[str, Any]] = None) -> str:
    """Fiche produit courte en HTML Telegram (lisible sur mobile): tous les textes
    échappés, liens encodés. Une seule ligne Risques, pack vidéo prêt à copier."""
    e = lambda key: html.escape(" ".join(str(product.get(key) or "").split()))
    keywords: List[str] = [k for k in (product.get("search_keywords") or []) if str(k).strip()]
    lines = [f"🔥 <b>{html.escape(display_name(product))}</b> — {int(product.get('score') or 0)}/10",
             f"🏷️ {e('opportunity_type') or 'Produit'} · {e('platform') or 'TikTok'}"]
    velocity = velocity_line(product).strip()
    if velocity:
        lines.append(velocity)
    if e("confidence"):
        lines.append(f"🎯 <b>Confiance :</b> {e('confidence')}")
    if e("business_model"):
        lines.append(f"💼 <b>Modèle :</b> {e('business_model')}")
    if e("availability_detail"):
        lines.append(f"🛒 <b>Disponibilité EU/CH :</b> {e('availability_detail')}")
    if e("unit_economics"):
        lines.append(f"💰 <b>Gain estimé :</b> {e('unit_economics')}")
    lines.append(html.escape(guardrails.risk_line(product, PRODUCT_BRAND_FIELDS)))
    lines.append(f"🔥 <b>Pourquoi maintenant :</b> {e('demand_proof')}")
    lines += ["", pack_section(product, affiliate), ""]
    if product.get("url"):
        lines.append(f"🎬 <b>Vidéo source :</b> {_link(product['url'], 'Ouvrir la vidéo')}")
    check = verification_section(product.get("score"), keywords[0], keywords[0]) if keywords else ""
    lines += [line for line in (check, publish_line()) if line]
    kit = launchpad.kit_section(launchpad.decode_paths(product.get("launch_kit")))
    if kit:
        lines.append(kit)
    message = "\n".join(lines)
    if len(message) > MAX_MESSAGE:
        message = message[:MAX_MESSAGE - 1] + "…"
    return message


def _call(token: str, method: str, payload: Dict[str, Any], timeout: float,
          file: Optional[tuple] = None) -> Optional[Dict[str, Any]]:
    """Appel de l'API Bot. Corps JSON si « ok »: true, sinon None (avertissement sans token).
    file=(champ, nom, octets, type MIME): envoi multipart (pièce jointe), sinon JSON."""
    if file:
        data, content_type = _multipart(payload, file)
    else:
        data, content_type = json.dumps(payload).encode("utf-8"), "application/json"
    request = urllib.request.Request(TELEGRAM_BASE.format(token=token, method=method),
                                     data=data, method="POST", headers={"Content-Type": content_type})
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


def _multipart(fields: Dict[str, Any], file: tuple) -> tuple:
    """Corps multipart/form-data: champs texte puis le fichier."""
    boundary = "radar-" + uuid.uuid4().hex
    parts = []
    for name, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
                     .encode("utf-8"))
    field, filename, content, mime = file
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
                 f"Content-Type: {mime}\r\n\r\n".encode("utf-8") + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def send_audio(path: str, title: str, caption: str = "") -> bool:
    """Envoie un MP3 en pièce jointe audio (sendAudio). True seulement si Telegram répond ok."""
    token, chat_id = credentials()
    if not token or not chat_id:
        return False
    try:
        with open(path, "rb") as f:
            content = f.read()
    except OSError as e:
        print(f"  ⚠️ Telegram: fichier audio illisible ({type(e).__name__})")
        return False
    fields = {"chat_id": chat_id, "title": title[:64], "performer": "Voix off", "caption": caption[:1024]}
    return _call(token, "sendAudio", fields, AUDIO_TIMEOUT_SECS,
                 file=("audio", os.path.basename(path), content, "audio/mpeg")) is not None


def send_voice_over(item: Dict[str, Any], title: str) -> bool:
    """Après une fiche >= VOICE_OVER_MIN_SCORE: voix off en MP3 (edge-tts, gratuit) en
    pièce jointe. Synthèse impossible: une ligne dans le log, rien d'autre."""
    if not config.VOICE_OVER_AUDIO or int(item.get("score") or 0) < config.VOICE_OVER_MIN_SCORE:
        return False
    text = voice_audio.voice_text(item)
    if not text:
        return False
    with tempfile.TemporaryDirectory(prefix="radar-voix-") as directory:
        path = os.path.join(directory, f"voix-off_{launchpad.slug(title)}.mp3")
        if not voice_audio.synthesize(text, path):
            print("  🔇 Voix off: synthèse audio indisponible, fiche envoyée sans audio")
            return False
        sent = send_audio(path, f"Voix off — {title}", "🎙️ Voix off prête à importer dans CapCut")
    if sent:
        print("  🎙️ Voix off MP3 envoyée")
    return sent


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
    if (len(parts) != 3 or parts[0] != "fb" or parts[1] not in (*database.FEEDBACK_VALUES, PUBLISHED)
            or not parts[2].isdigit()):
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
        if not parsed:
            continue
        if parsed[0] == PUBLISHED:
            if database.mark_product_published(parsed[1]):
                recorded += 1
        elif database.set_product_feedback(parsed[1], parsed[0]):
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
            send_voice_over(product, display_name(product))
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
    "risks": "aucun",
    "opportunity_type": "Affiliation Rapide",
    "unit_economics": "Commission 10 % sur 59 $ (kit complet), soit 5-6 $ par vente (démonstration)",
    "arbitrage_ch_fr": "Produit simple, livrable en Suisse et en France, peu de vidéos francophones (hypothèse)",
    "monetization_action_plan": "Ajouter le produit à la vitrine Beacons et publier la vidéo du script",
    "script_hook": "Ton bureau ne sera plus jamais en désordre",
    "script_demo": "Avant/après: les câbles se clipsent sur l'aimant en 5 secondes",
    "script_cta": "Le lien affilié est dans ma bio #pub",
    "exact_name": "Organiseur de câbles magnétique (DÉMO)",
    "availability_eu": "Achetable EU/CH",
    "availability_detail": "Amazon FR/DE, environ 55 CHF (démonstration)",
    "competition_fr_ch_be": "Faible", "lifespan": "Evergreen",
    "screen_text": "Fini les câbles qui traînent",
    "voice_over": "Regarde ce bureau. Les câbles se clipsent sur l'aimant en cinq secondes et ne tombent plus "
                  "jamais derrière le meuble. Simple, propre, pas cher. Le lien affilié est dans ma bio.",
    "post_caption": "Mon bureau rangé en 5 secondes #bureau #astuce #rangement #pub",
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
    if ok:
        send_voice_over(DEMO_PRODUCT, display_name(DEMO_PRODUCT))
    return ok
