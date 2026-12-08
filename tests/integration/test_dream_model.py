"""Tests du modèle Dream."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from dreams.emotions import EMOTIONS
from dreams.models import Dream, dream_image_path

pytestmark = pytest.mark.django_db


def test_valeurs_par_defaut(user):
    dream = Dream.objects.create(user=user)
    assert dream.status == Dream.Status.PENDING
    assert dream.source == Dream.Source.AUDIO
    assert dream.emotion_scores == {}
    assert dream.timings == {}
    assert dream.is_processing
    assert not dream.has_image


def test_str_titre_ou_numero(user):
    assert str(Dream.objects.create(user=user, title="La forêt")) == "La forêt"
    sans_titre = Dream.objects.create(user=user)
    assert str(sans_titre) == f"Rêve #{sans_titre.pk}"


def test_tri_du_plus_recent_au_plus_ancien(user):
    ancien = Dream.objects.create(user=user, title="ancien")
    recent = Dream.objects.create(user=user, title="récent")
    # Dates fixées : deux créations peuvent tomber dans la même milliseconde.
    now = timezone.now()
    Dream.objects.filter(pk=ancien.pk).update(created_at=now - timedelta(days=1))
    Dream.objects.filter(pk=recent.pk).update(created_at=now)
    assert list(user.dreams.all()) == [recent, ancien]


def test_suppression_du_compte_supprime_ses_reves(user):
    Dream.objects.create(user=user)
    user.delete()
    assert Dream.objects.count() == 0


def test_reves_isoles_par_utilisateur(user):
    bob = User.objects.create_user("bob", "bob@example.com", "x")
    Dream.objects.create(user=user)
    assert bob.dreams.count() == 0


@pytest.mark.parametrize(
    ("status", "progress", "processing"),
    [
        (Dream.Status.PENDING, 5, True),
        (Dream.Status.TRANSCRIBING, 25, True),
        (Dream.Status.ANALYZING, 55, True),
        (Dream.Status.IMAGING, 80, True),
        (Dream.Status.DONE, 100, False),
        (Dream.Status.FAILED, 100, False),
    ],
)
def test_progression(user, status, progress, processing):
    dream = Dream(user=user, status=status)
    assert dream.progress == progress
    assert dream.is_processing is processing


def test_emotion_meta_avec_repli_sur_neutre(user):
    assert Dream(user=user, emotion="peur").emotion_meta == EMOTIONS["peur"]
    assert Dream(user=user).emotion_meta == EMOTIONS["neutre"]


def test_scores_tries_et_codes_inconnus_ignores(user):
    dream = Dream(user=user, emotion_scores={"joie": 0.2, "peur": 0.7, "inconnu": 0.1})
    assert dream.scores_display() == [(EMOTIONS["peur"], 70), (EMOTIONS["joie"], 20)]


def test_duree_totale_ignore_les_valeurs_non_numeriques(user):
    dream = Dream(user=user, timings={"transcription": 1200, "analyse": 300.5, "note": "x"})
    assert dream.total_ms == 1500


def test_chemin_image_non_devinable(user):
    dream = Dream(user=user)
    chemin = dream_image_path(dream, "photo.PNG")
    assert chemin.startswith(f"dreams/{user.pk}/")
    assert chemin.endswith(".png")
    assert dream_image_path(dream, "photo.PNG") != chemin
    assert dream_image_path(dream, "sans-extension").endswith(".webp")
