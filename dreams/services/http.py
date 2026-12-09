"""Appels HTTP résilients : timeout, retries avec backoff, traçage.

Toutes les APIs externes passent par ``request_with_retry`` pour garantir un
comportement homogène face aux erreurs réseau, au rate limiting (429) et aux
pannes temporaires (5xx).
"""

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass

import requests

logger = logging.getLogger("dreams.api")

RETRIABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class ApiError(Exception):
    """Erreur d'appel à une API externe.

    Attributes:
        provider: Fournisseur concerné (``groq``, ``huggingface``...).
        status_code: Code HTTP éventuel.
        retriable: Indique si un nouvel essai pourrait réussir.
    """

    def __init__(
        self, provider: str, message: str, status_code: int | None = None, retriable: bool = False
    ):
        """Construit l'erreur.

        Args:
            provider: Fournisseur concerné.
            message: Message lisible.
            status_code: Code HTTP éventuel.
            retriable: ``True`` si l'erreur est temporaire.
        """
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.status_code = status_code
        self.retriable = retriable


class QuotaExceededError(ApiError):
    """Le fournisseur refuse l'appel pour cause de quota ou de crédit épuisé."""


@dataclass
class CallRecord:
    """Trace d'un appel API, transmise au callback de monitoring.

    Attributes:
        provider: Fournisseur.
        operation: Opération (``transcription``, ``analysis``, ``image``...).
        success: Succès final de l'appel.
        status_code: Dernier code HTTP reçu.
        latency_ms: Durée totale en millisecondes (retries compris).
        attempts: Nombre de tentatives.
        error: Message d'erreur éventuel.
    """

    provider: str
    operation: str
    success: bool
    status_code: int | None
    latency_ms: int
    attempts: int
    error: str = ""


CallRecorder = Callable[[CallRecord], None]


def _noop(_: CallRecord) -> None:
    """Callback par défaut qui ignore la trace."""


def _retry_delay(attempt: int, response: requests.Response | None) -> float:
    """Calcule le délai avant le prochain essai (backoff exponentiel + jitter).

    Args:
        attempt: Numéro de la tentative échouée (0 pour la première).
        response: Réponse reçue, pour lire ``Retry-After``.

    Returns:
        Délai en secondes, plafonné à 10 s.
    """
    if response is not None:
        retry_after = response.headers.get("Retry-After")
        if retry_after:
            try:
                return min(float(retry_after), 10.0)
            except ValueError:
                pass
    return min(0.5 * (2**attempt) + random.uniform(0, 0.25), 10.0)


def request_with_retry(
    method: str,
    url: str,
    *,
    provider: str,
    operation: str,
    timeout: float,
    max_retries: int = 2,
    recorder: CallRecorder | None = None,
    sleep: Callable[[float], None] = time.sleep,
    session: requests.Session | None = None,
    **kwargs,
) -> requests.Response:
    """Exécute une requête HTTP avec retries et traçage.

    Args:
        method: Méthode HTTP.
        url: URL cible.
        provider: Nom du fournisseur (pour les logs et le monitoring).
        operation: Nom de l'opération métier.
        timeout: Timeout en secondes pour chaque tentative.
        max_retries: Nombre maximal de nouvelles tentatives.
        recorder: Callback recevant un ``CallRecord`` à la fin.
        sleep: Fonction d'attente (injectable pour les tests).
        session: Session ``requests`` optionnelle.
        **kwargs: Arguments transmis à ``requests.request``.

    Returns:
        La réponse HTTP (statut 2xx).

    Raises:
        QuotaExceededError: Si le fournisseur signale un quota épuisé (402/429 final).
        ApiError: Pour toute autre erreur après épuisement des tentatives.
    """
    record = recorder or _noop
    http = session or requests
    start = time.perf_counter()
    last_status: int | None = None
    last_error = ""
    attempts = 0

    for attempt in range(max_retries + 1):
        attempts = attempt + 1
        response = None
        try:
            response = http.request(method, url, timeout=timeout, **kwargs)
            last_status = response.status_code
            if response.ok:
                latency = int((time.perf_counter() - start) * 1000)
                record(CallRecord(provider, operation, True, last_status, latency, attempts))
                logger.info(
                    "api_call",
                    extra={
                        "event": "api_call",
                        "provider": provider,
                        "operation": operation,
                        "status": last_status,
                        "latency_ms": latency,
                        "attempts": attempts,
                    },
                )
                return response
            last_error = response.text[:300]
            retriable = response.status_code in RETRIABLE_STATUS
        except requests.Timeout:
            last_error, retriable = f"timeout après {timeout}s", True
        except requests.ConnectionError as exc:
            last_error, retriable = f"connexion impossible: {exc}", True

        if not retriable or attempt == max_retries:
            break
        delay = _retry_delay(attempt, response)
        logger.warning(
            "api_retry",
            extra={
                "event": "api_retry",
                "provider": provider,
                "operation": operation,
                "status": last_status,
                "attempt": attempts,
                "delay_s": round(delay, 2),
            },
        )
        sleep(delay)

    latency = int((time.perf_counter() - start) * 1000)
    record(CallRecord(provider, operation, False, last_status, latency, attempts, last_error))
    logger.error(
        "api_error",
        extra={
            "event": "api_error",
            "provider": provider,
            "operation": operation,
            "status": last_status,
            "latency_ms": latency,
            "attempts": attempts,
            "error": last_error,
        },
    )
    if last_status in {402, 429}:
        raise QuotaExceededError(provider, f"quota épuisé ({last_status})", last_status)
    raise ApiError(provider, last_error or "erreur inconnue", last_status, retriable=False)
