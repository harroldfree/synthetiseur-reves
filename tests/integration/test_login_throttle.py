"""Tests de la limitation des tentatives de connexion."""

import pytest
from django.contrib.auth.models import User

from accounts import throttle
from accounts.views import lock_message

from .conftest import PASSWORD

LOGIN = "/comptes/connexion/"


def fail(client, username="alice", times=1, ip="10.0.0.1"):
    for _ in range(times):
        client.post(LOGIN, {"username": username, "password": "faux"}, REMOTE_ADDR=ip)


def login(client, username="alice", password=PASSWORD, ip="10.0.0.1"):
    return client.post(LOGIN, {"username": username, "password": password}, REMOTE_ADDR=ip)


def test_account_locked_after_five_failures(client, user):
    fail(client, times=5)
    response = login(client)  # bon mot de passe, mais compte bloqué
    assert response.status_code == 429
    assert "Trop de tentatives" in response.content.decode()
    assert "15 minutes" in response.content.decode()
    assert "_auth_user_id" not in client.session


def test_four_failures_do_not_lock(client, user):
    fail(client, times=4)
    response = login(client)
    assert response.status_code == 302
    assert "_auth_user_id" in client.session


def test_success_resets_counter(client, user):
    fail(client, times=4)
    login(client)
    client.post("/comptes/deconnexion/")
    fail(client, times=4)
    assert login(client).status_code == 302


def test_lock_is_per_account(client, user):
    User.objects.create_user("bob", "bob@example.com", PASSWORD)
    fail(client, "alice", times=5)
    assert login(client, "bob").status_code == 302


def test_username_is_case_insensitive_for_lock(client, user):
    fail(client, "ALICE", times=5)
    assert login(client).status_code == 429


def test_ip_locked_after_many_accounts(client, user):
    for i in range(20):
        fail(client, f"inconnu{i}", ip="10.0.0.9")
    assert login(client, ip="10.0.0.9").status_code == 429
    assert login(client, ip="10.0.0.10").status_code == 302


def test_locked_page_keeps_username(client, user):
    fail(client, times=5)
    assert 'value="alice"' in login(client).content.decode()


def test_lock_expires(client, user):
    fail(client, times=5)
    assert login(client).status_code == 429
    throttle.reset("alice")  # équivalent à l'expiration du blocage dans le cache
    assert login(client).status_code == 302


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(1, "1 minute."), (60, "1 minute."), (61, "2 minutes."), (900, "15 minutes.")],
)
def test_lock_message(seconds, expected):
    assert lock_message(seconds).endswith(expected)
