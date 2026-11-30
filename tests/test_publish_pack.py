"""Lot 6: pack de publication des fiches Telegram (nom exact, disponibilité EU/CH,
texte écran, voix off, légende, vitrine par défaut, liens de publication), garde-fou
« US uniquement », ligne Risques unique, voix off MP3 (edge-tts simulé) et envoi
sendAudio. Base temporaire, réseau simulé."""
import json
import os
import urllib.request

import pytest

import affiliate_matcher
import config
import database
import ecommerce
import ecommerce_telegram
import guardrails
import launchpad
import llm_client
import trends
import voice_audio
from llm_client import TREND_PROMPT, LLMClient, parse_product, parse_trend, product_system_prompt
from test_ecommerce import ANALYSIS_RAW, PACK, _one_video_run, _product, apify, telegram  # noqa: F401
from test_launchpad import AFFILIATE as KIT_AFFILIATE, ITEM, TODAY, _kit
from test_trends import ANALYSIS_RAW as TREND_RAW, ANALYSIS as TREND, PACK as TREND_PACK

PRODUCT_FIELDS = ecommerce_telegram.PRODUCT_BRAND_FIELDS


# --- Vitrine ----------------------------------------------------------------------------------

@pytest.mark.parametrize("affiliate, url, default", [
    ({"url": "https://beacons.ai/moi#bureau", "label": "Bureau", "demo": False}, "https://beacons.ai/moi#bureau", False),
    ({"url": "https://beacons.ai/votre-profil", "label": "Démo", "demo": True}, "https://beacons.ai/test-vitrine", True),
    ({"url": "javascript:alert(1)", "label": "x", "demo": False}, "https://beacons.ai/test-vitrine", True),
    (None, "https://beacons.ai/test-vitrine", True),
])
def test_storefront_falls_back_to_the_default_link(affiliate, url, default):
    shop = affiliate_matcher.storefront(affiliate)
    assert shop["url"] == url and shop["default"] is default


def test_storefront_default_is_the_configured_link():
    assert config.DEFAULT_STOREFRONT_URL == "https://beacons.ai/test-vitrine"          # conftest
    assert all(url.startswith("https://") for _, url in config.PUBLISH_LINKS)
    assert [label for label, _ in config.PUBLISH_LINKS] == ["CapCut", "TikTok", "YouTube Studio", "Instagram"]


# --- Pack vidéo sur la fiche -----------------------------------------------------------------

def test_pack_section_is_ready_to_copy_and_escaped():
    item = {**PACK, "screen_text": "<b>Stop</b> & go", "post_caption": "Légende <i> #pub"}
    text = ecommerce_telegram.pack_section(item)
    assert text.startswith("🎬 <b>PACK VIDÉO PRÊT À PUBLIER (15 s)</b>\n")
    assert "📺 <b>Texte écran :</b> <code>&lt;b&gt;Stop&lt;/b&gt; &amp; go</code>" in text
    assert f"🎙️ <b>Voix off :</b> <code>{PACK['voice_over'].replace(chr(39), '&#x27;')}</code>" in text
    assert "📝 <b>Légende :</b> <code>Légende &lt;i&gt; #pub</code>" in text
    assert text.endswith('🔗 <b>Vitrine :</b> <a href="https://beacons.ai/test-vitrine?utm_source=tiktok'
                         '&amp;utm_medium=video&amp;utm_campaign=radar">TikTok</a> · '
                         '<a href="https://beacons.ai/test-vitrine?utm_source=youtube'
                         '&amp;utm_medium=video&amp;utm_campaign=radar">YouTube</a> · '
                         '<a href="https://beacons.ai/test-vitrine?utm_source=instagram'
                         '&amp;utm_medium=video&amp;utm_campaign=radar">Instagram</a>')


def test_old_cards_build_the_pack_from_the_script():
    old = {"script_hook": "Ton bureau ne sera plus jamais en désordre total", "script_cta": "Lien en bio #pub"}
    text = ecommerce_telegram.pack_section(old)
    assert "<code>Ton bureau ne sera plus jamais</code>" in text                     # 6 premiers mots
    assert "<code>Ton bureau ne sera plus jamais en désordre total Lien en bio #pub</code>" in text
    assert "<code>Ton bureau ne sera plus jamais en désordre total #pub</code>" in text
    nothing = ecommerce_telegram.pack_section({})
    assert "Texte écran" not in nothing and "Voix off" not in nothing and "Légende" not in nothing
    assert "🔗 <b>Vitrine :</b>" in nothing


def test_matched_label_is_shown_but_not_the_generic_one():
    label = lambda a: ecommerce_telegram.pack_section({}, a).split("\n")[-1]
    assert label({"url": "https://x.io/c", "label": "Cuisine", "demo": False}).startswith("🔗 <b>Vitrine (Cuisine) :</b>")
    assert label({"url": "https://x.io/c", "label": "Vitrine", "demo": False}).startswith("🔗 <b>Vitrine :</b>")


def test_beacons_storefront_gets_one_tracked_link_per_platform():
    assert config.STOREFRONT_UTM_SOURCES == (("TikTok", "tiktok"), ("YouTube", "youtube"), ("Instagram", "instagram"))
    links = ecommerce_telegram.storefront_links("https://beacons.ai/moi#auto", 7)
    assert links == ('<a href="https://beacons.ai/moi?utm_source=tiktok&amp;utm_medium=video'
                     '&amp;utm_campaign=radar-7#auto">TikTok</a> · '
                     '<a href="https://beacons.ai/moi?utm_source=youtube&amp;utm_medium=video'
                     '&amp;utm_campaign=radar-7#auto">YouTube</a> · '
                     '<a href="https://beacons.ai/moi?utm_source=instagram&amp;utm_medium=video'
                     '&amp;utm_campaign=radar-7#auto">Instagram</a>')


def test_non_beacons_storefront_stays_a_single_untracked_link():
    links = ecommerce_telegram.storefront_links("https://www.amazon.fr/dp/B0?tag=moi-21", 7)
    assert links == ('<a href="https://www.amazon.fr/dp/B0?tag=moi-21">'
                     'https://www.amazon.fr/dp/B0?tag=moi-21</a>')
    assert "utm_" not in links and "YouTube" not in links


def test_publish_line_links_the_free_tools():
    line = ecommerce_telegram.publish_line()
    assert line == ('🚀 <b>Publier :</b> <a href="https://www.capcut.com/editor">CapCut</a> · '
                    '<a href="https://www.tiktok.com/tiktokstudio/upload">TikTok</a> · '
                    '<a href="https://studio.youtube.com">YouTube Studio</a> · '
                    '<a href="https://www.instagram.com/">Instagram</a>')


def test_product_card_carries_the_pack_between_why_now_and_the_source():
    message = ecommerce_telegram.format_product_message(
        _product(), {"url": "https://beacons.ai/moi#bureau", "label": "Bureau", "demo": False})
    assert f"📺 <b>Texte écran :</b> <code>{PACK['screen_text']}</code>" in message
    assert '🔗 <b>Vitrine (Bureau) :</b> <a href="https://beacons.ai/moi?utm_source=tiktok' in message
    order = ["Pourquoi maintenant", "PACK VIDÉO", "Texte écran", "Voix off", "Légende", "Vitrine",
             "Vidéo source", "Vérifier en 1 clic", "Publier :"]
    positions = [message.index(part) for part in order]
    assert positions == sorted(positions)


def test_trend_card_carries_the_pack_and_the_publish_links():
    trend = {**TREND, "id": 1, "source": "Reddit", "community": "r/x", "points": 5, "comments": 2,
             "url": "https://www.reddit.com/r/x/", "arbitrage": trends.ARBITRAGE_VIRGIN, "suggest_counts": {}}
    text = trends.format_trend_message(trend)
    order = ["📈 <b>Lodge cast iron skillet 26 cm</b>", "Disponibilité EU/CH", "Gain estimé", "Risques",
             "Pourquoi maintenant", "PACK VIDÉO", "Vitrine", "Voir la discussion", "Vérifier en 1 clic", "Publier :"]
    positions = [text.index(part) for part in order]
    assert positions == sorted(positions)
    assert "✅ Risques : Aucun blocage (achetable EU/CH, sans marque protégée)" in text


# --- Champs du QUALIFIER --------------------------------------------------------------------

@pytest.mark.parametrize("prompt", [product_system_prompt(), TREND_PROMPT])
def test_prompts_ask_for_the_publication_pack(prompt):
    for field in ("exact_name", "availability_eu", "availability_detail", "screen_text", "voice_over",
                  "post_caption", "« Achetable EU/CH », « US uniquement » ou « Inconnu »", "#pub"):
        assert field in prompt


@pytest.mark.parametrize("parse, raw", [(parse_product, ANALYSIS_RAW), (parse_trend, TREND_RAW)])
def test_pack_fields_are_cleaned(parse, raw):
    result = parse(json.dumps({**raw, "screen_text": "Un deux  trois quatre cinq six sept huit",
                               "post_caption": "Ma légende #astuce", "availability_eu": "us UNIQUEMENT",
                               "voice_over": " Une   voix\noff. "}))
    assert result["screen_text"] == "Un deux trois quatre cinq six"
    assert result["post_caption"] == "Ma légende #astuce #pub"
    assert result["availability_eu"] == "US uniquement"
    assert result["voice_over"] == "Une voix off. Lien affilié dans ma bio."   # affiliation: mention ajoutée
    assert parse(json.dumps({**raw, "availability_eu": "Partout"}))["availability_eu"] == "Inconnu"
    assert parse(json.dumps({**raw, "post_caption": "Déjà #PUB"}))["post_caption"] == "Déjà #PUB"


@pytest.mark.parametrize("parse, raw", [(parse_product, ANALYSIS_RAW), (parse_trend, TREND_RAW)])
def test_pack_fields_are_optional(parse, raw):
    old = {key: value for key, value in raw.items() if key not in PACK}
    result = parse(json.dumps(old))
    assert result is not None and all(result[key] == "" for key in PACK)


@pytest.mark.parametrize("parse, raw", [(parse_product, ANALYSIS_RAW), (parse_trend, TREND_RAW)])
@pytest.mark.parametrize("field, value", [("voice_over", "Le lien: https://x.io"), ("post_caption", "www.x.io #pub"),
                                          ("screen_text", "voir http://x"), ("post_caption", "**Gras** #pub"),
                                          ("exact_name", "```Nom```")])
def test_pack_rejects_urls_and_markdown(parse, raw, field, value):
    assert parse(json.dumps({**raw, field: value})) is None


def test_pack_values_match_the_guardrails():
    assert guardrails.AVAILABLE_EU == llm_client.AVAILABLE_EU and guardrails.US_ONLY == llm_client.US_ONLY


# --- Garde-fou « US uniquement » -------------------------------------------------------------

def test_us_only_caps_the_score():
    analysis = {"score": 9, "risks": "aucun", "availability_eu": "US uniquement"}
    assert guardrails.check_availability(analysis) is True
    assert analysis == {"score": 6, "risks": guardrails.US_ONLY_REASON + ".", "availability_eu": "US uniquement"}
    low = {"score": 4, "risks": "Fragile.", "availability_eu": "US uniquement"}
    assert guardrails.check_availability(low) is True and low["score"] == 4
    assert low["risks"].startswith(guardrails.US_ONLY_REASON)
    for value in ("Achetable EU/CH", "Inconnu", ""):
        kept = {"score": 9, "risks": "aucun", "availability_eu": value}
        assert guardrails.check_availability(kept) is False and kept["score"] == 9


def test_us_only_default():
    assert config.GUARD_US_ONLY_MAX_SCORE == 6


def test_ecommerce_pass_caps_a_us_only_product(monkeypatch, apify, telegram):
    _one_video_run(apify, usageTotalUsd=0.05)
    us_only = {**parse_product(json.dumps(ANALYSIS_RAW)), "score": 9, "availability_eu": "US uniquement",
               "availability_detail": "Précommande US seulement"}
    monkeypatch.setattr(LLMClient, "qualify_product", lambda self, text, rejected=None: dict(us_only))
    telegram()
    ecommerce.run_ecommerce()
    with database.get_db() as conn:
        row = dict(conn.execute("SELECT * FROM ecommerce_products").fetchone())
    # « US uniquement »: produit éliminé par la note calculée (scoring.py), note 1
    assert row["score"] == 1 and row["risks"].startswith("Disponible aux États-Unis uniquement")
    assert row["availability_eu"] == "US uniquement" and row["availability_detail"] == "Précommande US seulement"
    assert row["voice_over"] == PACK["voice_over"] and row["exact_name"] == PACK["exact_name"]


def test_trends_pass_caps_a_us_only_trend(monkeypatch):
    calls = []
    monkeypatch.setattr(guardrails, "check_availability", lambda analysis: calls.append(analysis) or False)
    import test_trends as tt
    fake = tt.FakeWeb(reddit={("BuyItForLife", "hot"): [tt._reddit("1pan01")]}, suggest={"us": ["a"]})
    monkeypatch.setattr(config, "REDDIT_CLIENT_ID", "id")
    monkeypatch.setattr(config, "REDDIT_CLIENT_SECRET", "secret")
    monkeypatch.setattr(config, "TRENDS_PRODUCT_SUBS", ["BuyItForLife"])
    monkeypatch.setattr(config, "TRENDS_SAAS_SUBS", [])
    monkeypatch.setattr(config, "TRENDS_HN_LISTS", [])
    monkeypatch.setattr(trends.requests, "get", fake)
    monkeypatch.setattr(trends.requests, "post", fake.post)
    monkeypatch.setattr(LLMClient, "qualify_trend", lambda self, text, kind: dict(TREND))
    monkeypatch.setattr(ecommerce_telegram, "send_message", lambda text, reply_markup=None: True)
    trends.run_trends()
    assert len(calls) == 1 and calls[0]["availability_eu"] == "Achetable EU/CH"


# --- Ligne Risques unique ---------------------------------------------------------------------

def _risk(**item):
    return guardrails.risk_line({"risks": "aucun", "availability_eu": "Achetable EU/CH", **item}, PRODUCT_FIELDS)


def test_risk_line_says_no_blocker_only_when_everything_is_clear():
    assert _risk() == guardrails.NO_BLOCKER
    assert _risk(risks="Aucun.") == guardrails.NO_BLOCKER
    assert _risk(availability_eu="Inconnu") == "⚠️ Risques : disponibilité EU/CH non vérifiée"
    assert _risk(availability_eu="") == "⚠️ Risques : disponibilité EU/CH non vérifiée"


def test_risk_line_merges_every_blocker():
    line = _risk(risks="Fragile.", product_name="Lampe Disney", opportunity_type="Affiliation Rapide",
                 unit_economics="Commission 4 % sur 300 $", availability_eu="US uniquement")
    assert line == ("⚠️ Risques : Fragile · marque protégée (Disney) · prix estimé ≈ 300 $, au-dessus de 150 $ "
                    "(achat impulsif TikTok : 15-80 $) · disponible aux États-Unis uniquement")


def test_risk_line_does_not_repeat_what_the_guardrails_already_wrote():
    capped = {"score": 9, "risks": "aucun", "product_name": "Lampe Disney", "search_keywords": [],
              "availability_eu": "US uniquement"}
    guardrails.check_brand(capped, PRODUCT_FIELDS)
    guardrails.check_availability(capped)
    line = guardrails.risk_line(capped, PRODUCT_FIELDS)
    assert line.count("Disney") == 1 and line.count("États-Unis uniquement") == 1


def test_risk_line_reads_the_brand_in_the_exact_name_and_keywords():
    assert "marque protégée (Dyson)" in _risk(exact_name="Dyson Airwrap")
    assert "marque protégée (Lego)" in _risk(search_keywords=["lego set", "b", "c"])


# --- Base de données ------------------------------------------------------------------------

def test_pack_columns_are_stored_for_products_and_trends():
    database.init_database()
    database.insert_product({**_product("tiktok:1", 9), **PACK})
    stored = database.products_to_notify(1)[0]
    assert all(stored[key] == PACK[key] for key in PACK)
    database.insert_trend({**TREND, "external_id": "reddit:1", "source": "Reddit", "community": "r/x", "kind": "produit",
                           "url": "https://x", "title": "t", "points": 1, "comments": 1,
                           "arbitrage": trends.ARBITRAGE_VIRGIN, "suggest_counts": {}})
    trend = database.trends_to_notify(1)[0]
    assert all(trend[key] == TREND_PACK[key] for key in TREND_PACK)


def test_rows_without_a_pack_get_empty_columns():
    database.init_database()
    database.insert_product({key: value for key, value in _product("tiktok:1", 9).items() if key not in PACK})
    assert all(database.products_to_notify(1)[0][key] == "" for key in database.PACK_KEYS)


# --- Voix off MP3 ---------------------------------------------------------------------------

def test_voice_text_prefers_the_voice_over():
    assert voice_audio.voice_text({"voice_over": " Voix\n off ", "script_hook": "h"}) == "Voix off"
    assert voice_audio.voice_text({"script_hook": "Le hook", "script_cta": "Lien en bio"}) == "Le hook Lien en bio"
    assert voice_audio.voice_text({"script_cta": "Lien en bio"}) == "Lien en bio"
    assert voice_audio.voice_text({}) == ""


class FakeCommunicate:
    """Faux edge_tts.Communicate: écrit content dans le fichier, ou lève error."""
    calls = []

    def __init__(self, text, voice, content=b"ID3mp3", error=None):
        self.text, self.voice, self.content, self.error = text, voice, content, error
        FakeCommunicate.calls.append((text, voice))

    async def save(self, path):
        if self.error:
            raise self.error
        with open(path, "wb") as f:
            f.write(self.content)


def _fake_tts(monkeypatch, **kwargs):
    FakeCommunicate.calls = []
    monkeypatch.setattr(voice_audio, "edge_tts",
                        type("E", (), {"Communicate": staticmethod(lambda t, v: FakeCommunicate(t, v, **kwargs))}))


def test_synthesize_writes_the_mp3(monkeypatch, tmp_path):
    _fake_tts(monkeypatch)
    path = str(tmp_path / "v.mp3")
    assert voice_audio.synthesize("Bonjour", path) is True
    assert open(path, "rb").read() == b"ID3mp3" and FakeCommunicate.calls == [("Bonjour", "fr-FR-HenriNeural")]


@pytest.mark.parametrize("kwargs", [{"content": b""}, {"error": OSError("réseau coupé")}])
def test_synthesize_fails_quietly(monkeypatch, tmp_path, kwargs):
    _fake_tts(monkeypatch, **kwargs)
    assert voice_audio.synthesize("Bonjour", str(tmp_path / "v.mp3")) is False


def test_synthesize_without_the_library_or_text(monkeypatch, tmp_path):
    _fake_tts(monkeypatch)
    assert voice_audio.synthesize("  ", str(tmp_path / "v.mp3")) is False and FakeCommunicate.calls == []
    monkeypatch.setattr(voice_audio, "edge_tts", None)
    assert voice_audio.synthesize("Bonjour", str(tmp_path / "v.mp3")) is False


def test_voice_defaults():
    assert config.VOICE_OVER_MIN_SCORE == 7 and config.TTS_VOICE == "fr-FR-HenriNeural"
    assert config.TTS_TIMEOUT_SECS == 60


# --- Envoi sendAudio ------------------------------------------------------------------------

class FakeAudioTelegram:
    def __init__(self, ok=True):
        self.ok, self.requests = ok, []

    def __call__(self, request, timeout=None):
        self.requests.append({"url": request.full_url, "timeout": timeout, "data": request.data,
                              "type": request.get_header("Content-type")})
        import io
        return io.BytesIO(json.dumps({"ok": self.ok, "description": "Bad Request"}).encode())


def test_send_audio_posts_a_multipart_mp3(monkeypatch, tmp_path):
    fake = FakeAudioTelegram()
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    path = tmp_path / "voix-off_x.mp3"
    path.write_bytes(b"ID3\x00\xffmp3")
    assert ecommerce_telegram.send_audio(str(path), "Voix off — " + "x" * 80, "🎙️ légende") is True
    sent = fake.requests[0]
    assert sent["url"] == "https://api.telegram.org/bottest-token/sendAudio" and sent["timeout"] == 60
    assert sent["type"].startswith("multipart/form-data; boundary=radar-")
    boundary = sent["type"].split("boundary=")[1].encode()
    assert sent["data"].startswith(b"--" + boundary) and sent["data"].endswith(b"--" + boundary + b"--\r\n")
    assert b'name="chat_id"\r\n\r\n42\r\n' in sent["data"]
    assert ('name="title"\r\n\r\nVoix off — ' + "x" * 53 + "\r\n").encode() in sent["data"]     # 64 caractères
    assert b'name="audio"; filename="voix-off_x.mp3"\r\nContent-Type: audio/mpeg\r\n\r\nID3\x00\xffmp3\r\n' \
        in sent["data"]


def test_send_audio_failures(monkeypatch, tmp_path, capsys):
    fake = FakeAudioTelegram(ok=False)
    monkeypatch.setattr(urllib.request, "urlopen", fake)
    path = tmp_path / "v.mp3"
    path.write_bytes(b"x")
    assert ecommerce_telegram.send_audio(str(path), "t") is False
    assert ecommerce_telegram.send_audio(str(tmp_path / "absent.mp3"), "t") is False
    assert "fichier audio illisible (FileNotFoundError)" in capsys.readouterr().out
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "")
    assert ecommerce_telegram.send_audio(str(path), "t") is False and len(fake.requests) == 1


def _voice_on(monkeypatch, synthesized=True, sent=True):
    monkeypatch.setattr(config, "VOICE_OVER_AUDIO", True)
    calls = {"synth": [], "audio": []}

    def synth(text, path):
        calls["synth"].append((text, path))
        if synthesized:
            open(path, "wb").write(b"mp3")
        return synthesized
    monkeypatch.setattr(voice_audio, "synthesize", synth)
    monkeypatch.setattr(ecommerce_telegram, "send_audio",
                        lambda path, title, caption="": calls["audio"].append((path, title, os.path.exists(path)))
                        or sent)
    return calls


def test_voice_over_is_sent_after_a_good_card(monkeypatch, capsys):
    calls = _voice_on(monkeypatch)
    assert ecommerce_telegram.send_voice_over({**PACK, "score": 7}, "Poêle « fonte »") is True
    assert calls["synth"][0][0] == PACK["voice_over"]
    path, title, existed = calls["audio"][0]
    assert path.endswith("voix-off_poele-fonte.mp3") and title == "Voix off — Poêle « fonte »" and existed
    assert not os.path.exists(path)                                     # dossier temporaire supprimé
    assert "🎙️ Voix off MP3 envoyée" in capsys.readouterr().out


@pytest.mark.parametrize("item, enabled", [({**PACK, "score": 6}, True), ({**PACK, "score": 9}, False),
                                           ({"score": 9}, True)])
def test_no_voice_over_below_the_score_when_disabled_or_without_text(monkeypatch, item, enabled):
    calls = _voice_on(monkeypatch)
    monkeypatch.setattr(config, "VOICE_OVER_AUDIO", enabled)
    assert ecommerce_telegram.send_voice_over(item, "t") is False
    assert calls == {"synth": [], "audio": []}


def test_failed_synthesis_sends_no_audio(monkeypatch, capsys):
    calls = _voice_on(monkeypatch, synthesized=False)
    assert ecommerce_telegram.send_voice_over({**PACK, "score": 9}, "t") is False
    assert calls["audio"] == [] and "synthèse audio indisponible" in capsys.readouterr().out


def test_voice_over_flag_reads_the_environment(monkeypatch):
    import importlib
    for value, expected in (("false", False), ("0", False), ("oui", True), ("", True)):
        monkeypatch.setenv("VOICE_OVER_AUDIO", value)
        assert importlib.reload(config).VOICE_OVER_AUDIO is expected
    monkeypatch.delenv("VOICE_OVER_AUDIO")
    importlib.reload(config)


# --- Branchement dans les notifications -----------------------------------------------------

def _record_voice(monkeypatch):
    voiced = []
    monkeypatch.setattr(ecommerce_telegram, "send_voice_over", lambda item, title: voiced.append(title) or True)
    return voiced


@pytest.mark.parametrize("ok", [True, False])
def test_notify_products_sends_the_voice_over_only_after_a_sent_card(monkeypatch, ok):
    voiced = _record_voice(monkeypatch)
    monkeypatch.setattr(ecommerce_telegram, "send_message", lambda text, reply_markup=None: ok)
    database.init_database()
    database.insert_product(_product("tiktok:1", 9))
    ecommerce_telegram.notify_products()
    assert voiced == ([PACK["exact_name"]] if ok else [])


@pytest.mark.parametrize("ok", [True, False])
def test_notify_trends_sends_the_voice_over_only_after_a_sent_card(monkeypatch, ok):
    voiced = _record_voice(monkeypatch)
    monkeypatch.setattr(ecommerce_telegram, "send_message", lambda text, reply_markup=None: ok)
    database.init_database()
    database.insert_trend({**TREND, "external_id": "reddit:1", "source": "Reddit", "community": "r/x", "kind": "produit",
                           "url": "https://x", "title": "t", "points": 1, "comments": 1,
                           "arbitrage": trends.ARBITRAGE_VIRGIN, "suggest_counts": {}})
    trends.notify_trends()
    assert voiced == ([TREND_PACK["exact_name"]] if ok else [])


def test_test_telegram_also_sends_the_demo_voice_over(monkeypatch, telegram):
    voiced = _record_voice(monkeypatch)
    telegram()
    assert ecommerce_telegram.send_test_card() is True
    assert voiced == ["Organiseur de câbles magnétique (DÉMO)"]
    assert ecommerce_telegram.DEMO_PRODUCT["score"] >= config.VOICE_OVER_MIN_SCORE
    assert ecommerce_telegram.DEMO_PRODUCT["voice_over"]


# --- Kit affiliation ------------------------------------------------------------------------

def test_affiliation_kit_has_the_pack_and_the_storefront(isolated):
    path = launchpad.write_kit({**ITEM, **PACK}, _kit(llm_client.TYPE_AFFILIATION), KIT_AFFILIATE, today=TODAY)[0]
    text = open(path, encoding="utf-8").read()
    assert "## Pack vidéo prêt à publier" in text
    assert f"- Texte écran (0-3 s) : {PACK['screen_text']}" in text
    assert f"- Voix off (15 s) : {PACK['voice_over']}" in text and f"- Légende : {PACK['post_caption']}" in text
    assert "- Vitrine : https://beacons.ai/moi#cuisine" in text
    assert "- Créer et publier : CapCut https://www.capcut.com/editor" in text
    assert text.index("## Pack vidéo") < text.index("## Script 1")


def test_affiliation_kit_without_a_match_uses_the_default_storefront(isolated):
    path = launchpad.write_kit(ITEM, _kit(llm_client.TYPE_AFFILIATION), None, today=TODAY)[0]
    text = open(path, encoding="utf-8").read()
    assert ("- Lien vitrine à mettre en bio : https://beacons.ai/test-vitrine "
            "(vitrine par défaut, DEFAULT_STOREFRONT_URL)") in text
    assert "## Pack vidéo" not in text                                   # ancienne fiche sans pack


# --- Échappement et migration -----------------------------------------------------------------

def test_product_risk_line_is_escaped():
    message = ecommerce_telegram.format_product_message(_product(risks="<b>Fragile</b> & cher"))
    assert "⚠️ Risques : &lt;b&gt;Fragile&lt;/b&gt; &amp; cher" in message


def test_trend_card_fields_are_escaped():
    trend = {**TREND, "id": 1, "source": "Reddit", "community": "r/<x>", "points": 5, "comments": 2, "url": "",
             "arbitrage": trends.ARBITRAGE_VIRGIN, "suggest_counts": {}, "demand_signal": "x < y & z",
             "availability_detail": "<i>Galaxus</i>"}
    text = trends.format_trend_message(trend)
    assert "🔥 <b>Pourquoi maintenant :</b> x &lt; y &amp; z" in text
    assert "r/&lt;x&gt;" in text and "&lt;i&gt;Galaxus&lt;/i&gt;" in text


def test_old_databases_get_empty_pack_columns(isolated):
    import sqlite3
    conn = sqlite3.connect(isolated)
    conn.execute("""CREATE TABLE ecommerce_products (id INTEGER PRIMARY KEY AUTOINCREMENT, external_id TEXT UNIQUE NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP, platform TEXT NOT NULL, url TEXT NOT NULL,
                    caption TEXT NOT NULL, buy_signals INTEGER NOT NULL, score INTEGER NOT NULL,
                    product_name TEXT NOT NULL, demand_proof TEXT NOT NULL, margin_potential TEXT NOT NULL,
                    marketing_angle TEXT NOT NULL, search_keywords TEXT NOT NULL, video_hook TEXT NOT NULL,
                    risks TEXT NOT NULL)""")
    conn.execute("""INSERT INTO ecommerce_products (external_id, platform, url, caption, buy_signals, score,
                    product_name, demand_proof, margin_potential, marketing_angle, search_keywords, video_hook, risks)
                    VALUES ('tiktok:old', 'TikTok', 'u', 'c', 2, 8, 'Ancien', 'd', 'Moyen', 'a', '[]', 'h', 'r')""")
    conn.execute("""CREATE TABLE trends (id INTEGER PRIMARY KEY AUTOINCREMENT, external_id TEXT UNIQUE NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP, source TEXT NOT NULL, community TEXT NOT NULL,
                    kind TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL, points INTEGER NOT NULL,
                    comments INTEGER NOT NULL, score INTEGER NOT NULL, opportunity_type TEXT NOT NULL,
                    name TEXT NOT NULL, keyword TEXT NOT NULL, keyword_fr TEXT NOT NULL, demand_signal TEXT NOT NULL,
                    risks TEXT NOT NULL, arbitrage TEXT NOT NULL, suggest_counts TEXT NOT NULL, notified_at DATETIME)""")
    conn.commit()
    conn.close()
    database.init_database()
    old = database.products_to_notify(1)[0]
    assert all(old[key] == "" for key in database.PACK_KEYS)
    with database.get_db() as conn:
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(trends)")}
    assert set(database.PACK_KEYS) <= columns
