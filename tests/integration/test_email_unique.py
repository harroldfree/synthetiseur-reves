"""Tests de l'unicité de l'e-mail garantie par la base de données."""

from unittest import mock

import pytest
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from accounts.forms import SignUpForm

from .conftest import PASSWORD
from .test_auth import signup_data


def create(username, email):
    with transaction.atomic():
        return User.objects.create_user(username, email, PASSWORD)


@pytest.mark.django_db
def test_database_rejects_duplicate_email():
    create("alice", "alice@example.com")
    with pytest.raises(IntegrityError):
        create("alice2", "alice@example.com")


@pytest.mark.django_db
def test_database_rejects_duplicate_email_any_case():
    create("alice", "alice@example.com")
    with pytest.raises(IntegrityError):
        create("alice2", "ALICE@Example.COM")


@pytest.mark.django_db
def test_accounts_without_email_are_allowed():
    create("admin1", "")
    create("admin2", "")
    assert User.objects.filter(email="").count() == 2


def skip_form_check(form):
    """Simule une inscription concurrente : le formulaire ne voit pas le doublon."""
    return form.cleaned_data["email"].strip().lower()


@pytest.mark.django_db
def test_signup_race_on_email_shows_message(client):
    create("alice", "carla@example.com")
    with mock.patch.object(SignUpForm, "clean_email", skip_form_check):
        response = client.post("/comptes/inscription/", signup_data())
    assert response.status_code == 200
    assert "déjà utilisée" in response.content.decode()
    assert not User.objects.filter(username="carla").exists()


@pytest.mark.django_db
def test_signup_race_on_username_shows_message(client):
    create("carla", "autre@example.com")
    with (
        mock.patch.object(SignUpForm, "clean_email", skip_form_check),
        mock.patch.object(SignUpForm, "clean_username", lambda form: form.cleaned_data["username"]),
        mock.patch.object(SignUpForm, "validate_unique", lambda form: None),
    ):
        response = client.post("/comptes/inscription/", signup_data())
    assert response.status_code == 200
    assert "déjà pris" in response.content.decode()
    assert User.objects.filter(username="carla").count() == 1
