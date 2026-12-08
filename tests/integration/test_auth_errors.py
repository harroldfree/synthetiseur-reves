"""Tests des cas d'échec de l'authentification."""

import pytest
from django.contrib.auth.models import User

from .conftest import PASSWORD
from .test_auth import signup_data


def test_login_wrong_password(client, user):
    response = client.post("/comptes/connexion/", {"username": "alice", "password": "faux"})
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session
    assert "Saisissez un nom d’utilisateur et un mot de passe valides" in response.content.decode()


@pytest.mark.django_db
def test_login_unknown_user(client):
    response = client.post("/comptes/connexion/", {"username": "inconnu", "password": PASSWORD})
    assert response.status_code == 200
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_signup_password_mismatch(client):
    response = client.post("/comptes/inscription/", signup_data(password2=PASSWORD + "x"))
    assert response.status_code == 200
    assert not User.objects.filter(username="carla").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("weak", ["123456789", "password", "carla2026"])
def test_signup_rejects_weak_password(client, weak):
    response = client.post("/comptes/inscription/", signup_data(password1=weak, password2=weak))
    assert response.status_code == 200
    assert not User.objects.filter(username="carla").exists()


def test_signup_rejects_existing_username(client, user):
    response = client.post(
        "/comptes/inscription/", signup_data(username="alice", email="autre@example.com")
    )
    assert response.status_code == 200
    assert User.objects.filter(username="alice").count() == 1


@pytest.mark.django_db
def test_signup_requires_email(client):
    response = client.post("/comptes/inscription/", signup_data(email=""))
    assert response.status_code == 200
    assert not User.objects.filter(username="carla").exists()
