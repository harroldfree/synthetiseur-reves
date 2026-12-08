"""Vues transverses : accueil et pages d'erreur."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render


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
