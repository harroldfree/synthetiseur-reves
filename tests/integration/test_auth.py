"""Tests d'authentification."""

import pytest
from django.contrib.auth.models import User

from .conftest import PASSWORD


def signup_data(**overrides):
    data = {
        "username": "carla",
        "email": "Carla@Example.com",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }
    return {**data, **overrides}


@pytest.mark.django_db
def test_signup_creates_inactive_user(client):
    response = client.post("/comptes/inscription/", signup_data())
    assert response.status_code == 302
    assert response.url == "/comptes/activation-envoyee/"
    user = User.objects.get(username="carla")
    assert user.email == "carla@example.com"
    assert not user.is_active
    assert "_auth_user_id" not in client.session


def test_signup_rejects_duplicate_email(client, user):
    response = client.post("/comptes/inscription/", signup_data(email="ALICE@example.com"))
    assert response.status_code == 200
    assert "déjà utilisée" in response.content.decode()


def test_signup_redirects_authenticated(auth_client):
    response = auth_client.get("/comptes/inscription/")
    assert response.status_code == 302
    assert response.url == "/reves/"


def test_login_and_logout(client, user):
    response = client.post("/comptes/connexion/", {"username": "alice", "password": PASSWORD})
    assert response.status_code == 302
    assert response.url == "/reves/"
    assert "_auth_user_id" in client.session
    response = client.post("/comptes/deconnexion/")
    assert response.status_code == 302
    assert "_auth_user_id" not in client.session


def test_logout_requires_post(auth_client):
    assert auth_client.get("/comptes/deconnexion/").status_code == 405
