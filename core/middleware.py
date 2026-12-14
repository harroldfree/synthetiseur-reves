"""Middleware d'observabilité : identifiant de requête, latence, logs.

Compatible synchrone et asynchrone : sous ASGI, il n'oblige pas Django à
basculer les vues asynchrones (flux temps réel) dans un thread.
"""

import logging
import re
import time
import uuid

from asgiref.sync import iscoroutinefunction, markcoroutinefunction

from .logging import request_id_var

logger = logging.getLogger("core.requests")
_SAFE_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
_QUIET_PATHS = {"/healthz", "/metrics"}


class RequestLogMiddleware:
    """Trace chaque requête HTTP avec sa durée et son statut.

    Ajoute les en-têtes ``X-Request-ID`` et ``Server-Timing`` à la réponse,
    pratiques pour diagnostiquer la latence depuis le navigateur.
    """

    sync_capable = True
    async_capable = True

    def __init__(self, get_response):
        """Initialise le middleware.

        Args:
            get_response: Callable suivant dans la chaîne Django.
        """
        self.get_response = get_response
        self.is_async = iscoroutinefunction(get_response)
        if self.is_async:
            markcoroutinefunction(self)

    @staticmethod
    def _request_id(request) -> str:
        """Réutilise l'identifiant fourni s'il est sûr, sinon en génère un.

        Args:
            request: Requête HTTP.

        Returns:
            L'identifiant de requête.
        """
        incoming = request.headers.get("X-Request-ID", "")
        # On n'accepte qu'un identifiant court et alphanumérique (évite l'injection dans les logs).
        return incoming if _SAFE_ID.fullmatch(incoming) else uuid.uuid4().hex[:12]

    @staticmethod
    def _finish(request, response, request_id: str, start: float):
        """Ajoute les en-têtes de traçage et journalise la requête.

        Args:
            request: Requête HTTP.
            response: Réponse HTTP.
            request_id: Identifiant de requête.
            start: Horodatage de début (``perf_counter``).

        Returns:
            La réponse enrichie.
        """
        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        response["X-Request-ID"] = request_id
        response["Server-Timing"] = f"app;dur={duration_ms}"
        if request.path not in _QUIET_PATHS:
            logger.info(
                "http_request",
                extra={
                    "event": "http_request",
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": duration_ms,
                },
            )
        return response

    def __call__(self, request):
        """Traite la requête (mode synchrone).

        Args:
            request: Requête HTTP entrante.

        Returns:
            La réponse HTTP enrichie des en-têtes de traçage.
        """
        if self.is_async:
            return self.__acall__(request)
        request_id = self._request_id(request)
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        try:
            response = self.get_response(request)
        finally:
            request_id_var.reset(token)
        return self._finish(request, response, request_id, start)

    async def __acall__(self, request):
        """Traite la requête (mode asynchrone, ASGI).

        Args:
            request: Requête HTTP entrante.

        Returns:
            La réponse HTTP enrichie des en-têtes de traçage.
        """
        request_id = self._request_id(request)
        token = request_id_var.set(request_id)
        start = time.perf_counter()
        try:
            response = await self.get_response(request)
        finally:
            request_id_var.reset(token)
        return self._finish(request, response, request_id, start)
