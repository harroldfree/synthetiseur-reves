"""Fixtures partagées des tests d'intégration Django."""

import pytest
from django.contrib.auth.models import User

PASSWORD = "S3cret-pass!42"


@pytest.fixture
def user(db):
    return User.objects.create_user("alice", "alice@example.com", PASSWORD)


@pytest.fixture
def auth_client(client, user):
    client.force_login(user)
    return client
