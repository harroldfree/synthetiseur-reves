"""L'indicateur de chargement est branché sur les formulaires d'authentification."""

import pytest


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("url", "text"),
    [("/comptes/connexion/", "Connexion…"), ("/comptes/inscription/", "Création du compte…")],
)
def test_auth_forms_have_loading_indicator(client, url, text):
    content = client.get(url).content.decode()
    assert f'data-loading="{text}"' in content
    assert "js/form-loading.js" in content


def test_logout_form_has_loading_indicator(auth_client):
    assert 'data-loading="Déconnexion…"' in auth_client.get("/reves/").content.decode()
