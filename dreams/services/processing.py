"""Traitement d'un rêve à l'envoi : transcription (audio) puis analyse.

L'appel est direct pour l'instant ; il passera en arrière-plan avec le pipeline.
"""

import logging
import time

from ..models import Dream
from .analysis import analyze
from .http import ApiError
from .transcription import groq_client, transcribe_dream

logger = logging.getLogger("dreams.processing")


def _elapsed_ms(start: float) -> int:
    """Millisecondes écoulées depuis ``start``.

    Args:
        start: Valeur de ``time.perf_counter()`` au départ.

    Returns:
        La durée en millisecondes.
    """
    return int((time.perf_counter() - start) * 1000)


def analyze_dream(dream: Dream) -> Dream:
    """Analyse le récit d'un rêve : titre, résumé, émotions, prompt d'image.

    Le LLM est utilisé s'il est disponible ; sinon le classifieur lexical
    prend le relais, l'analyse ne fait donc jamais échouer le rêve.

    Args:
        dream: Rêve dont la transcription est disponible.

    Returns:
        Le rêve mis à jour (statut « terminé »).
    """
    dream.status = Dream.Status.ANALYZING
    dream.save(update_fields=["status", "updated_at"])
    start = time.perf_counter()
    try:
        client = groq_client()
    except ApiError:
        logger.warning("analysis_without_llm", extra={"dream_id": dream.pk})
        client = None
    result = analyze(dream.transcript, client)
    dream.title = result.title
    dream.summary = result.summary
    dream.emotion = result.emotion
    dream.emotion_scores = result.scores
    dream.analysis_source = result.source
    dream.image_prompt = result.image_prompt
    dream.timings = {**(dream.timings or {}), "analysis_ms": _elapsed_ms(start)}
    dream.status = Dream.Status.DONE
    dream.save()
    return dream


def process_dream(dream: Dream, audio: bytes | None = None, filename: str = "") -> Dream:
    """Traite un rêve qui vient d'être envoyé.

    Args:
        dream: Rêve créé (texte déjà renseigné pour une saisie écrite).
        audio: Contenu audio à transcrire, ou ``None`` pour un rêve écrit.
        filename: Nom du fichier audio.

    Returns:
        Le rêve mis à jour (terminé, ou en échec si la transcription a échoué).
    """
    if audio is not None:
        start = time.perf_counter()
        transcribe_dream(dream, audio, filename)
        if dream.status == Dream.Status.FAILED:
            return dream
        dream.timings = {**(dream.timings or {}), "transcription_ms": _elapsed_ms(start)}
    return analyze_dream(dream)
