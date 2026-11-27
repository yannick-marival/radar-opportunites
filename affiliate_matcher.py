"""
Liens d'affiliation du pipeline e-commerce (radar.py --ecommerce).

Les règles viennent de affiliates.json (liens personnels, ignoré par git). S'il
n'existe pas, le modèle affiliates.example.json est utilisé, et les liens sont
signalés comme liens de démonstration. Aucun des deux, ou fichier illisible:
None, jamais de plantage du pipeline.

Format:
    {"default_showcase": "https://...",
     "rules": [{"keywords": ["car", "auto"], "label": "Accessoires Auto", "url": "https://..."}]}

Correspondance déterministe et insensible à la casse: le nom du produit, sa
catégorie et ses mots-clés de recherche (extraits par le QUALIFIER) sont mis en
minuscules, puis chaque mot-clé de règle est cherché comme mot entier (pluriel
« s »/« es » accepté: « car » trouve « cars » mais pas « card »). La première
règle du fichier qui correspond l'emporte; sinon default_showcase s'il est défini.
"""
import json
import os
import re
from typing import Any, Dict, Iterable, Optional

import config

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve(path: str) -> str:
    """Chemin relatif = relatif au dossier du projet (pas au dossier courant)."""
    return path if os.path.isabs(path) else os.path.join(PROJECT_DIR, path)


def _valid_url(value: Any) -> bool:
    return isinstance(value, str) and value.strip().lower().startswith(("https://", "http://"))


def load_affiliates(path: Optional[str] = None,
                    example_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Règles d'affiliation: affiliates.json, sinon le modèle. None si aucun fichier
    n'existe ou si le fichier est illisible (avertissement dans le log)."""
    path = _resolve(path or config.AFFILIATES_PATH)
    example_path = _resolve(example_path or config.AFFILIATES_EXAMPLE_PATH)
    if os.path.isfile(path):
        chosen, demo = path, False
    elif os.path.isfile(example_path):
        chosen, demo = example_path, True
    else:
        return None
    try:
        with open(chosen, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        print(f"  ⚠️ Affiliation: {os.path.basename(chosen)} illisible ({type(e).__name__}), aucun lien ajouté")
        return None
    if not isinstance(data, dict):
        print(f"  ⚠️ Affiliation: {os.path.basename(chosen)} n'est pas un objet JSON, aucun lien ajouté")
        return None
    rules = []
    for rule in data.get("rules") or []:
        if not isinstance(rule, dict) or not _valid_url(rule.get("url")):
            continue
        keywords = [k.strip().lower() for k in rule.get("keywords") or [] if isinstance(k, str) and k.strip()]
        if keywords:
            rules.append({"keywords": keywords, "label": str(rule.get("label") or "Lien affilié").strip(),
                          "url": rule["url"].strip()})
    showcase = data.get("default_showcase")
    return {"default_showcase": showcase.strip() if _valid_url(showcase) else None,
            "rules": rules, "demo": demo}


def _haystack(product: Dict[str, Any]) -> str:
    keywords = product.get("search_keywords") or []
    if isinstance(keywords, str):
        keywords = [keywords]
    parts: Iterable[str] = [str(product.get("product_name") or ""), str(product.get("category") or ""),
                            *(str(k) for k in keywords)]
    return "\n".join(parts).lower()


def _contains(text: str, keyword: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(keyword) + r"(?:s|es)?(?!\w)", text) is not None


def match_affiliate(product: Dict[str, Any],
                    affiliates: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """Lien affilié du produit: {"url", "label", "matched", "demo"} ou None.
    matched = le mot-clé de la règle trouvé, None pour la vitrine par défaut."""
    if affiliates is None:
        affiliates = load_affiliates()
    if not affiliates:
        return None
    text = _haystack(product)
    demo = bool(affiliates.get("demo"))
    for rule in affiliates.get("rules") or []:
        for keyword in rule["keywords"]:
            if _contains(text, keyword.lower()):
                return {"url": rule["url"], "label": rule["label"], "matched": keyword, "demo": demo}
    if affiliates.get("default_showcase"):
        return {"url": affiliates["default_showcase"], "label": "Vitrine", "matched": None, "demo": demo}
    return None


def storefront(affiliate: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Lien vitrine d'une fiche: le lien affilié trouvé dans affiliates.json, sinon
    config.DEFAULT_STOREFRONT_URL (affiliates.json absent: les liens du modèle
    affiliates.example.json ne sont que des exemples, jamais affichés)."""
    if affiliate and not affiliate.get("demo") and _valid_url(affiliate.get("url")):
        return {"url": affiliate["url"], "label": affiliate.get("label") or "Vitrine", "default": False}
    return {"url": config.DEFAULT_STOREFRONT_URL, "label": "Vitrine", "default": True}
