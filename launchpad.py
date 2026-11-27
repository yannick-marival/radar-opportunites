"""
Usine de lancement (lot 4): kit prêt à déployer pour chaque opportunité notée
>= LAUNCH_MIN_SCORE, dans le dossier launches/ (ignoré par git).

Le LLM n'écrit que des TEXTES (JSON strict, validé); les fichiers (Markdown, pages HTML)
sont construits par Python à partir de modèles fixes, tout le texte échappé. Les liens
viennent de affiliate_matcher et des liens de recherche, jamais du LLM.

Selon opportunity_type:
- « Affiliation Rapide »: <date>_<slug>_affiliation.md (3 scripts TikTok / Reels, 1 post
  X / Threads, description, hashtags FR et EN, lien affilié et lien de recherche partenaire).
- « E-commerce Physique »: <date>_<slug>_shop.html (page mono-produit AIDA) et
  <date>_<slug>_ads.md (3 angles publicitaires: Douleur, Statut, Urgence).
- « Micro-SaaS / Outil IA »: <date>_<slug>_mvp_prompt.md (cahier des charges à coller
  dans Claude Code) et <date>_<slug>_waitlist.html (page de liste d'attente).

Garde-fous (refus de la réponse sinon):
- aucune URL dans les textes, texte brut (ni ** ni ```);
- aucune preuve sociale inventée ni fausse urgence (avis, témoignages, étoiles,
  « clients satisfaits », « stock limité »...): publicité trompeuse au sens de la LCD.
  La page de vente garde un emplacement « vrais avis à ajouter », vide;
- affiliation: chaque appel à l'action et le post X signalent le lien affilié (#pub...);
- la page de liste d'attente n'envoie rien tant que vous n'avez pas branché votre service
  de formulaire, et affiche une mention de confidentialité (nLPD) à compléter.
Un fichier existant n'est jamais écrasé (suffixe -2, -3...).
"""
import html
import json
import os
import re
import time
import unicodedata
import urllib.parse
from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

import affiliate_matcher
import config
from llm_client import AFFILIATE_DISCLOSURES, MARKDOWN_MARKERS, TYPE_AFFILIATION

TYPE_SHOP = "E-commerce Physique"
TYPE_SAAS = "Micro-SaaS / Outil IA"
AD_ANGLES = ["Douleur", "Statut", "Urgence"]
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

# Preuve sociale inventée et fausse urgence: refusées (heuristique, en minuscules)
FORBIDDEN_CLAIMS = ("avis client", "avis vérifié", "témoignage", "clients satisfaits", "client satisfait",
                    "★", "⭐", "5 étoiles", "cinq étoiles", "best-seller", "stock limité", "dernières pièces",
                    "plus que quelques", "offre expire", "compte à rebours", "garanti à vie", "satisfait ou remboursé",
                    "reviews", "testimonial", "limited stock", "only a few left", "best seller")


def amazon_search_url(keyword: str) -> str:
    return "https://www.amazon.com/s?k=" + urllib.parse.quote_plus(str(keyword or "").strip())


def launches_dir() -> str:
    path = config.LAUNCHES_DIR
    return path if os.path.isabs(path) else os.path.join(PROJECT_DIR, path)


# --- Schémas des textes (validation stricte) ---------------------------------------

class _Text(BaseModel):
    model_config = ConfigDict(strict=True)


class Script(_Text):
    hook: str = Field(min_length=1)
    demonstration: str = Field(min_length=1)
    cta: str = Field(min_length=1)


class AffiliationKit(_Text):
    scripts: List[Script] = Field(min_length=3, max_length=3)
    x_post: str = Field(min_length=1, max_length=280)
    description: str = Field(min_length=1)
    hashtags_fr: List[str] = Field(min_length=3, max_length=8)
    hashtags_en: List[str] = Field(min_length=3, max_length=8)

    @model_validator(mode="after")
    def disclosed(self):
        for text in [s.cta for s in self.scripts] + [self.x_post]:
            if not any(d in text.lower() for d in AFFILIATE_DISCLOSURES):
                raise ValueError("kit refusé: chaque cta et le post X doivent signaler le lien affilié")
        return self


class FAQ(_Text):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)


class Ad(_Text):
    angle: str
    headline: str = Field(min_length=1)
    primary_text: str = Field(min_length=1)


class ShopKit(_Text):
    headline: str = Field(min_length=1)
    problem: str = Field(min_length=1)
    benefits: List[str] = Field(min_length=3, max_length=5)
    demonstration: str = Field(min_length=1)
    faq: List[FAQ] = Field(min_length=3, max_length=5)
    cta_label: str = Field(min_length=1, max_length=40)
    ads: List[Ad] = Field(min_length=3, max_length=3)

    @model_validator(mode="after")
    def angles(self):
        if [a.angle for a in self.ads] != AD_ANGLES:
            raise ValueError("kit refusé: les 3 publicités doivent suivre les angles Douleur, Statut, Urgence")
        return self


class SaasKit(_Text):
    problem: str = Field(min_length=1)
    target_user: str = Field(min_length=1)
    core_features: List[str] = Field(min_length=3, max_length=6)
    out_of_scope: List[str] = Field(min_length=1, max_length=6)
    stack: str = Field(min_length=1)
    success_metric: str = Field(min_length=1)
    waitlist_headline: str = Field(min_length=1)
    waitlist_subheadline: str = Field(min_length=1)
    waitlist_benefits: List[str] = Field(min_length=3, max_length=3)
    cta_label: str = Field(min_length=1, max_length=40)


SCHEMAS = {TYPE_AFFILIATION: AffiliationKit, TYPE_SHOP: ShopKit, TYPE_SAAS: SaasKit}


def _strings(value: Any) -> List[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def parse_kit(opportunity_type: str, content: Optional[str]) -> Optional[Dict[str, Any]]:
    """Valide les textes du kit. None (avec la raison dans le log) si invalide."""
    schema = SCHEMAS.get(opportunity_type)
    if not schema or not content:
        return None
    try:
        kit = schema.model_validate_json(content).model_dump()
    except ValidationError as e:
        refused = [err["msg"] for err in e.errors() if "kit refusé" in err["msg"]]
        reason = refused[0].removeprefix("Value error, ") if refused else f"réponse hors schéma ({e.error_count()} erreur(s))"
        print(f"  ⚠️ Kit de lancement: {reason}")
        return None
    texts = _strings(kit)
    problems = []
    if any(not t.strip() for t in texts):
        problems.append("texte vide")
    if any(m in t for t in texts for m in MARKDOWN_MARKERS):
        problems.append("Markdown (texte brut uniquement)")
    if any(u in t.lower() for t in texts for u in ("http", "www.")):
        problems.append("URL dans le texte (les liens viennent de affiliate_matcher)")
    claims = sorted({c for t in texts for c in FORBIDDEN_CLAIMS if c in t.lower()})
    if claims:
        problems.append(f"preuve sociale inventée ou fausse urgence ({', '.join(claims)})")
    if problems:
        print(f"  ⚠️ Kit de lancement refusé: {problems[0]}")
        return None
    return kit


# --- Prompt ------------------------------------------------------------------------

_RULES = """RÈGLES ABSOLUES:
- Texte brut, en français sauf indication: AUCUN Markdown (ni **, ni ```), AUCUNE URL, aucun lien.
- Aucune preuve sociale inventée: ni avis, ni témoignage, ni étoiles, ni nombre de clients ou de ventes.
- Aucune fausse urgence: ni stock limité, ni compte à rebours, ni offre qui expire.
- Aucune promesse de gain, de santé ou de résultat garanti. Rester factuel et prudent."""

_FORMATS = {
    TYPE_AFFILIATION: """RÉPONSE JSON (tous les champs obligatoires):
- scripts: EXACTEMENT 3 variantes de script TikTok / Reels de 15 s, chacune {"hook", "demonstration", "cta"};
  hook = 2 premières secondes; cta vers « le lien dans ma bio », qui SIGNALE le lien affilié (#pub ou « lien affilié »)
- x_post: post X / Threads de 280 caractères max, avec 2 ou 3 mots-clés utiles, qui signale le lien affilié (#pub)
- description: description de la vidéo (2 phrases)
- hashtags_fr: 3 à 8 hashtags francophones (avec #)
- hashtags_en: 3 à 8 hashtags anglophones (avec #)""",
    TYPE_SHOP: """RÉPONSE JSON (tous les champs obligatoires), pour une page de vente mono-produit (structure AIDA):
- headline: la promesse principale, concrète et vérifiable (12 mots max)
- problem: le problème du quotidien que le produit résout (2 phrases)
- benefits: 3 à 5 bénéfices concrets, une phrase chacun
- demonstration: ce que montre la démonstration du produit (2 phrases)
- faq: 3 à 5 objets {"question", "answer"} (livraison, utilisation, entretien...), sans inventer de délai ni de garantie
- cta_label: texte du bouton d'achat (40 caractères max)
- ads: EXACTEMENT 3 publicités Meta / TikTok Ads, dans cet ordre d'angle: "Douleur", "Statut", "Urgence",
  chacune {"angle", "headline", "primary_text"}; l'angle « Urgence » parle du problème qui revient chaque jour,
  JAMAIS d'un stock ou d'un délai inventé""",
    TYPE_SAAS: """RÉPONSE JSON (tous les champs obligatoires), pour un cahier des charges de MVP et une page de liste d'attente:
- problem: le problème précis à résoudre (2 phrases)
- target_user: l'utilisateur cible (1 phrase)
- core_features: 3 à 6 fonctionnalités indispensables du MVP, une phrase chacune
- out_of_scope: 1 à 6 choses à NE PAS construire dans le MVP
- stack: pile technique simple et gratuite pour démarrer (1 phrase)
- success_metric: le signal qui prouve la demande en 2 semaines (1 phrase, chiffre prudent)
- waitlist_headline: titre de la page de liste d'attente (12 mots max)
- waitlist_subheadline: sous-titre (1 phrase)
- waitlist_benefits: EXACTEMENT 3 bénéfices, une phrase chacun
- cta_label: texte du bouton d'inscription (40 caractères max)""",
}


def kit_prompt(opportunity_type: str) -> str:
    return ("Tu prépares un kit de lancement pour un débutant en Suisse romande, budget 0 CHF.\n\n"
            f"{_RULES}\n\n{_FORMATS[opportunity_type]}")


def brief(item: Dict[str, Any]) -> str:
    """Résumé de l'opportunité envoyé au LLM: analyse seulement, ni pseudo ni lien."""
    name = item.get("name") or item.get("product_name") or ""
    keywords = item.get("search_keywords") or [item.get("keyword") or "", item.get("keyword_fr") or ""]
    lines = [f"OPPORTUNITÉ: {name}", f"TYPE: {item.get('opportunity_type')}",
             f"MOTS-CLÉS: {', '.join(k for k in keywords if k)}",
             f"DEMANDE: {item.get('demand_signal') or item.get('demand_proof') or ''}",
             f"UNIT ECONOMICS: {item.get('unit_economics') or ''}",
             f"POTENTIEL CH/FR: {item.get('arbitrage_ch_fr') or ''}",
             f"RISQUES: {item.get('risks') or ''}",
             f"SCRIPT DE DÉPART: {item.get('script_hook') or ''} / {item.get('script_demo') or ''}"]
    return "\n".join(lines)


# --- Fichiers ------------------------------------------------------------------------

def slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")[:50].strip("-")
    return value or "opportunite"


def _write(directory: str, base: str, suffix: str, content: str) -> str:
    """Écrit sans jamais écraser: base_suffix, puis base-2_suffix, base-3_suffix..."""
    os.makedirs(directory, exist_ok=True)
    n = 1
    while True:
        name = f"{base}{'' if n == 1 else f'-{n}'}_{suffix}"
        path = os.path.join(directory, name)
        try:
            with open(path, "x", encoding="utf-8") as f:
                f.write(content)
            return path
        except FileExistsError:
            n += 1


def _esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _safe_url(url: Optional[str]) -> Optional[str]:
    return url if isinstance(url, str) and url.lower().startswith(("https://", "http://")) else None


_CSS = """*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
color:#1d1d1f;background:#fafafa;line-height:1.55}main{max-width:720px;margin:0 auto;padding:32px 16px}
h1{font-size:clamp(1.8rem,5vw,2.6rem);line-height:1.15;margin:.2em 0}h2{font-size:1.25rem;margin-top:2em}
.lead{font-size:1.15rem;color:#444}.cta{display:inline-block;margin:20px 0;padding:14px 26px;border-radius:10px;
background:#0a7d4f;color:#fff;text-decoration:none;font-weight:600;border:0;font-size:1rem;cursor:pointer}
.box{background:#fff;border:1px solid #e3e3e3;border-radius:12px;padding:16px 20px;margin:12px 0}
.todo{border-style:dashed;color:#8a5a00;background:#fffaf0}small{color:#666}
input[type=email]{width:100%;padding:12px;border:1px solid #ccc;border-radius:8px;font-size:1rem}"""


def _page(title: str, body: str) -> str:
    return (f'<!doctype html>\n<html lang="fr">\n<head>\n<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n<title>{_esc(title)}</title>\n'
            f"<style>{_CSS}</style>\n</head>\n<body>\n<main>\n{body}\n</main>\n</body>\n</html>\n")


def render_affiliation(item: Dict[str, Any], kit: Dict[str, Any], affiliate: Optional[Dict[str, Any]]) -> str:
    name = item.get("name") or item.get("product_name")
    keyword = (item.get("search_keywords") or [item.get("keyword")])[0] or name
    shop = affiliate_matcher.storefront(affiliate)
    link = _safe_url(shop["url"])
    lines = [f"# Kit affiliation : {name}", "",
             f"Score {item.get('score')}/10. Unit economics : {item.get('unit_economics') or '?'}", "",
             "## Liens", "",
             f"- Lien vitrine à mettre en bio : {link or 'aucun lien valide'}"
             + (" (vitrine par défaut, DEFAULT_STOREFRONT_URL)" if shop["default"] else ""),
             f"- Recherche partenaire à ajouter à votre vitrine Beacons : {amazon_search_url(keyword)}",
             "- Rappel : jamais de lien Amazon brut en DM ou en commentaire, toujours la vitrine.", ""]
    pack = [(label, " ".join(str(item.get(key) or "").split()))
            for label, key in (("Texte écran (0-3 s)", "screen_text"), ("Voix off (15 s)", "voice_over"),
                               ("Légende", "post_caption"))]
    if any(text for _, text in pack):
        lines += ["## Pack vidéo prêt à publier", ""]
        lines += [f"- {label} : {text}" for label, text in pack if text]
        lines += [f"- Vitrine : {link or 'aucun lien valide'}",
                  "- Créer et publier : " + " · ".join(f"{label} {url}" for label, url in config.PUBLISH_LINKS), ""]
    for i, script in enumerate(kit["scripts"], 1):
        lines += [f"## Script {i} (15 s)", "", f"- Hook (2 s) : {script['hook']}",
                  f"- Démonstration : {script['demonstration']}", f"- Appel à l'action : {script['cta']}", ""]
    lines += ["## Post X / Threads", "", kit["x_post"], "", "## Description de la vidéo", "", kit["description"], "",
              "## Hashtags", "", "FR : " + " ".join(kit["hashtags_fr"]), "", "EN : " + " ".join(kit["hashtags_en"]), ""]
    return "\n".join(lines)


def render_shop(item: Dict[str, Any], kit: Dict[str, Any], affiliate: Optional[Dict[str, Any]]) -> str:
    name = item.get("name") or item.get("product_name")
    link = _safe_url((affiliate or {}).get("url"))
    button = (f'<a class="cta" href="{_esc(link)}" rel="sponsored noopener">{_esc(kit["cta_label"])}</a>' if link else
              f'<a class="cta" href="#">{_esc(kit["cta_label"])}</a>\n'
              '<p class="box todo">À faire : remplacez « # » par votre lien de vente (Shopify, Stripe Payment Link...).</p>')
    benefits = "\n".join(f"<li>{_esc(b)}</li>" for b in kit["benefits"])
    faq = "\n".join(f'<div class="box"><strong>{_esc(q["question"])}</strong><p>{_esc(q["answer"])}</p></div>'
                    for q in kit["faq"])
    disclosure = ("<p><small>Lien affilié : je peux toucher une commission sur les achats, sans surcoût pour vous."
                  "</small></p>" if link and (affiliate or {}).get("label") else "")
    body = (f"<h1>{_esc(kit['headline'])}</h1>\n<p class=\"lead\">{_esc(kit['problem'])}</p>\n{button}\n"
            f"<h2>Ce que ça change</h2>\n<ul>\n{benefits}\n</ul>\n"
            f"<h2>Démonstration</h2>\n<p>{_esc(kit['demonstration'])}</p>\n"
            "<h2>Avis clients</h2>\n<p class=\"box todo\">À compléter uniquement avec de vrais avis, publiés avec "
            "l'accord de leurs auteurs. Ne jamais inventer d'avis, d'étoiles ni de nombre de ventes.</p>\n"
            f"<h2>Questions fréquentes</h2>\n{faq}\n{button}\n{disclosure}")
    return _page(str(name), body)


def render_ads(item: Dict[str, Any], kit: Dict[str, Any]) -> str:
    lines = [f"# Publicités Meta / TikTok Ads : {item.get('name') or item.get('product_name')}", "",
             "Avant diffusion : vérifiez chaque affirmation, et marquez la publicité comme telle.", ""]
    for ad in kit["ads"]:
        lines += [f"## Angle {ad['angle']}", "", f"Titre : {ad['headline']}", "", ad["primary_text"], ""]
    return "\n".join(lines)


def render_mvp_prompt(item: Dict[str, Any], kit: Dict[str, Any]) -> str:
    name = item.get("name") or item.get("product_name")
    lines = [f"# Cahier des charges MVP : {name}", "",
             "Construis le plus petit MVP utilisable de cet outil. Procède par étapes, écris des tests,",
             "ne stocke aucun secret dans le code (fichier .env ignoré par git), ne collecte que les données",
             "indispensables (nLPD) et demande-moi confirmation avant toute action irréversible.", "",
             "## Problème", "", kit["problem"], "", "## Utilisateur cible", "", kit["target_user"], "",
             "## Fonctionnalités du MVP", ""]
    lines += [f"- {f}" for f in kit["core_features"]]
    lines += ["", "## Hors périmètre", ""] + [f"- {f}" for f in kit["out_of_scope"]]
    lines += ["", "## Pile technique", "", kit["stack"], "", "## Signal de succès (2 semaines)", "",
              kit["success_metric"], "", "## Contexte de la détection", "",
              f"- Demande observée : {item.get('demand_signal') or ''}",
              f"- Unit economics estimés : {item.get('unit_economics') or ''}",
              f"- Potentiel CH/FR : {item.get('arbitrage_ch_fr') or ''}", ""]
    return "\n".join(lines)


def render_waitlist(item: Dict[str, Any], kit: Dict[str, Any]) -> str:
    benefits = "\n".join(f"<li>{_esc(b)}</li>" for b in kit["waitlist_benefits"])
    body = (f"<h1>{_esc(kit['waitlist_headline'])}</h1>\n<p class=\"lead\">{_esc(kit['waitlist_subheadline'])}</p>\n"
            f"<ul>\n{benefits}\n</ul>\n"
            '<!-- À faire: remplacez action="#" par l\'adresse de votre service de formulaire (Tally, Formspree...).\n'
            '     Tant que action="#", rien n\'est envoyé ni collecté. -->\n'
            '<form class="box" action="#" method="post" onsubmit="return this.action.slice(-1) !== \'#\'">\n'
            '<label for="email">Votre e-mail</label>\n'
            '<input id="email" name="email" type="email" required autocomplete="email">\n'
            f'<button class="cta" type="submit">{_esc(kit["cta_label"])}</button>\n'
            "<p><small>Confidentialité : votre e-mail sert uniquement à vous prévenir du lancement. Il n'est ni "
            "vendu ni partagé, et vous pouvez demander sa suppression à tout moment. Responsable du traitement : "
            "[votre nom et votre e-mail de contact, à compléter].</small></p>\n</form>")
    return _page(str(item.get("name") or item.get("product_name")), body)


def write_kit(item: Dict[str, Any], kit: Dict[str, Any], affiliate: Optional[Dict[str, Any]] = None,
              today: Optional[date] = None) -> List[str]:
    """Écrit les fichiers du kit; retourne leurs chemins relatifs au dossier du projet
    (absolus si LAUNCHES_DIR est hors du projet)."""
    directory = launches_dir()
    base = f"{(today or date.today()).isoformat()}_{slug(item.get('name') or item.get('product_name') or '')}"
    kind = item.get("opportunity_type")
    if kind == TYPE_AFFILIATION:
        files = [("affiliation.md", render_affiliation(item, kit, affiliate))]
    elif kind == TYPE_SHOP:
        files = [("shop.html", render_shop(item, kit, affiliate)), ("ads.md", render_ads(item, kit))]
    elif kind == TYPE_SAAS:
        files = [("mvp_prompt.md", render_mvp_prompt(item, kit)), ("waitlist.html", render_waitlist(item, kit))]
    else:
        return []
    paths = [_write(directory, base, suffix, content) for suffix, content in files]
    inside = os.path.commonpath([os.path.abspath(directory), PROJECT_DIR]) == PROJECT_DIR
    return [os.path.relpath(p, PROJECT_DIR) if inside else os.path.abspath(p) for p in paths]


# --- Génération ------------------------------------------------------------------------

def demo_kit(opportunity_type: str) -> Dict[str, Any]:
    """Textes de démonstration (--dry-run), valides pour chaque type."""
    script = {"hook": "Regarde ça (démo)", "demonstration": "Démonstration en 10 secondes", "cta": "Lien affilié en bio #pub"}
    if opportunity_type == TYPE_AFFILIATION:
        return {"scripts": [script] * 3, "x_post": "Démo de post #pub", "description": "Description de démo.",
                "hashtags_fr": ["#demo", "#astuce", "#maison"], "hashtags_en": ["#demo", "#tips", "#home"]}
    if opportunity_type == TYPE_SHOP:
        return {"headline": "Promesse de démo", "problem": "Problème de démo.", "benefits": ["A", "B", "C"],
                "demonstration": "Démonstration de démo.", "faq": [{"question": "Q ?", "answer": "R."}] * 3,
                "cta_label": "Commander", "ads": [{"angle": a, "headline": "Titre", "primary_text": "Texte"}
                                                   for a in AD_ANGLES]}
    return {"problem": "Problème de démo.", "target_user": "Indépendants", "core_features": ["A", "B", "C"],
            "out_of_scope": ["Application mobile"], "stack": "Python et SQLite", "success_metric": "20 inscrits",
            "waitlist_headline": "Titre de démo", "waitlist_subheadline": "Sous-titre", "waitlist_benefits": ["A", "B", "C"],
            "cta_label": "Me prévenir"}


def create_kit(item: Dict[str, Any], client, affiliate: Optional[Dict[str, Any]] = None,
               dry_run: bool = False) -> List[str]:
    """Kit de lancement si score >= LAUNCH_MIN_SCORE et type connu; [] sinon ou en cas d'échec."""
    kind = item.get("opportunity_type")
    if int(item.get("score") or 0) < config.LAUNCH_MIN_SCORE or kind not in SCHEMAS:
        return []
    if dry_run:
        kit = demo_kit(kind)
    else:
        if config.ECOMMERCE_LLM_MIN_INTERVAL_SECS > 0:
            time.sleep(config.ECOMMERCE_LLM_MIN_INTERVAL_SECS)  # limite de débit Groq
        kit = client.generate_json(kit_prompt(kind), brief(item) + "\n\nRédige le kit avec le JSON imposé.",
                                   lambda content: parse_kit(kind, content), "Kit de lancement")
    if not kit:
        return []
    try:
        paths = write_kit(item, kit, affiliate)
    except OSError as e:
        print(f"  ⚠️ Kit de lancement non écrit ({type(e).__name__})")
        return []
    print(f"  🚀 Kit de lancement: {', '.join(paths)}")
    return paths


def kit_section(paths: List[str]) -> str:
    """Bloc Telegram: fichiers générés et commande pour démarrer."""
    if not paths:
        return ""
    lines = ["📁 <b>Kit complet :</b>"]
    for path in paths:
        if path.endswith("_mvp_prompt.md"):
            lines.append(f'<code>claude "$(cat {html.escape(path)})"</code>')
        elif path.endswith(".html"):
            lines.append(f"Ouvrir dans le navigateur : <code>{html.escape(path)}</code>")
        else:
            lines.append(f"<code>{html.escape(path)}</code>")
    return "\n".join(lines)


def decode_paths(value: Any) -> List[str]:
    try:
        paths = json.loads(value or "[]")
    except ValueError:
        return []
    return [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else []
