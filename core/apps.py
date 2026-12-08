"""Configuration de l'application core."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Application transverse : accueil et pages d'erreur."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
