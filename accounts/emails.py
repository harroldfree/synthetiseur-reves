"""Envoi des emails liés aux comptes."""

import logging
from smtplib import SMTPException

from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.http import HttpRequest
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .tokens import activation_token

logger = logging.getLogger(__name__)

ACTIVATION_SUBJECT = "Activez votre compte · Synthétiseur de rêves"


def activation_url(request: HttpRequest, user: User) -> str:
    """Construit le lien absolu d'activation d'un compte.

    Args:
        request: Requête HTTP (pour le nom de domaine).
        user: Utilisateur à activer.

    Returns:
        L'URL complète du lien d'activation.
    """
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    token = activation_token.make_token(user)
    return request.build_absolute_uri(reverse("accounts:activate", args=[uidb64, token]))


def send_activation_email(request: HttpRequest, user: User) -> bool:
    """Envoie l'email contenant le lien d'activation.

    Une panne du serveur d'emails ne doit pas faire échouer l'inscription :
    l'erreur est journalisée et l'utilisateur peut redemander l'email.

    Args:
        request: Requête HTTP.
        user: Utilisateur à activer.

    Returns:
        ``True`` si l'email est parti, ``False`` sinon.
    """
    body = render_to_string(
        "accounts/email/activation.txt",
        {"user": user, "url": activation_url(request, user)},
    )
    try:
        send_mail(ACTIVATION_SUBJECT, body, None, [user.email])
    except (SMTPException, OSError):
        logger.exception("activation_email_failed", extra={"user_id": user.pk})
        return False
    return True
