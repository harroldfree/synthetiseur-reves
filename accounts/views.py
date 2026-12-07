"""Vues d'inscription."""

from django.contrib import messages
from django.contrib.auth import login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from .forms import SignUpForm


def signup(request: HttpRequest) -> HttpResponse:
    """Crée un compte puis connecte directement l'utilisateur.

    Args:
        request: Requête HTTP.

    Returns:
        Le formulaire, ou une redirection vers l'accueil.
    """
    if request.user.is_authenticated:
        return redirect("core:home")
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, "Bienvenue ! Votre compte est créé.")
        return redirect("core:home")
    return render(request, "accounts/signup.html", {"form": form})
