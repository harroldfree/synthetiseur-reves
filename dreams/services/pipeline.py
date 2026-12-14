"""Orchestration du traitement d'un rêve : transcription → analyse → image.

Le traitement s'exécute hors de la requête HTTP (worker Celery en production,
pool de threads en mode dégradé) pour que l'utilisateur ait une réponse immédiate.
Chaque étape met à jour le statut en base et publie un événement temps réel.
"""

import logging
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import close_old_connections

from ..models import ApiCall, Dream
from . import events, images
from .analysis import analyze
from .groq import GroqClient, Transcription
from .http import ApiError, CallRecord, QuotaExceededError
from .quota import estimate_cost, paid_apis_allowed

logger = logging.getLogger("dreams.pipeline")

FAKE_TRANSCRIPT = (
    "Je volais au-dessus d'une ville de verre, la lumière était douce et calme. "
    "Soudain le ciel s'est transformé en océan et j'ai nagé parmi des baleines lumineuses."
)

_executor: ThreadPoolExecutor | None = None


def get_executor() -> ThreadPoolExecutor:
    """Retourne le pool de threads partagé (créé à la demande).

    Returns:
        Le pool de threads du processus.
    """
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=settings.DREAMS["PIPELINE_WORKERS"], thread_name_prefix="dream"
        )
    return _executor


def make_recorder(dream_id: int):
    """Construit le callback qui persiste chaque appel API.

    Args:
        dream_id: Rêve auquel rattacher les appels.

    Returns:
        Un callable acceptant un ``CallRecord`` et une durée audio optionnelle.
    """
    audio_seconds: dict[str, float | None] = {"value": None}

    def record(rec: CallRecord) -> None:
        try:
            ApiCall.objects.create(
                provider=rec.provider,
                operation=rec.operation,
                success=rec.success,
                status_code=rec.status_code,
                latency_ms=rec.latency_ms,
                attempts=rec.attempts,
                error=rec.error[:300],
                cost_eur=estimate_cost(rec, audio_seconds["value"]),
                dream_id=dream_id,
            )
        except Exception:  # noqa: BLE001 - le monitoring ne doit jamais casser le pipeline
            logger.exception("api_call_record_failed")

    record.audio_seconds = audio_seconds  # type: ignore[attr-defined]
    return record


def build_groq_client(recorder=None) -> GroqClient | None:
    """Instancie le client Groq si la configuration le permet.

    Args:
        recorder: Callback de monitoring (``None`` : appels non journalisés).

    Returns:
        Le client, ou ``None`` si la clé est absente.
    """
    cfg = settings.DREAMS
    if not cfg["GROQ_API_KEY"]:
        return None
    return GroqClient(
        cfg["GROQ_API_KEY"],
        base_url=cfg["GROQ_BASE_URL"],
        stt_model=cfg["GROQ_STT_MODEL"],
        llm_model=cfg["GROQ_LLM_MODEL"],
        reasoning_effort=cfg["GROQ_REASONING_EFFORT"],
        timeout=cfg["HTTP_TIMEOUT"],
        max_retries=cfg["MAX_RETRIES"],
        recorder=recorder,
    )


TMP_AUDIO_PREFIX = "tmp/audio/"


def notify(dream: Dream) -> None:
    """Publie l'état courant du rêve aux navigateurs abonnés (SSE).

    Args:
        dream: Rêve dont l'état vient de changer.
    """
    events.publish(
        settings.REDIS_URL and f"{settings.REDIS_URL}/2",
        dream.pk,
        events.event_payload(
            dream.status, dream.get_status_display(), dream.progress, dream.error_message
        ),
    )


def _set_status(dream: Dream, status: str) -> None:
    """Met à jour le statut en base et le diffuse en temps réel.

    Args:
        dream: Rêve en cours de traitement.
        status: Nouveau statut.
    """
    dream.status = status
    dream.save(update_fields=["status", "updated_at"])
    notify(dream)


def _elapsed_ms(start: float) -> int:
    """Durée écoulée depuis ``start`` en millisecondes.

    Args:
        start: Horodatage ``time.perf_counter()``.

    Returns:
        La durée en millisecondes.
    """
    return int((time.perf_counter() - start) * 1000)


def process_dream(dream_id: int, audio: bytes | None = None, filename: str = "reve.webm") -> None:
    """Exécute le pipeline complet pour un rêve.

    Ne lève jamais d'exception : toute erreur se traduit par un statut
    ``failed`` et un message compréhensible pour l'utilisateur.

    Args:
        dream_id: Identifiant du rêve.
        audio: Audio brut (``None`` si le rêve a été saisi en texte ou relancé).
        filename: Nom du fichier audio.
    """
    try:
        dream = Dream.objects.get(pk=dream_id)
    except Dream.DoesNotExist:
        logger.warning("dream_missing", extra={"dream_id": dream_id})
        return

    cfg = settings.DREAMS
    fake = cfg["AI_MODE"] == "fake"
    recorder = make_recorder(dream_id)
    groq = None if fake else build_groq_client(recorder)
    timings: dict[str, int] = {}
    dream.error_message = ""

    try:
        if audio is not None:
            _set_status(dream, Dream.Status.TRANSCRIBING)
            start = time.perf_counter()
            if fake:
                result = Transcription(FAKE_TRANSCRIPT, duration=12.0, language="fr")
            elif groq is None:
                raise ApiError("groq", "GROQ_API_KEY manquante : transcription impossible")
            else:
                result = groq.transcribe(audio, filename)
            recorder.audio_seconds["value"] = result.duration
            dream.transcript = result.text
            dream.audio_duration = result.duration
            timings["transcription_ms"] = _elapsed_ms(start)

        _set_status(dream, Dream.Status.ANALYZING)
        start = time.perf_counter()
        analysis = analyze(dream.transcript, groq)
        dream.title = analysis.title
        dream.summary = analysis.summary
        dream.emotion = analysis.emotion
        dream.emotion_scores = analysis.scores
        dream.analysis_source = analysis.source
        dream.image_prompt = analysis.image_prompt
        timings["analysis_ms"] = _elapsed_ms(start)

        _set_status(dream, Dream.Status.IMAGING)
        start = time.perf_counter()
        image = images.generate(
            analysis.image_prompt,
            analysis.emotion,
            seed=dream.pk,
            hf_token="" if fake else cfg["HF_TOKEN"],
            hf_model=cfg["HF_IMAGE_MODEL"],
            hf_provider=cfg["HF_PROVIDER"],
            use_paid=paid_apis_allowed(),
            use_pollinations=cfg["POLLINATIONS_FALLBACK"] and not fake,
            timeout=cfg["IMAGE_TIMEOUT"],
            max_size=cfg["IMAGE_SIZE"],
            recorder=recorder,
        )
        if dream.image:
            dream.image.delete(save=False)  # relance : on remplace l'ancienne image
        dream.image.save("reve.webp", ContentFile(image.data), save=False)
        dream.image_mime = image.mime
        dream.image_source = image.source
        timings["image_ms"] = _elapsed_ms(start)
        dream.status = Dream.Status.DONE
    except QuotaExceededError:
        dream.status = Dream.Status.FAILED
        dream.error_message = (
            "Le service de transcription est momentanément saturé. Réessayez dans une minute "
            "ou saisissez votre rêve au clavier."
        )
    except ApiError as exc:
        dream.status = Dream.Status.FAILED
        dream.error_message = (
            "La transcription a échoué (audio inaudible ou service indisponible). "
            "Vous pouvez réessayer ou saisir votre rêve au clavier."
        )
        logger.warning("pipeline_api_error", extra={"dream_id": dream_id, "error": str(exc)})
    except Exception:  # noqa: BLE001 - l'application doit toujours répondre
        dream.status = Dream.Status.FAILED
        dream.error_message = "Une erreur inattendue est survenue. L'équipe a été notifiée."
        logger.exception("pipeline_crash", extra={"dream_id": dream_id})
    finally:
        dream.timings = {**(dream.timings or {}), **timings}
        dream.save()
        notify(dream)
        logger.info(
            "pipeline_done",
            extra={
                "event": "pipeline_done",
                "dream_id": dream_id,
                "status": dream.status,
                **timings,
            },
        )


def _run_in_thread(dream_id: int, audio: bytes | None, filename: str) -> None:
    """Point d'entrée exécuté dans le pool de threads.

    Args:
        dream_id: Identifiant du rêve.
        audio: Audio brut.
        filename: Nom du fichier audio.
    """
    close_old_connections()
    try:
        process_dream(dream_id, audio, filename)
    finally:
        close_old_connections()


def store_temp_audio(audio: bytes, filename: str) -> str:
    """Dépose l'audio dans le stockage objet le temps du traitement.

    Le message Celery ne transporte ainsi qu'une clé, pas des mégaoctets.
    Le fichier est supprimé dès la fin du traitement.

    Args:
        audio: Contenu audio.
        filename: Nom d'origine (pour l'extension).

    Returns:
        La clé du fichier temporaire.
    """
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else "webm"
    return default_storage.save(
        f"{TMP_AUDIO_PREFIX}{uuid.uuid4().hex}.{extension}", ContentFile(audio)
    )


def process_from_storage(dream_id: int, audio_key: str | None, filename: str) -> None:
    """Traite un rêve dont l'audio a été déposé dans le stockage.

    Args:
        dream_id: Identifiant du rêve.
        audio_key: Clé du fichier audio temporaire (``None`` pour un texte).
        filename: Nom du fichier audio.
    """
    audio = None
    try:
        if audio_key:
            with default_storage.open(audio_key, "rb") as handle:
                audio = handle.read()
        process_dream(dream_id, audio, filename)
    finally:
        if audio_key:
            try:
                default_storage.delete(audio_key)
            except Exception:  # noqa: BLE001 - nettoyé plus tard par la tâche périodique
                logger.warning("temp_audio_delete_failed", extra={"key": audio_key})


def submit(dream: Dream, audio: bytes | None = None, filename: str = "reve.webm") -> None:
    """Lance le traitement d'un rêve selon le mode configuré.

    Args:
        dream: Rêve à traiter (déjà enregistré).
        audio: Audio brut éventuel.
        filename: Nom du fichier audio.
    """
    mode = settings.DREAMS["PIPELINE_MODE"]
    if mode == "sync":
        process_dream(dream.pk, audio, filename)
    elif mode == "celery":
        from ..tasks import process_dream_task

        key = store_temp_audio(audio, filename) if audio is not None else None
        process_dream_task.delay(dream.pk, key, filename)
    else:
        get_executor().submit(_run_in_thread, dream.pk, audio, filename)
