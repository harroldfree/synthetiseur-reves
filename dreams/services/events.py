"""Diffusion temps réel de l'avancement d'un rêve (Redis pub/sub → SSE).

Le worker publie un événement à chaque étape ; la vue SSE de l'utilisateur
y est abonnée et le relaie instantanément au navigateur.
Sans Redis, la publication est ignorée et l'interface se replie sur le polling.
"""

import json
import logging

logger = logging.getLogger("dreams.events")

FINAL_STATUSES = {"done", "failed"}
_client = None


def channel_name(dream_id: int) -> str:
    """Nom du canal Redis d'un rêve.

    Args:
        dream_id: Identifiant du rêve.

    Returns:
        Le nom du canal.
    """
    return f"reves:dream:{dream_id}"


def event_payload(status: str, label: str, progress: int, error: str = "") -> dict:
    """Construit l'événement envoyé au navigateur.

    Args:
        status: Code du statut.
        label: Libellé lisible.
        progress: Avancement en pourcentage.
        error: Message d'erreur éventuel.

    Returns:
        Le dictionnaire de l'événement.
    """
    return {
        "status": status,
        "label": label,
        "progress": progress,
        "error": error,
        "final": status in FINAL_STATUSES,
    }


def get_client(url: str):
    """Retourne un client Redis synchrone partagé.

    Args:
        url: URL de la base Redis des événements.

    Returns:
        Le client Redis.
    """
    global _client
    if _client is None:
        import redis  # import paresseux : Redis est optionnel

        _client = redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
    return _client


def publish(url: str, dream_id: int, payload: dict) -> bool:
    """Publie un événement d'avancement ; ne lève jamais d'exception.

    Args:
        url: URL Redis (vide : publication ignorée).
        dream_id: Identifiant du rêve.
        payload: Événement à publier.

    Returns:
        ``True`` si l'événement a été publié.
    """
    if not url:
        return False
    try:
        get_client(url).publish(channel_name(dream_id), json.dumps(payload, ensure_ascii=False))
        return True
    except Exception:  # noqa: BLE001 - le temps réel est un confort, pas une dépendance
        logger.warning("event_publish_failed", extra={"dream_id": dream_id}, exc_info=True)
        return False


def format_sse(payload: dict | None = None, comment: str = "") -> str:
    """Formate un message Server-Sent Events.

    Args:
        payload: Données à envoyer (sérialisées en JSON).
        comment: Commentaire SSE (keep-alive) si pas de données.

    Returns:
        Le message SSE terminé par une ligne vide.
    """
    if payload is None:
        return f": {comment}\n\n"
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def stream_events(
    url: str,
    dream_id: int,
    initial: dict,
    *,
    heartbeat: float = 15.0,
    max_seconds: float = 300.0,
    redis_module=None,
):
    """Générateur asynchrone d'événements SSE pour un rêve.

    L'abonnement Redis est ouvert **avant** l'envoi de l'état initial (lu en base
    par l'appelant) pour ne manquer aucun événement publié entre-temps.

    Args:
        url: URL Redis des événements.
        dream_id: Identifiant du rêve.
        initial: État courant à envoyer immédiatement.
        heartbeat: Intervalle des messages keep-alive, en secondes.
        max_seconds: Durée maximale du flux (le navigateur se reconnecte).
        redis_module: Module ``redis.asyncio`` injectable (tests).

    Yields:
        Des messages SSE (chaînes).
    """
    import time

    yield "retry: 3000\n\n"
    if initial.get("final") or not url:
        yield format_sse(initial)
        return
    if redis_module is None:
        import redis.asyncio as redis_module  # noqa: PLC0415

    client = redis_module.Redis.from_url(url)
    pubsub = client.pubsub()
    await pubsub.subscribe(channel_name(dream_id))
    try:
        yield format_sse(initial)
        deadline = time.monotonic() + max_seconds
        while time.monotonic() < deadline:
            message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=heartbeat)
            if message is None:
                yield format_sse(comment="keep-alive")
                continue
            data = message.get("data")
            text = data.decode() if isinstance(data, bytes) else str(data)
            yield f"data: {text}\n\n"
            try:
                if json.loads(text).get("final"):
                    break
            except ValueError:
                continue
    finally:
        await pubsub.unsubscribe(channel_name(dream_id))
        await pubsub.aclose()
        await client.aclose()
