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
    """Sans clé par défaut : la vraie clé du fichier .env n'est jamais utilisée en test."""
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": ""}


@pytest.fixture
def user(db):
    return User.objects.create_user("alice", "alice@example.com", PASSWORD)


@pytest.fixture
def auth_client(client, user):
    client.force_login(user)
    return client
