"""Traitement d'un rêve à l'envoi : transcription (audio), analyse, puis image.

L'appel est direct pour l'instant ; il passera en arrière-plan avec le pipeline.
"""

import logging
import time

from django.conf import settings
from django.core.files.base import ContentFile

from ..models import Dream
from . import images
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
        Le rêve mis à jour (titre, résumé, émotions et prompt d'image).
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
    dream.save()
    return dream


def illustrate_dream(dream: Dream) -> Dream:
    """Génère l'image du rêve et termine son traitement.

    La cascade FLUX.1-schnell → Pollinations → image locale garantit qu'une
    image est toujours produite : cette étape ne fait jamais échouer le rêve.

    Args:
        dream: Rêve analysé (prompt d'image et émotion renseignés).

    Returns:
        Le rêve mis à jour (statut « terminé »).
    """
    dream.status = Dream.Status.IMAGING
    dream.save(update_fields=["status", "updated_at"])
    cfg = settings.DREAMS
    start = time.perf_counter()
    image = images.generate(
        dream.image_prompt,
        dream.emotion,
        seed=dream.pk,
        hf_token=cfg["HF_TOKEN"],
        hf_model=cfg["HF_IMAGE_MODEL"],
        hf_provider=cfg["HF_PROVIDER"],
        use_pollinations=cfg["POLLINATIONS_FALLBACK"],
        timeout=cfg["IMAGE_TIMEOUT"],
        max_size=cfg["IMAGE_SIZE"],
    )
    if dream.image:
        dream.image.delete(save=False)  # nouvelle génération : l'ancienne image est remplacée
    dream.image.save("reve.webp", ContentFile(image.data), save=False)
    dream.image_mime = image.mime
    dream.image_source = image.source
    dream.timings = {**(dream.timings or {}), "image_ms": _elapsed_ms(start)}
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
    analyze_dream(dream)
    return illustrate_dream(dream)
