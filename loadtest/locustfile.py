"""Test de charge Locust.

Lancer le serveur avec ``AI_MODE=fake`` pour ne pas consommer le budget API,
créer l'utilisateur de test (staff : pas de quota journalier), puis :

    python manage.py shell -c "from django.contrib.auth.models import User; \
User.objects.create_user('loadtest', password='Loadtest-Pass-2026', is_staff=True)"
    locust -f loadtest/locustfile.py --host http://localhost:8000 \
        --users 50 --spawn-rate 5 --run-time 2m --headless --csv loadtest/resultats
"""

import re

from locust import HttpUser, between, task

DREAM = (
    "Je marchais dans une forêt lumineuse, les arbres chantaient doucement et je me sentais "
    "calme et paisible, puis soudain un lac est apparu au milieu du ciel."
)


class DreamerUser(HttpUser):
    """Utilisateur type : consulte son historique, son tableau de bord, crée des rêves."""

    wait_time = between(1, 3)

    def on_start(self):
        """Se connecte avec le compte de test."""
        page = self.client.get("/comptes/connexion/")
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.text).group(1)
        self.client.post(
            "/comptes/connexion/",
            {
                "username": "loadtest",
                "password": "Loadtest-Pass-2026",
                "csrfmiddlewaretoken": token,
            },
            headers={"Referer": f"{self.host}/comptes/connexion/"},
        )

    @task(5)
    def history(self):
        """Consulte l'historique."""
        self.client.get("/reves/")

    @task(3)
    def dashboard(self):
        """Consulte le tableau de bord."""
        self.client.get("/reves/tableau-de-bord/")

    @task(1)
    def create_dream(self):
        """Crée un rêve texte (pipeline simulé)."""
        page = self.client.get("/reves/nouveau/")
        match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.text)
        if not match:
            return
        self.client.post(
            "/reves/nouveau/",
            {"text": DREAM},
            headers={
                "X-CSRFToken": match.group(1),
                "Accept": "application/json",
                "Referer": f"{self.host}/reves/nouveau/",
            },
            name="/reves/nouveau/ [POST]",
        )

    @task(1)
    def health(self):
        """Sonde de santé."""
        self.client.get("/healthz")
