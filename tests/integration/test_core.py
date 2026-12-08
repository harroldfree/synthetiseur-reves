"""Tests des vues transverses."""


def test_home_public(client, db):
    response = client.get("/")
    assert response.status_code == 200
    content = response.content.decode()
    assert "Racontez votre rêve" in content
    assert "Commencer gratuitement" in content
    assert "Vos enregistrements audio ne sont jamais conservés." in content
    assert "HETIC" not in content


def test_home_redirects_authenticated(auth_client):
    response = auth_client.get("/")
    assert response.status_code == 302
    assert response.url == "/reves/"


def test_custom_404(client, db):
    response = client.get("/page-inexistante/")
    assert response.status_code == 404
