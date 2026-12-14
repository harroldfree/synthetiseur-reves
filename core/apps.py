"""Configuration de l'application core."""

from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Application transverse : accueil, santé, logs, middleware."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
