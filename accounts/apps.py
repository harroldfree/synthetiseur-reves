"""Configuration de l'application accounts."""

from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Inscription et connexion des utilisateurs."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"
