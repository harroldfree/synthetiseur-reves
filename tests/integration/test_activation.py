"""Tests de l'activation du compte par e-mail."""

import re
from smtplib import SMTPException
from unittest import mock

import pytest
from django.contrib.auth.models import User

from .conftest import PASSWORD
from .test_auth import signup_data

LINK = re.compile(r"http://testserver(/comptes/activer/[^/\s]+/[^/\s]+/)")


def signup(client):
    client.post("/comptes/inscription/", signup_data())
    return User.objects.get(username="carla")


def activation_path(message):
    match = LINK.search(message.body)
    assert match, message.body
    return match.group(1)


@pytest.mark.django_db
def test_signup_sends_activation_email(client, mailoutbox):
    signup(client)
    assert len(mailoutbox) == 1
    message = mailoutbox[0]
    assert message.to == ["carla@example.com"]
    assert "Activez votre compte" in message.subject
    assert "Bonjour carla" in message.body
    activation_path(message)


@pytest.mark.django_db
def test_activation_sent_page_shows_email(client):
    client.post("/comptes/inscription/", signup_data())
    response = client.get("/comptes/activation-envoyee/")
    assert response.status_code == 200
    assert "carla@example.com" in response.content.decode()


@pytest.mark.django_db
def test_activation_link_activates_and_logs_in(client, mailoutbox):
    user = signup(client)
    response = client.get(activation_path(mailoutbox[0]))
    assert response.status_code == 302
    assert response.url == "/reves/nouveau/"
    user.refresh_from_db()
    assert user.is_active
    assert int(client.session["_auth_user_id"]) == user.pk


@pytest.mark.django_db
def test_activation_link_is_single_use(client, mailoutbox):
    signup(client)
    path = activation_path(mailoutbox[0])
    client.get(path)
    client.post("/comptes/deconnexion/")
    response = client.get(path)
    assert response.status_code == 400
    assert "plus valable" in response.content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize("path", ["/comptes/activer/xx/abc/", "/comptes/activer/OTk5/abc/"])
def test_invalid_activation_link(client, path):
    response = client.get(path)
    assert response.status_code == 400
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_wrong_token_does_not_activate(client, mailoutbox):
    user = signup(client)
    path = activation_path(mailoutbox[0])
    response = client.get(path.rstrip("/") + "x/")
    assert response.status_code == 400
    user.refresh_from_db()
    assert not user.is_active


@pytest.mark.django_db
def test_login_refused_before_activation(client):
    signup(client)
    response = client.post("/comptes/connexion/", {"username": "carla", "password": PASSWORD})
    assert response.status_code == 200
    assert "pas encore activé" in response.content.decode()
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_inactive_account_not_revealed_with_wrong_password(client):
    signup(client)
    response = client.post("/comptes/connexion/", {"username": "carla", "password": "faux"})
    assert "pas encore activé" not in response.content.decode()


@pytest.mark.django_db
def test_resend_activation_email(client, mailoutbox):
    signup(client)
    response = client.post("/comptes/renvoyer-activation/", {"email": "CARLA@example.com"})
    assert response.status_code == 302
    assert response.url == "/comptes/connexion/"
    assert len(mailoutbox) == 2
    client.get(activation_path(mailoutbox[1]))
    assert User.objects.get(username="carla").is_active


@pytest.mark.django_db
def test_resend_prefills_pending_email(client):
    signup(client)
    response = client.get("/comptes/renvoyer-activation/")
    assert 'value="carla@example.com"' in response.content.decode()


@pytest.mark.parametrize("email", ["inconnu@example.com", "alice@example.com"])
def test_resend_does_not_reveal_accounts(client, user, mailoutbox, email):
    response = client.post("/comptes/renvoyer-activation/", {"email": email}, follow=True)
    assert len(mailoutbox) == 0
    assert "Si un compte non activé correspond" in response.content.decode()


@pytest.mark.django_db
def test_signup_survives_email_failure(client, mailoutbox):
    with mock.patch("accounts.emails.send_mail", side_effect=SMTPException("panne")):
        response = client.post("/comptes/inscription/", signup_data(), follow=True)
    assert response.status_code == 200
    assert User.objects.filter(username="carla", is_active=False).exists()
    assert "pas pu être envoyé" in response.content.decode()


def test_resend_form_has_loading_indicator(client, db):
    assert 'data-loading="Envoi…"' in client.get("/comptes/renvoyer-activation/").content.decode()
