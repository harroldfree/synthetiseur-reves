"""Vues de connexion, d'inscription et d'activation de compte."""

import math

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode

from . import throttle
from .emails import send_activation_email
from .forms import LoginForm, ResendActivationForm, SignUpForm
from .tokens import activation_token

PENDING_EMAIL_KEY = "activation_email"


def lock_message(seconds: int) -> str:
    """Message affiché pendant un blocage.

    Args:
        seconds: Durée restante du blocage.

    Returns:
        Le message, avec la durée arrondie à la minute supérieure.
    """
    minutes = max(1, math.ceil(seconds / 60))
    unit = "minute" if minutes == 1 else "minutes"
    return f"Trop de tentatives de connexion. Par sécurité, réessayez dans {minutes} {unit}."


class ThrottledLoginView(LoginView):
    """Connexion avec limitation des tentatives (voir ``accounts.throttle``)."""

    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def post(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """Refuse la tentative sans vérifier le mot de passe si l'accès est bloqué.

        Args:
            request: Requête HTTP.
            *args: Arguments positionnels de la vue.
            **kwargs: Arguments nommés de la vue.

        Returns:
            La page de connexion avec le message de blocage (429), ou le
            traitement normal de la connexion.
        """
        username = request.POST.get("username", "")
        remaining = throttle.lock_remaining_seconds(username, throttle.client_ip(request))
        if remaining:
            form = self.get_form_class()(request, initial={"username": username})
            context = self.get_context_data(form=form, locked_message=lock_message(remaining))
            return self.render_to_response(context, status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form) -> HttpResponse:
        """Compte l'échec avant d'afficher l'erreur.

        Args:
            form: Formulaire de connexion invalide.

        Returns:
            La page de connexion avec les erreurs.
        """
        throttle.register_failure(
            self.request.POST.get("username", ""), throttle.client_ip(self.request)
        )
        return super().form_invalid(form)

    def form_valid(self, form) -> HttpResponse:
        """Remet le compteur du compte à zéro puis connecte l'utilisateur.

        Args:
            form: Formulaire de connexion valide.

        Returns:
            La redirection après connexion.
        """
        throttle.reset(form.get_user().get_username())
        return super().form_valid(form)


def signup(request: HttpRequest) -> HttpResponse:
    """Crée un compte inactif et envoie le lien d'activation.

    Args:
        request: Requête HTTP.

    Returns:
        Le formulaire, ou une redirection vers la page « e-mail envoyé ».
    """
    if request.user.is_authenticated:
        return redirect("dreams:list")
    form = SignUpForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.is_active = False
        try:
            with transaction.atomic():
                user.save()
        except IntegrityError:
            # Deux inscriptions simultanées : le formulaire n'a pas pu voir le doublon,
            # la contrainte unique de la base l'a refusé. On répond par un message clair.
            if User.objects.filter(email__iexact=user.email).exists():
                form.add_error("email", "Cette adresse e-mail est déjà utilisée.")
            else:
                form.add_error("username", "Ce nom d'utilisateur est déjà pris.")
            return render(request, "accounts/signup.html", {"form": form})
        if not send_activation_email(request, user):
            messages.warning(
                request,
                "Votre compte est créé, mais l'e-mail d'activation n'a pas pu être envoyé. "
                "Demandez-en un nouveau ci-dessous.",
            )
        request.session[PENDING_EMAIL_KEY] = user.email
        return redirect("accounts:activation_sent")
    return render(request, "accounts/signup.html", {"form": form})


def activation_sent(request: HttpRequest) -> HttpResponse:
    """Indique qu'un e-mail d'activation a été envoyé.

    Args:
        request: Requête HTTP.

    Returns:
        La page de confirmation.
    """
    return render(
        request,
        "accounts/activation_sent.html",
        {"email": request.session.get(PENDING_EMAIL_KEY, "")},
    )


def activate(request: HttpRequest, uidb64: str, token: str) -> HttpResponse:
    """Active le compte à partir du lien reçu par e-mail, puis connecte l'utilisateur.

    Args:
        request: Requête HTTP.
        uidb64: Identifiant de l'utilisateur encodé en base 64.
        token: Jeton d'activation.

    Returns:
        Une redirection vers « Nouveau rêve », ou la page « lien invalide » (400).
    """
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None
    if user is None or user.is_active or not activation_token.check_token(user, token):
        return render(request, "accounts/activation_invalid.html", status=400)
    user.is_active = True
    user.save(update_fields=["is_active"])
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.pop(PENDING_EMAIL_KEY, None)
    messages.success(request, "Votre compte est activé. Bienvenue !")
    return redirect("dreams:create")


def resend_activation(request: HttpRequest) -> HttpResponse:
    """Renvoie l'e-mail d'activation d'un compte pas encore activé.

    Le message affiché est le même que l'adresse corresponde ou non à un
    compte en attente : on ne révèle pas quels e-mails sont inscrits.

    Args:
        request: Requête HTTP.

    Returns:
        Le formulaire, ou une redirection vers la page de connexion.
    """
    initial = {"email": request.session.get(PENDING_EMAIL_KEY, "")}
    form = ResendActivationForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=False).first()
        if user is not None:
            send_activation_email(request, user)
        messages.info(
            request,
            "Si un compte non activé correspond à cette adresse, "
            "un nouvel e-mail d'activation vient d'être envoyé.",
        )
        return redirect("accounts:login")
    return render(request, "accounts/resend_activation.html", {"form": form})
