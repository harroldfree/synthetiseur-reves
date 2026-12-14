"""Tests du déploiement : réglages de production et données de démonstration."""

import os
import subprocess
import sys
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management import call_command

from dreams.models import Dream

BASE_DIR = Path(__file__).resolve().parents[2]


def run_manage(*args: str, **env: str) -> subprocess.CompletedProcess:
    """Lance ``manage.py`` dans un processus séparé (réglages relus avec ``env``)."""
    return subprocess.run(
        [sys.executable, "manage.py", *args],
        cwd=BASE_DIR,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_production_requires_secret_key():
    result = run_manage(
        "check", DJANGO_ENV="production", DJANGO_SECRET_KEY="dev-insecure-change-me"
    )
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY doit être défini en production" in result.stderr


def test_production_settings_pass_deploy_checks():
    result = run_manage(
        "check",
        "--deploy",
        "--fail-level",
        "ERROR",
        DJANGO_ENV="production",
        DJANGO_DEBUG="false",
        DJANGO_SECRET_KEY="x" * 60 + "-tests-de-deploiement-uniquement",
        DJANGO_ALLOWED_HOSTS="reves.example.com",
        DJANGO_HSTS_SECONDS="31536000",
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    # HTTPS forcé, cookies sécurisés, HSTS : aucun avertissement de sécurité restant
    # (hormis le préchargement HSTS, engagement irréversible laissé volontairement de côté).
    for code in ("W004", "W008", "W012", "W016", "W018", "W020"):
        assert f"security.{code}" not in output


def test_seed_demo_creates_user_and_dreams(db):
    call_command("seed_demo", count=3)
    user = User.objects.get(username="demo")
    assert user.check_password("Demo-Reves-2026")
    dreams = Dream.objects.filter(user=user)
    assert dreams.count() == 3
    assert all(d.status == Dream.Status.DONE and d.image for d in dreams)


def test_postgresql_uses_connection_pool_without_persistent_connections():
    """Non-régression SR-24 : sous Uvicorn, les connexions persistantes fuyaient."""
    script = (
        "from django.conf import settings; db = settings.DATABASES['default']; "
        "print(db['CONN_MAX_AGE'], db['OPTIONS']['pool']['max_size'])"
    )
    result = run_manage("shell", "-c", script, DATABASE_URL="postgres://u:p@localhost:5432/reves")
    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[-2:] == ["0", "10"]


def test_no_persistent_connections(settings):
    # SQLite en local, PostgreSQL + pool en CI : jamais de connexion gardée entre deux requêtes.
    assert settings.DATABASES["default"]["CONN_MAX_AGE"] == 0
