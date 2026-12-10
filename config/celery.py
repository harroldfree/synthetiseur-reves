"""Application Celery (worker de traitement des rêves)."""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("synthetiseur_reves")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
