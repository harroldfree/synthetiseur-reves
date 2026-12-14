"""Fixtures partagées des tests d'intégration Django."""

from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache

PASSWORD = "S3cret-pass!42"


@pytest.fixture(autouse=True)
def clear_cache():
    """Repart d'un cache vide : les compteurs de connexion ne fuient pas d'un test à l'autre."""
    cache.clear()


@pytest.fixture(autouse=True)
def no_network():
    """Interdit tout appel réseau réel : les APIs externes sont toujours simulées."""
    with patch(
        "dreams.services.http.requests.request",
        side_effect=AssertionError("appel réseau interdit pendant les tests"),
    ):
        yield


@pytest.fixture(autouse=True)
def no_api_key(settings):
    """Sans clé par défaut : les vraies clés du fichier .env ne sont jamais utilisées en test.

    Sans jeton Hugging Face ni Pollinations, l'image est générée localement (petite taille).
    """
    settings.DREAMS = {
        **settings.DREAMS,
        "GROQ_API_KEY": "",
        "HF_TOKEN": "",
        "POLLINATIONS_FALLBACK": False,
        "IMAGE_SIZE": 128,
        "AI_MODE": "live",
        "PIPELINE_MODE": "sync",  # traitement dans la requête : résultat vérifiable aussitôt
    }
    settings.REDIS_URL = ""


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    """Les images générées vont dans un dossier temporaire, jamais dans ``media/``."""
    settings.MEDIA_ROOT = tmp_path / "media"
    return settings.MEDIA_ROOT


@pytest.fixture
def user(db):
    return User.objects.create_user("alice", "alice@example.com", PASSWORD)


@pytest.fixture
def auth_client(client, user):
    client.force_login(user)
    return client
