"""Le bouton « afficher / masquer » accompagne chaque champ mot de passe."""

import pytest


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("url", "fields"),
    [
        ("/comptes/connexion/", ["id_password"]),
        ("/comptes/inscription/", ["id_password1", "id_password2"]),
    ],
)
def test_password_fields_have_toggle(client, url, fields):
    content = client.get(url).content.decode()
    assert "js/password-toggle.js" in content
    for field_id in fields:
        assert f'data-toggle-password="{field_id}"' in content
    assert 'aria-label="Afficher le mot de passe"' in content


@pytest.mark.django_db
def test_toggle_only_on_password_fields(client):
    content = client.get("/comptes/inscription/").content.decode()
    assert content.count("data-toggle-password=") == 2
