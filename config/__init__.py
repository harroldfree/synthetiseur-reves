"""Chargement de Celery au démarrage de Django (découverte des tâches)."""

from .celery import app as celery_app

__all__ = ("celery_app",)
