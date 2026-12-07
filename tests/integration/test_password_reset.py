"""Tests de la réinitialisation du mot de passe par e-mail."""

import re

import pytest
from django.contrib.auth.models import User

from .conftest import PASSWORD

NEW_PASSWORD = "N0uveau-secret!77"
LINK = re.compile(r"http://testserver(/comptes/reinitialiser/[^/\s]+/[^/\s]+/)")


def reset_link(message):
    match = LINK.search(message.body)
    assert match, message.body
    return match.group(1)


def request_reset(client, email="alice@example.com"):
    return client.post("/comptes/mot-de-passe-oublie/", {"email": email})


def set_new_password(client, link, password=NEW_PASSWORD, confirm=None):
    form_page = client.get(link, follow=True)
    form_url = form_page.redirect_chain[-1][0] if form_page.redirect_chain else link
    return client.post(
        form_url,
        {"new_password1": password, "new_password2": confirm or password},
    )


def test_login_page_links_to_password_reset(client, db):
    content = client.get("/comptes/connexion/").content.decode()
    assert "/comptes/mot-de-passe-oublie/" in content
    assert "Mot de passe oublié" in content


def test_reset_sends_email(client, user, mailoutbox):
    response = request_reset(client, "ALICE@example.com")
    assert response.status_code == 302
    assert response.url == "/comptes/mot-de-passe-oublie/envoye/"
    assert len(mailoutbox) == 1
    message = mailoutbox[0]
    assert message.to == ["alice@example.com"]
    assert "Réinitialisation de votre mot de passe" in message.subject
    assert "Bonjour alice" in message.body
    reset_link(message)


@pytest.mark.django_db
def test_reset_does_not_reveal_unknown_email(client, mailoutbox):
    response = request_reset(client, "inconnu@example.com")
    assert response.status_code == 302
    assert response.url == "/comptes/mot-de-passe-oublie/envoye/"
    assert len(mailoutbox) == 0


@pytest.mark.django_db
def test_reset_ignores_inactive_account(client, mailoutbox):
    User.objects.create_user("zoe", "zoe@example.com", PASSWORD, is_active=False)
    request_reset(client, "zoe@example.com")
    assert len(mailoutbox) == 0


def test_reset_full_flow(client, user, mailoutbox):
    request_reset(client)
    response = set_new_password(client, reset_link(mailoutbox[0]))
    assert response.status_code == 302
    assert response.url == "/comptes/reinitialiser/termine/"
    assert client.login(username="alice", password=NEW_PASSWORD)
    assert not client.login(username="alice", password=PASSWORD)


def test_reset_link_is_single_use(client, user, mailoutbox):
    request_reset(client)
    link = reset_link(mailoutbox[0])
    set_new_password(client, link)
    response = client.get(link, follow=True)
    assert "plus valable" in response.content.decode()


def test_reset_rejects_mismatched_passwords(client, user, mailoutbox):
    request_reset(client)
    response = set_new_password(client, reset_link(mailoutbox[0]), confirm="Autre-chose!99")
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


def test_reset_rejects_weak_password(client, user, mailoutbox):
    request_reset(client)
    response = set_new_password(client, reset_link(mailoutbox[0]), password="123456789")
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.check_password(PASSWORD)


@pytest.mark.django_db
def test_invalid_reset_link(client):
    response = client.get("/comptes/reinitialiser/xx/abc/", follow=True)
    assert response.status_code == 200
    assert "plus valable" in response.content.decode()


def test_reset_forms_have_loading_indicator(client, user, mailoutbox):
    assert 'data-loading="Envoi…"' in client.get("/comptes/mot-de-passe-oublie/").content.decode()
    request_reset(client)
    page = client.get(reset_link(mailoutbox[0]), follow=True)
    assert 'data-loading="Enregistrement…"' in page.content.decode()
