"""Transcription d'un rêve audio, appelée directement à l'envoi.

L'audio n'est lu qu'en mémoire puis oublié : seuls le texte et la durée sont
enregistrés. Le traitement en arrière-plan arrivera avec le pipeline.
"""

import logging

from django.conf import settings

from ..models import Dream
from .groq import GroqClient
from .http import ApiError, QuotaExceededError

logger = logging.getLogger("dreams.transcription")

QUOTA_MESSAGE = "Le service de transcription est saturé. Réessayez dans quelques minutes."
ERROR_MESSAGE = "La transcription a échoué. Réessayez, ou écrivez votre rêve."


def groq_client() -> GroqClient:
    """Construit le client Groq à partir des réglages.

    Returns:
        Un client configuré.

    Raises:
        ApiError: Si la clé API est absente.
    """
    conf = settings.DREAMS
    return GroqClient(
        conf["GROQ_API_KEY"],
        base_url=conf["GROQ_BASE_URL"],
        stt_model=conf["GROQ_STT_MODEL"],
        llm_model=conf["GROQ_LLM_MODEL"],
        reasoning_effort=conf["GROQ_REASONING_EFFORT"],
        timeout=conf["HTTP_TIMEOUT"],
        max_retries=conf["MAX_RETRIES"],
    )


def transcribe_dream(dream: Dream, audio: bytes, filename: str) -> Dream:
    """Transcrit l'audio d'un rêve et enregistre le résultat.

    En cas de succès, le rêve garde le statut « en attente » (l'analyse viendra
    ensuite). En cas d'échec, il passe en « échec » avec un message lisible.

    Args:
        dream: Rêve à compléter.
        audio: Contenu du fichier audio, gardé uniquement en mémoire.
        filename: Nom du fichier (l'extension aide l'API à reconnaître le format).

    Returns:
        Le rêve mis à jour.
    """
    dream.status = Dream.Status.TRANSCRIBING
    dream.save(update_fields=["status", "updated_at"])
    try:
        result = groq_client().transcribe(audio, filename)
    except QuotaExceededError:
        logger.warning("transcription_quota", extra={"dream_id": dream.pk})
        dream.status, dream.error_message = Dream.Status.FAILED, QUOTA_MESSAGE
    except ApiError as exc:
        logger.error("transcription_failed", extra={"dream_id": dream.pk, "error": str(exc)})
        dream.status, dream.error_message = Dream.Status.FAILED, ERROR_MESSAGE
    else:
        dream.transcript = result.text
        dream.audio_duration = result.duration
        dream.status = Dream.Status.PENDING
    dream.save(
        update_fields=["status", "error_message", "transcript", "audio_duration", "updated_at"]
    )
    return dream
