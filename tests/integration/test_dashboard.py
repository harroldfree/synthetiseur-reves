"""Tests du tableau de bord : calculs, filtres, cache et nettoyage à la suppression."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from dreams.models import Dream
from dreams.services import pipeline
from dreams.services.cache import invalidate_user, stats_key, user_version
from dreams.views import compute_dashboard

from .conftest import PASSWORD

FEAR = "J'étais poursuivi par un monstre dans le noir et j'avais très peur de tomber."
JOY = "Je dansais à une fête joyeuse, je riais avec bonheur et amour."


@pytest.fixture
def make_dream(user):
    """Crée un rêve écrit et le traite (analyse lexicale, image locale)."""

    def factory(text=FEAR, owner=None):
        dream = Dream.objects.create(user=owner or user, source=Dream.Source.TEXT, transcript=text)
        pipeline.process_dream(dream.pk)
        dream.refresh_from_db()
        return dream

    return factory


# --- Calculs --------------------------------------------------------------------
def test_compute_dashboard(user, make_dream):
    now = timezone.now()
    for minutes, text in ((30, FEAR), (20, FEAR), (10, JOY)):  # dates distinctes : ordre stable
        dream = make_dream(text)
        Dream.objects.filter(pk=dream.pk).update(created_at=now - timedelta(minutes=minutes))
    stats = compute_dashboard(Dream.objects.filter(user=user, status="done"))
    assert stats["total"] == 3
    assert stats["dominant"].code == "peur"
    assert stats["distinct"] == 2
    assert stats["chart"]["donut"]["values"] == [2, 1]
    assert stats["chart"]["donut"]["labels"] == ["Peur", "Joie"]
    assert sum(stats["chart"]["weekday"]["values"]) == 3
    assert len(stats["chart"]["radar"]["values"]) == 7
    assert stats["per_week"] == 3.0
    mood = stats["chart"]["mood"]
    assert [p["score"] for p in mood["points"]] == [-100, -100, 100]  # ordre chronologique
    assert mood["points"][2]["emotion"].endswith("Joie")
    assert mood["trend"] == [-100, -100, -33]


def test_mood_keeps_only_last_points(user, make_dream, monkeypatch):
    monkeypatch.setattr("dreams.views.MOOD_POINTS", 2)
    for _ in range(3):
        make_dream()
    stats = compute_dashboard(Dream.objects.filter(user=user, status="done"))
    assert len(stats["chart"]["mood"]["points"]) == 2


def test_compute_dashboard_empty(db):
    stats = compute_dashboard(Dream.objects.none())
    assert stats["total"] == 0
    assert stats["dominant"] is None


# --- Vue et filtres -------------------------------------------------------------
def test_dashboard_requires_login(client, db):
    response = client.get("/reves/tableau-de-bord/")
    assert response.status_code == 302


def test_dashboard_view(auth_client, make_dream):
    make_dream()
    response = auth_client.get("/reves/tableau-de-bord/")
    content = response.content.decode()
    assert response.status_code == 200
    assert 'id="chart-data"' in content
    assert "chart.umd.min.js" in content
    assert "Rêves analysés" in content
    assert "Météo émotionnelle" in content


def test_dashboard_in_menu(auth_client):
    assert 'href="/reves/tableau-de-bord/"' in auth_client.get("/reves/").content.decode()


def test_dashboard_filter_by_emotion(auth_client, make_dream):
    make_dream()
    make_dream(JOY)
    response = auth_client.get("/reves/tableau-de-bord/", {"emotion": "joie"})
    assert response.context["total"] == 1
    assert response.context["dominant"].code == "joie"


def test_dashboard_filter_by_date(auth_client, make_dream):
    old = make_dream(JOY)
    Dream.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))
    make_dream()
    since = (timezone.localdate() - timedelta(days=7)).isoformat()
    response = auth_client.get("/reves/tableau-de-bord/", {"date_from": since})
    assert response.context["total"] == 1
    assert response.context["dominant"].code == "peur"


def test_dashboard_ignores_unfinished_and_other_users(auth_client, user, make_dream):
    make_dream()
    Dream.objects.create(user=user, status=Dream.Status.ANALYZING)
    other = User.objects.create_user("bob", "bob@example.com", PASSWORD)
    make_dream(JOY, owner=other)
    assert auth_client.get("/reves/tableau-de-bord/").context["total"] == 1


def test_dashboard_empty(auth_client):
    response = auth_client.get("/reves/tableau-de-bord/")
    content = response.content.decode()
    assert "Pas encore de données" in content
    assert "chart.umd.min.js" not in content


# --- Cache ------------------------------------------------------------------------
def test_dashboard_served_from_cache(auth_client, make_dream):
    make_dream()
    auth_client.get("/reves/tableau-de-bord/")
    with patch("dreams.views.compute_dashboard") as compute:
        response = auth_client.get("/reves/tableau-de-bord/")
    compute.assert_not_called()
    assert response.context["dominant"].code == "peur"


def test_dashboard_cache_is_invalidated_by_new_dream(auth_client, make_dream):
    make_dream()
    assert auth_client.get("/reves/tableau-de-bord/").context["total"] == 1
    make_dream(JOY)
    assert auth_client.get("/reves/tableau-de-bord/").context["total"] == 2


def test_status_changes_do_not_invalidate_cache(user):
    dream = Dream.objects.create(user=user)
    version = user_version(user.pk)
    dream.status = Dream.Status.ANALYZING
    dream.save(update_fields=["status", "updated_at"])
    assert user_version(user.pk) == version


def test_cache_version_and_keys(user):
    first = stats_key(user.pk, "emotion=joie")
    assert stats_key(user.pk, "emotion=joie") == first
    assert stats_key(user.pk, "emotion=peur") != first
    invalidate_user(user.pk)
    assert stats_key(user.pk, "emotion=joie") != first


def test_invalidate_without_existing_version(user):
    invalidate_user(user.pk)  # aucune version encore en cache
    assert user_version(user.pk) == 2


# --- Suppression : image effacée et cache invalidé -----------------------------------
def test_image_deleted_with_dream(make_dream, media_root):
    dream = make_dream()
    path = media_root / dream.image.name
    assert path.exists()
    version = user_version(dream.user_id)
    dream.delete()
    assert not path.exists()
    assert user_version(dream.user_id) == version + 1


def test_missing_image_file_does_not_block_deletion(make_dream, media_root):
    dream = make_dream()
    (media_root / dream.image.name).unlink()
    dream.delete()
    assert not Dream.objects.filter(pk=dream.pk).exists()
