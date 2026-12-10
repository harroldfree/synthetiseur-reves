"""Tâches Celery : traitement des rêves et maintenance."""

import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.files.storage import default_storage
from django.utils import timezone

from .models import Dream
from .services import pipeline

logger = logging.getLogger("dreams.tasks")


@shared_task(name="dreams.process_dream", acks_late=True)
def process_dream_task(dream_id: int, audio_key: str | None = None, filename: str = "reve.webm"):
    """Traite un rêve dans le worker Celery.

    Args:
        dream_id: Identifiant du rêve.
        audio_key: Clé de l'audio temporaire dans le stockage, ou ``None``.
        filename: Nom du fichier audio.
    """
    pipeline.process_from_storage(dream_id, audio_key, filename)


@shared_task(name="dreams.cleanup_stuck_dreams")
def cleanup_stuck_dreams() -> int:
    """Marque en échec les rêves bloqués et purge les audios temporaires orphelins.

    Un rêve peut rester bloqué si un worker est tué brutalement : l'utilisateur
    doit quand même obtenir une réponse et pouvoir relancer.

    Returns:
        Le nombre de rêves débloqués.
    """
    limit = timezone.now() - timedelta(minutes=settings.DREAMS["STUCK_AFTER_MINUTES"])
    stuck = Dream.objects.filter(
        updated_at__lt=limit,
        status__in=[
            Dream.Status.PENDING,
            Dream.Status.TRANSCRIBING,
            Dream.Status.ANALYZING,
            Dream.Status.IMAGING,
        ],
    )
    count = stuck.update(
        status=Dream.Status.FAILED,
        error_message="Le traitement a été interrompu. Vous pouvez le relancer.",
    )
    try:
        _, files = default_storage.listdir(pipeline.TMP_AUDIO_PREFIX)
        for name in files:
            path = f"{pipeline.TMP_AUDIO_PREFIX}{name}"
            if default_storage.get_modified_time(path) < limit:
                default_storage.delete(path)
    except (FileNotFoundError, NotImplementedError, OSError):
        pass
    if count:
        logger.warning("stuck_dreams_failed", extra={"event": "stuck_dreams", "count": count})
    return count
