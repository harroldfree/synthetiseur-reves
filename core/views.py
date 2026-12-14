"""Vues transverses : accueil, santé, pages d'erreur."""

import logging

from django.db import connection
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render

logger = logging.getLogger(__name__)


def home(request: HttpRequest) -> HttpResponse:
    """Page d'accueil publique, redirige les utilisateurs connectés.

    Args:
        request: Requête HTTP.

    Returns:
        La page d'accueil ou une redirection vers l'historique.
    """
    if request.user.is_authenticated:
        return redirect("dreams:list")
    return render(request, "core/home.html")


def healthz(request: HttpRequest) -> JsonResponse:
    """Sonde de santé utilisée par Render et le monitoring.

    Args:
        request: Requête HTTP.

    Returns:
        ``{"status": "ok"}`` (200) si la base répond, sinon 503.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:  # noqa: BLE001 - la sonde doit toujours répondre
        logger.exception("healthcheck_failed")
        return JsonResponse({"status": "error", "database": "down"}, status=503)
    return JsonResponse({"status": "ok", "database": "up"})


def error_404(request: HttpRequest, exception: Exception) -> HttpResponse:
    """Page 404 personnalisée.

    Args:
        request: Requête HTTP.
        exception: Exception levée par Django.

    Returns:
        La page 404.
    """
    return render(request, "404.html", status=404)


def error_500(request: HttpRequest) -> HttpResponse:
    """Page 500 personnalisée : l'application répond toujours.

    Args:
        request: Requête HTTP.

    Returns:
        La page 500.
    """
    return render(request, "500.html", status=500)
