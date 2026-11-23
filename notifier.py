"""
Notifications Telegram instantanées pour les nouvelles opportunités.
"""
import html
import requests
from typing import Dict, Any, List
import config


def _escape_html(text: str) -> str:
    """Échappe les caractères HTML pour le format Telegram (utilise html.escape standard)."""
    return html.escape(str(text))


def telegram_configured() -> bool:
    return bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID)


def _redact(text: str) -> str:
    """Retire le token du bot des messages d'erreur (l'URL de l'API le contient)."""
    if config.TELEGRAM_BOT_TOKEN:
        text = text.replace(config.TELEGRAM_BOT_TOKEN, "***")
    return text


def _truncate_text(text: str, max_length: int = 4096) -> str:
    """Tronque le texte APRÈS échappement pour respecter la limite Telegram sans couper les balises."""
    if len(text) <= max_length:
        return text
    # Tronquer en gardant une marge pour ne pas couper une entité HTML
    return text[:max_length-10] + "..."


def send_telegram_notification(opportunity: Dict[str, Any]) -> bool:
    """
    Envoie une notification Telegram pour une nouvelle opportunité.

    Args:
        opportunity: Dict contenant les données de l'opportunité

    Returns:
        True si envoyé avec succès, False sinon
    """
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        print("  ⚠️ TELEGRAM_BOT_TOKEN ou TELEGRAM_CHAT_ID manquant, notification ignorée")
        return False

    try:
        # Échapper TOUS les champs utilisateur avant construction du message
        platform_esc = _escape_html(opportunity.get('platform', ''))
        niche_esc = _escape_html(opportunity.get('niche', ''))
        type_esc = _escape_html(opportunity.get('monetization_type', ''))
        value_esc = _escape_html(opportunity.get('estimated_value', ''))
        summary_esc = _escape_html(opportunity.get('summary', ''))
        reply_esc = _escape_html(opportunity.get('suggested_reply', ''))
        dm_esc = _escape_html(opportunity.get('dm_closing_script', ''))

        # Préparer l'information d'audit si disponible
        audit_info = ""
        if opportunity.get('audit_score') and opportunity.get('confidence') != 'unknown':
            audit_score = opportunity['audit_score']
            confidence = opportunity['confidence']
            confidence_emoji = "🟢" if confidence == "high" else "🟡"
            auditor_model = opportunity.get('auditor_model', 'N/A')
            audit_info = f"\n<b>Audit:</b> {audit_score}/10 {confidence_emoji} (confiance: {confidence})"

        # Construction du message HTML formaté (tous les champs sont déjà échappés)
        message = f"""🎯 <b>Nouvelle Opportunité Détectée!</b>

<b>Score:</b> {opportunity['score']}/10 ⭐{audit_info}
<b>Plateforme:</b> {platform_esc}
<b>Niche:</b> {niche_esc}
<b>Type:</b> {type_esc}
<b>Valeur estimée:</b> {value_esc}

<b>Résumé:</b>
{summary_esc}

<b>🔗 Lien:</b> <a href="{_escape_html(opportunity.get('url', ''))}">Ouvrir le post</a>

<b>📝 Réponse suggérée (copier-coller):</b>
<code>{reply_esc}</code>

<b>💬 Script DM pour closer:</b>
<i>{dm_esc}</i>
"""

        # Tronquer APRÈS échappement
        message = _truncate_text(message)

        # Envoi via l'API Telegram
        url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": config.TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": False
        }

        response = requests.post(url, json=payload, timeout=10)

        # Envoyée seulement si Telegram répond HTTP 200 ET {"ok": true}
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.status_code != 200 or body.get("ok") is not True:
            description = str(body.get("description", ""))[:100]
            print(f"  ⚠️ Telegram a refusé l'alerte (HTTP {response.status_code}) {description}")
            return False

        print(f"  ✅ Notification Telegram envoyée (Score: {opportunity['score']}/10)")
        return True

    except requests.exceptions.RequestException as e:
        print(f"  ⚠️ Erreur envoi Telegram: {_redact(str(e))[:100]}")
        return False
    except Exception as e:
        print(f"  ⚠️ Erreur inattendue lors de la notification: {_redact(str(e))[:100]}")
        return False


def notify_new_opportunities(opportunities: list) -> list:
    """
    Envoie des notifications pour toutes les opportunités non notifiées.

    Args:
        opportunities: Liste des opportunités à notifier

    Returns:
        Les opportunités que Telegram a acceptées (réponse OK). Seules
        celles-ci doivent être marquées comme notifiées.
    """
    if not opportunities:
        print("  ℹ️ Aucune nouvelle opportunité à notifier")
        return []

    print(f"\n📢 Envoi de {len(opportunities)} notifications Telegram...")

    sent = []
    for opp in opportunities:
        if send_telegram_notification(opp):
            sent.append(opp)
            # Petit délai entre chaque notification pour éviter le rate limiting
            import time
            time.sleep(1)

    print(f"  📊 {len(sent)}/{len(opportunities)} notifications envoyées")
    return sent


if __name__ == "__main__":
    # Test de notification
    test_opportunity = {
        "score": 9,
        "platform": "TikTok",
        "niche": "Montage Vidéo / UGC",
        "monetization_type": "Prestation / Drop-servicing",
        "estimated_value": "500$ - 1000$",
        "summary": "Entrepreneur cherche monteur vidéo TikTok urgent, 20 vidéos/semaine, budget 800$/mois",
        "url": "https://example.com/test",
        "suggested_reply": "I've edited 500+ TikTok videos for brands in your niche. The key is understanding trending formats + fast turnaround. Happy to share my portfolio in DM 👍",
        "dm_closing_script": "Hey! Thanks for reaching out. I specialize in TikTok editing for [your niche]. I can deliver 20 videos/week with 24h turnaround. My rate is $X/video or $Y/month for a package. Want to hop on a quick call to discuss your specific needs?"
    }

    print("Test d'envoi de notification Telegram...")
    success = send_telegram_notification(test_opportunity)

    if success:
        print("✅ Test réussi!")
    else:
        print("⚠️ Test échoué (vérifiez vos tokens dans .env)")
