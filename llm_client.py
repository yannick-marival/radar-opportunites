"""
Client LLM multi-fournisseurs pour le Radar d'Opportunités.
Architecture en cascade : FILTER → QUALIFIER → AUDITOR.

RÈGLES NLPD:
- N'envoie JAMAIS le pseudo de l'auteur aux fournisseurs
- Seulement le texte du post est transmis
"""
import os
import re
import time
from typing import Dict, Any, Optional, List
from dataclasses import dataclass
import requests
from google import genai
from google.genai import types as genai_types
from google.genai import errors as genai_errors
from pydantic import BaseModel, ConfigDict, Field, ValidationError


# Modèles par défaut quand <ROLE>_PROVIDERS est absent ou vide
DEFAULT_PROVIDERS = {
    "FILTER": "groq:openai/gpt-oss-20b",
    "QUALIFIER": "gemini:gemini-2.5-flash",
    "AUDITOR": "groq:qwen/qwen3.6-27b",
}


class Qualification(BaseModel):
    """Schéma de la réponse QUALIFIER. Sert de response_schema Gemini et de
    validation stricte pour tous les fournisseurs (pas de conversion de type:
    un score "7" en chaîne est refusé)."""
    model_config = ConfigDict(strict=True)

    is_opportunity: bool
    score: int = Field(ge=1, le=10)
    niche: str = Field(min_length=1)
    monetization_type: str = Field(min_length=1)
    estimated_value: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    suggested_reply: str = Field(min_length=1)
    dm_closing_script: str = Field(min_length=1)


def parse_qualification(content: Optional[str]) -> Optional[Dict[str, Any]]:
    """Valide strictement une réponse QUALIFIER. Retourne None si invalide."""
    if not content:
        return None
    try:
        return Qualification.model_validate_json(content).model_dump()
    except ValidationError as e:
        print(f"  ⚠️ Qualifier: réponse hors schéma ({e.error_count()} erreur(s))")
        return None


def strip_reasoning(content: Optional[str]) -> str:
    """Retire les blocs <think>...</think> des modèles à raisonnement (Qwen3)."""
    return re.sub(r"<think>.*?</think>", "", content or "", flags=re.S).strip()


@dataclass
class LLMResponse:
    """Réponse d'un modèle LLM."""
    content: str
    model: str
    provider: str
    tokens_used: int
    cost_usd: float


@dataclass
class ProviderConfig:
    """Configuration d'un fournisseur LLM."""
    name: str
    api_key: str
    base_url: str
    model: str
    cost_per_1k_tokens: float


class LLMClient:
    """
    Client multi-fournisseurs avec cascade et repli automatique.

    Trois rôles:
    - FILTER: Pré-filtrage rapide (Groq Qwen) - seulement is_opportunity
    - QUALIFIER: Qualification complète (Gemini) - JSON complet
    - AUDITOR: Second avis (DeepSeek) - refait le score
    """

    def __init__(self):
        # Chargement de la configuration depuis .env
        from dotenv import load_dotenv
        load_dotenv()

        # Compteur de coût pour ce passage
        self.total_cost = 0.0
        self.calls_count = {"filter": 0, "qualifier": 0, "auditor": 0}
        self._gemini_clients: Dict[str, Any] = {}

        # Configuration des fournisseurs par rôle
        self.providers = {
            "filter": self._load_provider("FILTER"),
            "qualifier": self._load_provider("QUALIFIER"),
            "auditor": self._load_provider("AUDITOR")
        }

        # Plafond de coût par passage (sécurité)
        self.max_cost_per_run = float(os.getenv("MAX_COST_PER_RUN") or "1.0")

    def _load_provider(self, role: str) -> List[ProviderConfig]:
        """Charge la configuration d'un rôle (avec fallbacks)."""
        # Format: FILTER_PROVIDERS=groq:openai/gpt-oss-20b,deepseek:deepseek-chat
        # Variable absente ou vide => DEFAULT_PROVIDERS (en CI, une variable
        # vide ne doit pas désactiver un rôle silencieusement)
        default = DEFAULT_PROVIDERS.get(role, "")
        if role == "QUALIFIER" and os.getenv("GEMINI_MODEL"):
            default = f"gemini:{os.getenv('GEMINI_MODEL')}"
        providers_str = os.getenv(f"{role}_PROVIDERS") or default
        providers = []

        for provider_def in providers_str.split(","):
            if not provider_def.strip():
                continue

            try:
                provider_name, model_name = provider_def.strip().split(":", 1)

                if provider_name == "groq":
                    providers.append(ProviderConfig(
                        name="groq",
                        api_key=os.getenv("GROQ_API_KEY", ""),
                        base_url="https://api.groq.com/openai/v1",
                        model=model_name,
                        cost_per_1k_tokens=0.0  # Groq gratuit
                    ))

                elif provider_name == "deepseek":
                    providers.append(ProviderConfig(
                        name="deepseek",
                        api_key=os.getenv("DEEPSEEK_API_KEY", ""),
                        base_url="https://api.deepseek.com/v1",
                        model=model_name,
                        cost_per_1k_tokens=0.00014  # $0.14/1M tokens = $0.00014/1k
                    ))

                elif provider_name == "gemini":
                    providers.append(ProviderConfig(
                        name="gemini",
                        api_key=os.getenv("GEMINI_API_KEY", ""),
                        base_url="",  # Utilise SDK Google
                        model=model_name,
                        cost_per_1k_tokens=0.0  # Gemini gratuit (palier gratuit)
                    ))

            except ValueError:
                print(f"⚠️ Configuration invalide pour {role}: {provider_def}")
                continue

        return providers

    def _call_openai_compatible(
        self,
        provider: ProviderConfig,
        messages: List[Dict[str, str]],
        response_format: Optional[Dict] = None,
        max_retries: int = 2
    ) -> Optional[LLMResponse]:
        """Appel à un fournisseur compatible OpenAI (Groq, DeepSeek)."""
        if not provider.api_key:
            return None

        headers = {
            "Authorization": f"Bearer {provider.api_key}",
            "Content-Type": "application/json"
        }

        payload = {
            "model": provider.model,
            "messages": messages,
            "temperature": 0.3
        }

        if response_format:
            payload["response_format"] = response_format

        for attempt in range(max_retries):
            try:
                response = requests.post(
                    f"{provider.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                    timeout=30
                )

                if response.status_code == 429:
                    # Rate limit: attendre et réessayer
                    wait_time = min(2 ** attempt * 2, 30)
                    print(f"  ⚠️ {provider.name} rate limit, attente {wait_time}s...")
                    time.sleep(wait_time)
                    continue

                response.raise_for_status()
                data = response.json()

                content = strip_reasoning(data["choices"][0]["message"].get("content"))
                tokens = data.get("usage", {}).get("total_tokens", 0)
                cost = (tokens / 1000) * provider.cost_per_1k_tokens

                self.total_cost += cost

                return LLMResponse(
                    content=content,
                    model=provider.model,
                    provider=provider.name,
                    tokens_used=tokens,
                    cost_usd=cost
                )

            except requests.exceptions.RequestException as e:
                if attempt < max_retries - 1:
                    print(f"  ⚠️ {provider.name} erreur, retry {attempt + 2}/{max_retries}")
                    time.sleep(2)
                else:
                    print(f"  ❌ {provider.name} échec après {max_retries} tentatives: {str(e)[:80]}")
                    return None

        return None

    def _get_gemini_client(self, api_key: str):
        """Un client google-genai par clé, créé à la demande."""
        if api_key not in self._gemini_clients:
            self._gemini_clients[api_key] = genai.Client(api_key=api_key)
        return self._gemini_clients[api_key]

    def _call_gemini(
        self,
        provider: ProviderConfig,
        system_prompt: str,
        user_prompt: str,
        response_schema: Optional[Any] = None,
        max_retries: int = 2
    ) -> Optional[LLMResponse]:
        """Appel à Gemini via le SDK google-genai (avec response_schema si fourni)."""
        if not provider.api_key:
            return None

        try:
            client = self._get_gemini_client(provider.api_key)
            gen_config = genai_types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.3,
                response_mime_type="application/json" if response_schema is not None else None,
                response_schema=response_schema,
            )
        except Exception as e:
            print(f"  ❌ Gemini configuration échec: {str(e)[:80]}")
            return None

        for attempt in range(max_retries):
            try:
                response = client.models.generate_content(
                    model=provider.model,
                    contents=user_prompt,
                    config=gen_config,
                )
                text = response.text or ""

                usage = response.usage_metadata
                tokens = (usage.total_token_count if usage and usage.total_token_count
                          else len(system_prompt + user_prompt + text) // 4)
                cost = (tokens / 1000) * provider.cost_per_1k_tokens
                self.total_cost += cost

                return LLMResponse(
                    content=text,
                    model=provider.model,
                    provider=provider.name,
                    tokens_used=tokens,
                    cost_usd=cost
                )

            except genai_errors.APIError as e:
                if e.code == 429 and attempt < max_retries - 1:
                    wait_time = min(2 ** attempt * 10, 60)
                    print(f"  ⚠️ Gemini quota dépassé, attente {wait_time}s...")
                    time.sleep(wait_time)
                    continue
                if attempt < max_retries - 1 and (e.code or 0) >= 500:
                    print(f"  ⚠️ Gemini erreur {e.code}, retry {attempt + 2}/{max_retries}")
                    time.sleep(2)
                    continue
                print(f"  ❌ Gemini échec ({e.code}): {str(e.message or '')[:80]}")
                return None
            except Exception as e:
                if attempt < max_retries - 1:
                    print(f"  ⚠️ Gemini erreur, retry {attempt + 2}/{max_retries}")
                    time.sleep(2)
                    continue
                print(f"  ❌ Gemini échec: {str(e)[:80]}")
                return None

        return None

    def filter(self, post_text: str) -> Optional[bool]:
        """
        FILTER: Pré-filtrage rapide.
        Retourne True si opportunité, False si rejet, None si erreur (fail closed).
        """
        if self.total_cost >= self.max_cost_per_run:
            print(f"  ❌ Plafond de coût atteint ({self.max_cost_per_run}$), filter rejeté")
            # FAIL CLOSED: plafond atteint = on rejette pour retraiter plus tard
            return None

        providers = self.providers.get("filter", [])
        if not providers:
            # Pas de filter configuré = on passe directement au QUALIFIER
            # (pas d'erreur, juste pas de pré-filtrage)
            return True

        self.calls_count["filter"] += 1

        prompt = f"""Est-ce que ce post représente une opportunité commerciale réelle (quelqu'un cherche un prestataire ou un outil) ?

POST:
{post_text}

Réponds UNIQUEMENT par 'oui' ou 'non'."""

        messages = [
            {"role": "system", "content": "Tu es un expert en détection d'opportunités B2B. Réponds uniquement par 'oui' ou 'non'."},
            {"role": "user", "content": prompt}
        ]

        for provider in providers:
            response = self._call_openai_compatible(provider, messages)

            if response:
                answer = response.content.strip().lower().lstrip("*\"' ")
                is_opportunity = answer.startswith(("oui", "yes"))
                print(f"  🔍 Filter ({provider.name}/{provider.model}): {'✅ Opportunité' if is_opportunity else '❌ Rejeté'}")
                return is_opportunity

        # Tous les providers ont échoué, FAIL CLOSED
        print(f"  ❌ Filter échec sur tous les providers, post rejeté")
        return None

    def qualify(self, post_text: str, platform: str, niche: str) -> Optional[Dict[str, Any]]:
        """
        QUALIFIER: Qualification complète.
        Retourne un dict avec is_opportunity, score, summary, etc.
        """
        if self.total_cost >= self.max_cost_per_run:
            print(f"  ⚠️ Plafond de coût atteint ({self.max_cost_per_run}$), qualify ignoré")
            return None

        providers = self.providers.get("qualifier", [])
        if not providers:
            print(f"  ⚠️ Aucun provider QUALIFIER configuré")
            return None

        self.calls_count["qualifier"] += 1

        # Prompt système détaillé avec critères stricts
        system_prompt = """Tu es un expert en détection d'opportunités commerciales B2B et affiliation SaaS.

CRITÈRES D'ÉLIMINATION STRICTS (rejeter impitoyablement):
- Autopromotion ("Je propose mes services...", "Mon agence...")
- Posts vagues sans besoin précis ("Quelqu'un connaît un bon...?")
- Blagues, mèmes, discussions générales
- Questions de curiosité ("Comment fonctionne...?")
- Spam et liens d'affiliation déjà présents
- Offres d'emploi classiques (CDI, stage)
- Posts de plus de 7 jours (sauf mention d'urgence)

CE QUI EST UNE VRAIE OPPORTUNITÉ:
1. Recherche active d'un prestataire ou outil ("Looking for...", "Need...")
2. Problème urgent exprimé ("Help!", "ASAP", mention de deadline)
3. Budget mentionné ou contexte B2B clair
4. Volume de travail indiqué (nombre de vidéos, fréquence, etc.)
5. Description précise du besoin technique

TYPES DE MONÉTISATION:
1. "Prestation / Drop-servicing" : Le poster cherche un prestataire pour faire le travail
   - Montage vidéo, design, développement web, copywriting, etc.
   - Tu peux proposer tes services ou sous-traiter

2. "Affiliation SaaS" : Le poster a un problème résolvable par un outil SaaS
   - Automation, productivité, analytics, etc.
   - Tu peux recommander un outil en affiliation

SCORING (1-10):
- 10: Budget clair (>500$), urgence mentionnée, brief détaillé, volume régulier
- 8-9: Budget estimable, besoin précis, contexte B2B évident
- 6-7: Besoin réel mais flou sur budget, peut nécessiter qualification
- 4-5: Besoin vague, pas de signal fort
- 1-3: Pas une opportunité (autopromo, blague, trop vague)

ESTIMATION DE VALEUR:
- Montage vidéo: 50-200$/vidéo ou 500-2000$/mois pour volume
- Design (logo, UI/UX): 300-1500$ selon complexité
- Développement web: 1000-5000$ selon scope
- Copywriting: 100-500$/page ou post
- Affiliation SaaS: commission 20-40% sur vente, valeur vie client 50-500$

RÉPONSE JSON OBLIGATOIRE:
{
  "is_opportunity": true/false,
  "score": 1-10,
  "niche": "nom de la niche détectée",
  "monetization_type": "Prestation / Drop-servicing" ou "Affiliation SaaS",
  "estimated_value": "fourchette réaliste en $ ou mention 'Non estimable'",
  "summary": "résumé en 1 phrase en français, factuels (pas de 'excellente opportunité')",
  "suggested_reply": "réponse publique courte dans la langue d'origine du post, professionnelle, SANS lien, offre d'aide crédible",
  "dm_closing_script": "script de DM en français pour closer, personnalisé au besoin détecté, demande budget"
}

IMPORTANT:
- summary: toujours en français, 1 phrase, style neutre et factuel
- suggested_reply: dans la langue d'origine (anglais si post en anglais), courte (2-3 lignes max), crédible
- dm_closing_script: en français, personnalisé, mentionne le problème spécifique, demande le budget"""

        user_prompt = f"""POST À ANALYSER:
Plateforme: {platform}
Niche suspectée: {niche}
Texte: {post_text}

Analyse ce post et détermine s'il représente une vraie opportunité commerciale."""

        for provider in providers:
            # Validation stricte: une réponse hors schéma a droit à UN seul
            # nouvel essai, puis on passe au fournisseur suivant.
            for attempt in (1, 2):
                if provider.name == "gemini":
                    response = self._call_gemini(
                        provider, system_prompt, user_prompt,
                        response_schema=Qualification
                    )
                else:
                    messages = [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt}
                    ]
                    response = self._call_openai_compatible(
                        provider,
                        messages,
                        response_format={"type": "json_object"}
                    )

                if not response:
                    break  # échec réseau/API: fournisseur suivant

                result = parse_qualification(response.content)
                if result is not None:
                    print(f"  🤖 Qualifier ({provider.name}/{provider.model}): Score {result['score']}/10")
                    return result

                if attempt == 1:
                    print(f"  ⚠️ Qualifier ({provider.name}): réponse invalide, nouvel essai unique...")

        print(f"  ❌ Qualifier échec sur tous les providers")
        return None

    def audit(self, post_text: str, platform: str, niche: str, qualifier_score: int) -> Optional[Dict[str, Any]]:
        """
        AUDITOR: Second avis d'une famille différente.
        Refait le score. Retourne {"audit_score": int, "confidence": "high"/"low"}.
        """
        if self.total_cost >= self.max_cost_per_run:
            print(f"  ⚠️ Plafond de coût atteint, audit ignoré")
            return {"audit_score": qualifier_score, "confidence": "unknown"}

        providers = self.providers.get("auditor", [])
        if not providers:
            # Pas d'auditor configuré
            return {"audit_score": qualifier_score, "confidence": "unknown"}

        self.calls_count["auditor"] += 1

        prompt = f"""Note cette opportunité commerciale de 1 à 10 (10 = excellent, budget clair, urgence réelle).

POST:
Plateforme: {platform}
Niche: {niche}
Texte: {post_text}

Réponds uniquement par un nombre de 1 à 10."""

        messages = [
            {"role": "system", "content": "Tu es un expert en évaluation d'opportunités commerciales. Réponds uniquement par un nombre de 1 à 10."},
            {"role": "user", "content": prompt}
        ]

        for provider in providers:
            response = self._call_openai_compatible(provider, messages)

            if response:
                try:
                    match = re.search(r"\b(10|[1-9])\b", response.content)
                    if not match:
                        raise ValueError(response.content[:40])
                    audit_score = int(match.group(1))

                    # Calcul de la confiance
                    score_diff = abs(audit_score - qualifier_score)
                    confidence = "high" if score_diff <= 1 else "low"

                    print(f"  👁️ Auditor ({provider.name}/{provider.model}): {audit_score}/10 (confiance: {confidence})")

                    return {
                        "audit_score": audit_score,
                        "confidence": confidence,
                        "auditor_model": f"{provider.name}/{provider.model}"
                    }

                except ValueError:
                    print(f"  ⚠️ Auditor réponse invalide, provider suivant...")
                    continue

        print(f"  ⚠️ Auditor échec, pas de second avis")
        return {"audit_score": qualifier_score, "confidence": "unknown"}

    def get_stats(self) -> Dict[str, Any]:
        """Retourne les statistiques du passage."""
        return {
            "total_cost_usd": round(self.total_cost, 4),
            "calls": self.calls_count,
            "max_cost_per_run": self.max_cost_per_run
        }


if __name__ == "__main__":
    # Test du client
    print("Test du client LLM multi-fournisseurs...")

    client = LLMClient()

    test_post = """Looking for a video editor who can handle 20 TikTok videos per week for my brand.
Budget is $800/month. Need someone who understands trending formats and can work fast.
DM me with your portfolio!"""

    # Test FILTER
    print("\n1. Test FILTER:")
    is_opp = client.filter(test_post)
    print(f"Résultat: {is_opp}")

    # Test QUALIFIER
    if is_opp:
        print("\n2. Test QUALIFIER:")
        result = client.qualify(test_post, "TikTok", "Montage Vidéo / UGC")
        if result:
            print(f"Score: {result.get('score')}/10")

            # Test AUDITOR
            if result.get("score", 0) >= 7:
                print("\n3. Test AUDITOR:")
                audit = client.audit(test_post, "TikTok", "Montage Vidéo / UGC", result["score"])
                print(f"Audit: {audit}")

    # Stats
    print("\n4. Statistiques:")
    print(client.get_stats())
