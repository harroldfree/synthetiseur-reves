"""Configuration de l'application dreams."""

from django.apps import AppConfig


class DreamsConfig(AppConfig):
    """Enregistrement, analyse et visualisation des rêves."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "dreams"
    verbose_name = "Rêves"
