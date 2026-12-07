"""Tests de la politique de mot de passe (13 caractères, lettres et chiffres)."""

import pytest
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .test_auth import signup_data


@pytest.mark.parametrize(
    "password",
    [
        "Court-mdp-12",  # 12 caractères : trop court
        "SeulementDesLettres",  # aucun chiffre
        "4815162342108",  # aucune lettre
        "-------------7",  # aucune lettre
    ],
)
def test_weak_passwords_rejected(password):
    with pytest.raises(ValidationError):
        validate_password(password)


@pytest.mark.parametrize("password", ["Lune-et-r3ves", "Reve2026nuit!", "étoilé1234567"])
def test_strong_passwords_accepted(password):
    validate_password(password)


@pytest.mark.django_db
def test_signup_rejects_short_password(client):
    response = client.post(
        "/comptes/inscription/", signup_data(password1="Abc123", password2="Abc123")
    )
    assert response.status_code == 200
    assert "13 caractères" in response.content.decode()
    assert not User.objects.filter(username="carla").exists()


@pytest.mark.django_db
def test_signup_rejects_password_without_digit(client):
    weak = "MotDePasseSansChiffre"
    response = client.post("/comptes/inscription/", signup_data(password1=weak, password2=weak))
    assert response.status_code == 200
    assert "au moins une lettre et au moins un chiffre" in response.content.decode()


@pytest.mark.django_db
def test_signup_page_explains_rules(client):
    content = client.get("/comptes/inscription/").content.decode()
    assert "13 caractères" in content
    assert "au moins une lettre et au moins un chiffre" in content
