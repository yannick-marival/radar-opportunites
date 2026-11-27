"""
Voix off en MP3, gratuite, avec edge-tts (voix neuronales du service de lecture à voix
haute de Microsoft Edge, sans clé ni compte). Le texte de la voix off est envoyé à ce
service en ligne; rien d'autre. Bibliothèque absente, réseau coupé, délai dépassé ou
fichier vide: False, sans exception (repli silencieux, la fiche part sans audio).
"""
import asyncio
import os
from typing import Any, Dict

import config

try:
    import edge_tts
except Exception:  # bibliothèque absente: pas d'audio
    edge_tts = None


def voice_text(item: Dict[str, Any]) -> str:
    """Voix off de la fiche, sinon le hook et l'appel à l'action du script (anciennes fiches)."""
    text = " ".join(str(item.get("voice_over") or "").split())
    if text:
        return text
    return " ".join(" ".join(str(item.get(key) or "").split()) for key in ("script_hook", "script_cta")
                    if str(item.get(key) or "").strip())


async def _save(text: str, path: str) -> None:
    await edge_tts.Communicate(text, config.TTS_VOICE).save(path)


def synthesize(text: str, path: str) -> bool:
    """Écrit le MP3 de text dans path. True seulement si le fichier existe et n'est pas vide."""
    if edge_tts is None or not str(text or "").strip():
        return False
    try:
        asyncio.run(asyncio.wait_for(_save(text, path), timeout=config.TTS_TIMEOUT_SECS))
        return os.path.getsize(path) > 0
    except Exception:
        return False
