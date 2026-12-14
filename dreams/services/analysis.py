"""Analyse d'un rêve : titre, résumé, émotions et prompt d'image.

Stratégie en cascade, pour que l'application réponde toujours :

1. LLM Groq (JSON structuré, comprend le français et le contexte) ;
2. classifieur lexical local (aucune dépendance réseau).
"""

import logging
from dataclasses import dataclass, field

from ..emotions import EMOTIONS, dominant, lexicon_scores, normalize_emotion, normalize_scores
from .http import ApiError

logger = logging.getLogger("dreams.analysis")

MAX_INPUT_CHARS = 4000

SYSTEM_PROMPT = (
    "Tu es un analyste de rêves bienveillant. On te donne le récit d'un rêve en français. "
    "Réponds UNIQUEMENT avec un objet JSON contenant les clés : "
    '"title" (titre poétique de 3 à 7 mots, en français), '
    '"summary" (résumé neutre en 1 ou 2 phrases, en français), '
    '"emotions" (objet dont les clés sont parmi '
    + ", ".join(code for code in EMOTIONS if code != "neutre")
    + " et les valeurs des scores entre 0 et 1 dont la somme vaut 1), "
    '"image_prompt" (description visuelle en ANGLAIS, 40 à 70 mots, style onirique, '
    "lumière et couleurs précises, sans texte dans l'image, sans personne réelle). "
    "N'invente pas d'événements absents du récit."
)


@dataclass
class DreamAnalysis:
    """Résultat de l'analyse.

    Attributes:
        title: Titre court.
        summary: Résumé.
        emotion: Émotion dominante (code).
        scores: Scores normalisés par émotion.
        image_prompt: Prompt anglais pour la génération d'image.
        source: Moteur ayant produit l'analyse (``groq`` ou ``lexique``).
    """

    title: str
    summary: str
    emotion: str
    scores: dict[str, float] = field(default_factory=dict)
    image_prompt: str = ""
    source: str = "lexique"


def fallback_title(text: str) -> str:
    """Construit un titre à partir des premiers mots du récit.

    Args:
        text: Récit du rêve.

    Returns:
        Un titre de 6 mots maximum.
    """
    words = text.split()
    if not words:
        return "Rêve sans titre"
    title = " ".join(words[:6]).strip(" ,.;:!?")
    return (title[:1].upper() + title[1:]) + ("…" if len(words) > 6 else "")


def fallback_prompt(text: str, emotion: str) -> str:
    """Construit un prompt d'image générique à partir de l'émotion.

    Args:
        text: Récit du rêve (extrait réutilisé tel quel).
        emotion: Code de l'émotion dominante.

    Returns:
        Un prompt en anglais.
    """
    moods = {
        "joie": "bright warm golden light, joyful atmosphere",
        "serenite": "soft pastel twilight, calm water, peaceful atmosphere",
        "surprise": "iridescent colors, floating impossible objects, sense of wonder",
        "peur": "dark misty corridors, deep shadows, eerie cold light",
        "tristesse": "rainy blue dusk, lonely silhouette, melancholic atmosphere",
        "colere": "stormy red sky, sharp contrasts, intense energy",
        "confusion": "surreal shifting architecture, Escher-like labyrinth, hazy light",
        "neutre": "soft surreal landscape, gentle muted colors",
    }
    excerpt = " ".join(text.split()[:40])
    return (
        f"Dreamlike surreal digital painting, {moods.get(emotion, moods['neutre'])}, "
        f"inspired by this dream: {excerpt}. Highly detailed, cinematic, no text."
    )


def lexicon_analysis(text: str) -> DreamAnalysis:
    """Analyse de secours entièrement locale.

    Args:
        text: Récit du rêve.

    Returns:
        Une analyse basique mais toujours disponible.
    """
    scores = lexicon_scores(text)
    emotion = dominant(scores)
    summary = " ".join(text.split()[:30]) + ("…" if len(text.split()) > 30 else "")
    return DreamAnalysis(
        title=fallback_title(text),
        summary=summary,
        emotion=emotion,
        scores=scores,
        image_prompt=fallback_prompt(text, emotion),
        source="lexique",
    )


def parse_llm_output(data: dict, text: str) -> DreamAnalysis:
    """Valide et normalise la sortie JSON du LLM.

    Les champs manquants ou invalides sont complétés par les valeurs de
    secours plutôt que de faire échouer tout le traitement.

    Args:
        data: Objet JSON renvoyé par le LLM.
        text: Récit original (pour les valeurs de secours).

    Returns:
        L'analyse normalisée.
    """
    raw_scores = data.get("emotions")
    scores = normalize_scores(raw_scores if isinstance(raw_scores, dict) else {})
    if not scores and data.get("emotion"):
        scores = {normalize_emotion(str(data["emotion"])): 1.0}
    if not scores:
        scores = lexicon_scores(text)
    emotion = dominant(scores)
    title = str(data.get("title") or "").strip().strip('"')[:120] or fallback_title(text)
    summary = str(data.get("summary") or "").strip()[:600] or fallback_title(text)
    prompt = str(data.get("image_prompt") or "").strip()[:1000] or fallback_prompt(text, emotion)
    return DreamAnalysis(title, summary, emotion, scores, prompt, source="groq")


def analyze(text: str, groq_client=None) -> DreamAnalysis:
    """Analyse un rêve en privilégiant le LLM et en se repliant sur le lexique.

    Args:
        text: Récit du rêve.
        groq_client: Instance de ``GroqClient`` ou ``None`` (mode dégradé).

    Returns:
        L'analyse du rêve, jamais ``None``.
    """
    text = (text or "").strip()
    if not text:
        return lexicon_analysis("")
    if groq_client is not None:
        try:
            data = groq_client.chat_json(SYSTEM_PROMPT, text[:MAX_INPUT_CHARS])
            return parse_llm_output(data, text)
        except ApiError as exc:
            logger.warning(
                "analysis_fallback : LLM indisponible (%s), classifieur lexical utilisé",
                exc,
                extra={"event": "fallback", "error": str(exc)},
            )
    return lexicon_analysis(text)
