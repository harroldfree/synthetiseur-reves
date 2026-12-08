"""Fixtures partagées des tests d'intégration Django."""

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache

PASSWORD = "S3cret-pass!42"


@pytest.fixture(autouse=True)
def clear_cache():
    """Repart d'un cache vide : les compteurs de connexion ne fuient pas d'un test à l'autre."""
    cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user("alice", "alice@example.com", PASSWORD)


@pytest.fixture
def auth_client(client, user):
    client.force_login(user)
    return client
