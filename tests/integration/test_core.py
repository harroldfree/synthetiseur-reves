"""Tests des vues transverses."""


def test_home_public(client, db):
    response = client.get("/")
    assert response.status_code == 200
    content = response.content.decode()
    assert "Racontez votre rêve" in content
    assert "Commencer gratuitement" in content


def test_home_authenticated(auth_client):
    response = auth_client.get("/")
    assert response.status_code == 200
    assert "vous êtes connecté" in response.content.decode()


def test_custom_404(client, db):
    response = client.get("/page-inexistante/")
    assert response.status_code == 404
