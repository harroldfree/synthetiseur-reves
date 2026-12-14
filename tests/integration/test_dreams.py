"""Tests de l'enregistrement, de l'historique et de la suppression des rêves."""

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from dreams.models import Dream
from dreams.services import pipeline
from dreams.services.groq import Transcription

from .conftest import PASSWORD

FEAR_TEXT = "J'étais poursuivi par un monstre dans le noir et j'avais très peur de tomber."


@pytest.fixture
def other_user(db):
    return User.objects.create_user("bob", "bob@example.com", PASSWORD)


@pytest.fixture
def audio_file():
    return SimpleUploadedFile(
        "reve.webm", b"\x1aE\xdf\xa3" + b"0" * 4000, content_type="audio/webm"
    )


@pytest.fixture
def groq_ok():
    """Simule une transcription réussie."""
    with patch(
        "dreams.services.groq.GroqClient.transcribe",
        return_value=Transcription("Je volais au-dessus de la mer.", duration=4.2),
    ) as mock:
        with patch(
            "dreams.services.groq.GroqClient.chat_json",
            return_value={"title": "Vol au-dessus de la mer", "emotions": {"joie": 1}},
        ):
            yield mock


def process_dream(dream):
    """Traite le rêve (mode synchrone en test) et recharge son état."""
    pipeline.process_dream(dream.pk)
    dream.refresh_from_db()


@pytest.fixture
def make_dream(user):
    def factory(owner=None, **fields):
        return Dream.objects.create(user=owner or user, **fields)

    return factory


@pytest.mark.parametrize("url", ["/reves/", "/reves/nouveau/", "/reves/1/"])
def test_pages_require_login(client, db, url):
    response = client.get(url)
    assert response.status_code == 302
    assert response.url.startswith("/comptes/connexion/")


def test_menu_links(auth_client):
    content = auth_client.get("/reves/").content.decode()
    assert 'href="/reves/nouveau/"' in content
    assert "Historique" in content
    assert "alice" in content  # nom de l'utilisateur connecté, toujours visible


def test_create_page(auth_client):
    response = auth_client.get("/reves/nouveau/")
    assert response.status_code == 200
    content = response.content.decode()
    assert 'id="recorder"' in content
    assert "js/recorder.js" in content


def test_create_text_dream(auth_client, user):
    response = auth_client.post("/reves/nouveau/", {"text": FEAR_TEXT})
    dream = Dream.objects.get(user=user)
    assert response.status_code == 302
    assert response.url == f"/reves/{dream.pk}/"
    assert dream.source == Dream.Source.TEXT
    assert dream.transcript == FEAR_TEXT
    assert dream.status == Dream.Status.DONE
    assert dream.emotion == "peur"  # sans clé API : classifieur lexical
    assert dream.analysis_source == "lexique"


def test_create_audio_dream_json(auth_client, user, audio_file, groq_ok, settings):
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": "test-key"}
    response = auth_client.post(
        "/reves/nouveau/", {"audio": audio_file}, HTTP_ACCEPT="application/json"
    )
    assert response.status_code == 201
    dream = Dream.objects.get(user=user)
    assert response.json() == {"id": dream.pk, "url": f"/reves/{dream.pk}/"}
    assert dream.source == Dream.Source.AUDIO
    assert dream.transcript == "Je volais au-dessus de la mer."
    assert dream.audio_duration == 4.2
    assert dream.status == Dream.Status.DONE
    assert dream.title == "Vol au-dessus de la mer"
    assert dream.analysis_source == "groq"
    assert groq_ok.call_args.args[1] == "reve.webm"


def test_audio_is_not_stored(auth_client, user, audio_file, media_root, settings, groq_ok):
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": "test-key"}
    auth_client.post("/reves/nouveau/", {"audio": audio_file})
    dream = Dream.objects.get(user=user)
    stored = [path for path in media_root.rglob("*") if path.is_file()]
    assert stored == [media_root / dream.image.name]  # seule l'image générée est conservée
    assert dream.image.name.endswith(".webp")


def test_image_served_with_cache(auth_client, user):
    dream = Dream.objects.create(user=user, transcript="Je volais au-dessus de la mer.")
    process_dream(dream)
    response = auth_client.get(f"/reves/{dream.pk}/image/")
    assert response.status_code == 200
    assert response["Content-Type"] == "image/webp"
    assert "private" in response["Cache-Control"]
    cached = auth_client.get(f"/reves/{dream.pk}/image/", HTTP_IF_NONE_MATCH=response["ETag"])
    assert cached.status_code == 304


def test_image_missing_returns_404(auth_client, user):
    dream = Dream.objects.create(user=user)
    assert auth_client.get(f"/reves/{dream.pk}/image/").status_code == 404


def test_image_file_gone_returns_404(auth_client, user, media_root):
    dream = Dream.objects.create(user=user, transcript="Je volais au-dessus de la mer.")
    process_dream(dream)
    (media_root / dream.image.name).unlink()
    assert auth_client.get(f"/reves/{dream.pk}/image/").status_code == 404


def test_image_of_other_user_is_hidden(client, user):
    dream = Dream.objects.create(user=user, transcript="Je volais au-dessus de la mer.")
    process_dream(dream)
    other = User.objects.create_user("bob", "bob@example.com", PASSWORD)
    client.force_login(other)
    assert client.get(f"/reves/{dream.pk}/image/").status_code == 404


def test_image_requires_login(client, user):
    dream = Dream.objects.create(user=user)
    assert client.get(f"/reves/{dream.pk}/image/").status_code == 302


def test_list_shows_image_thumbnail(auth_client, user):
    dream = Dream.objects.create(user=user, transcript="Je volais au-dessus de la mer.")
    process_dream(dream)
    content = auth_client.get("/reves/").content.decode()
    assert f"/reves/{dream.pk}/image/" in content


def test_create_rejects_short_text(auth_client):
    response = auth_client.post("/reves/nouveau/", {"text": "trop court"})
    assert response.status_code == 200
    assert "5 mots minimum" in response.content.decode()
    assert Dream.objects.count() == 0


def test_create_rejects_empty_submission(auth_client):
    response = auth_client.post("/reves/nouveau/", {})
    assert "Enregistrez votre rêve ou écrivez-le." in response.content.decode()


@pytest.mark.parametrize(
    ("name", "content", "content_type", "error"),
    [
        ("notes.txt", b"x" * 4000, "text/plain", "Format audio non supporté."),
        ("reve.webm", b"x" * 100, "audio/webm", "Enregistrement trop court."),
    ],
)
def test_create_rejects_bad_audio_json(auth_client, name, content, content_type, error):
    upload = SimpleUploadedFile(name, content, content_type=content_type)
    response = auth_client.post(
        "/reves/nouveau/", {"audio": upload}, HTTP_ACCEPT="application/json"
    )
    assert response.status_code == 400
    assert error in response.json()["error"]


def test_create_rejects_too_large_audio(auth_client, settings):
    settings.MAX_AUDIO_MB = 0
    upload = SimpleUploadedFile("reve.webm", b"x" * 4000, content_type="audio/webm")
    response = auth_client.post("/reves/nouveau/", {"audio": upload})
    assert "Fichier trop volumineux" in response.content.decode()


def test_list_empty_state(auth_client):
    assert "Aucun rêve ici pour le moment." in auth_client.get("/reves/").content.decode()


def test_list_shows_only_own_dreams(auth_client, make_dream, other_user):
    make_dream(title="Mon rêve")
    make_dream(owner=other_user, title="Rêve de Bob")
    content = auth_client.get("/reves/").content.decode()
    assert "Mon rêve" in content
    assert "Rêve de Bob" not in content


def test_list_filters(auth_client, make_dream):
    make_dream(title="Forêt", emotion="serenite", transcript="une forêt calme")
    make_dream(title="Métro", emotion="peur", transcript="un métro sans fin")
    by_emotion = auth_client.get("/reves/?emotion=peur").content.decode()
    assert "Métro" in by_emotion and "Forêt" not in by_emotion
    by_search = auth_client.get("/reves/?q=forêt").content.decode()
    assert "Forêt" in by_search and "Métro" not in by_search


def test_list_pagination(auth_client, make_dream):
    now = timezone.now()
    for i in range(13):
        dream = make_dream(title=f"Rêve {i}")
        # Dates distinctes : le plus ancien (Rêve 0) tombe sur la page 2.
        Dream.objects.filter(pk=dream.pk).update(created_at=now - timedelta(hours=13 - i))
    first = auth_client.get("/reves/").content.decode()
    assert "1 / 2" in first
    second = auth_client.get("/reves/?page=2").content.decode()
    assert "Rêve 0" in second


def test_detail(auth_client, make_dream):
    dream = make_dream(title="La forêt", transcript=FEAR_TEXT, status=Dream.Status.DONE)
    content = auth_client.get(f"/reves/{dream.pk}/").content.decode()
    assert "La forêt" in content
    assert "monstre dans le noir" in content
    assert "live-status.js" not in content


def test_detail_while_processing_shows_live_status(auth_client, make_dream):
    dream = make_dream(transcript=FEAR_TEXT, status=Dream.Status.ANALYZING)
    content = auth_client.get(f"/reves/{dream.pk}/").content.decode()
    assert "Analyse en cours…" in content
    assert "Analyse des émotions" in content
    assert f'data-events-url="/reves/{dream.pk}/evenements/"' in content
    assert "live-status.js" in content
    assert "Supprimer" not in content


def test_detail_shows_analysis_and_image(auth_client, make_dream):
    dream = make_dream(transcript=FEAR_TEXT)
    process_dream(dream)
    Dream.objects.filter(pk=dream.pk).update(timings={"analysis_ms": 850})
    content = auth_client.get(f"/reves/{dream.pk}/").content.decode()
    assert "Émotions détectées" in content
    assert f"/reves/{dream.pk}/image/" in content
    assert "Image générée par le générateur local" in content
    assert "Traité en 850 ms" in content


def test_failed_dream_shows_message_and_retry(auth_client, make_dream):
    dream = make_dream(
        transcript=FEAR_TEXT, status=Dream.Status.FAILED, error_message="Service indisponible."
    )
    content = auth_client.get(f"/reves/{dream.pk}/").content.decode()
    assert "Le traitement de ce rêve a échoué. Service indisponible." in content
    assert f"/reves/{dream.pk}/relancer/" in content


def test_failed_audio_dream_has_no_retry(auth_client, user, audio_file):
    auth_client.post("/reves/nouveau/", {"audio": audio_file})  # pas de clé Groq : échec
    dream = Dream.objects.get(user=user)
    assert dream.status == Dream.Status.FAILED
    content = auth_client.get(f"/reves/{dream.pk}/").content.decode()
    assert "La transcription a échoué" in content
    assert "/relancer/" not in content


# --- Suivi du traitement --------------------------------------------------------
def test_status_while_processing_polls(auth_client, make_dream):
    dream = make_dream(status=Dream.Status.IMAGING)
    response = auth_client.get(f"/reves/{dream.pk}/statut/")
    content = response.content.decode()
    assert 'hx-trigger="every 5s"' in content
    assert "Création de l" in content
    assert "HX-Refresh" not in response


def test_status_when_finished_reloads_page(auth_client, make_dream):
    dream = make_dream(status=Dream.Status.DONE)
    assert auth_client.get(f"/reves/{dream.pk}/statut/")["HX-Refresh"] == "true"


def test_events_requires_login(client, db):
    assert client.get("/reves/1/evenements/").status_code == 401


def test_events_stream_for_finished_dream(auth_client, make_dream):
    dream = make_dream(status=Dream.Status.DONE)
    response = auth_client.get(f"/reves/{dream.pk}/evenements/")
    assert response["Content-Type"] == "text/event-stream"
    assert response["Cache-Control"] == "no-cache"
    body = b"".join(response).decode()
    assert '"status": "done"' in body
    assert '"final": true' in body


def test_events_stream_without_redis_sends_current_state(auth_client, make_dream):
    dream = make_dream(status=Dream.Status.IMAGING)
    body = b"".join(auth_client.get(f"/reves/{dream.pk}/evenements/")).decode()
    assert '"status": "imaging"' in body
    assert '"progress": 80' in body


# --- Relance ------------------------------------------------------------------------
def test_retry_failed_dream(auth_client, make_dream):
    dream = make_dream(transcript=FEAR_TEXT, status=Dream.Status.FAILED, error_message="x")
    response = auth_client.post(f"/reves/{dream.pk}/relancer/")
    assert response.url == f"/reves/{dream.pk}/"
    dream.refresh_from_db()
    assert dream.status == Dream.Status.DONE
    assert dream.error_message == ""


def test_retry_replaces_previous_image(auth_client, make_dream, media_root):
    dream = make_dream(transcript=FEAR_TEXT)
    process_dream(dream)
    old_name = dream.image.name
    Dream.objects.filter(pk=dream.pk).update(status=Dream.Status.FAILED)
    auth_client.post(f"/reves/{dream.pk}/relancer/")
    dream.refresh_from_db()
    assert dream.image.name != old_name
    assert not (media_root / old_name).exists()


def test_retry_without_transcript(auth_client, make_dream):
    dream = make_dream(status=Dream.Status.FAILED)
    response = auth_client.post(f"/reves/{dream.pk}/relancer/", follow=True)
    assert "audio n&#x27;est pas conservé" in response.content.decode()
    dream.refresh_from_db()
    assert dream.status == Dream.Status.FAILED


def test_retry_requires_post(auth_client, make_dream):
    dream = make_dream(status=Dream.Status.FAILED)
    assert auth_client.get(f"/reves/{dream.pk}/relancer/").status_code == 405


@pytest.mark.parametrize("suffix", ["", "statut/", "evenements/", "image/"])
def test_other_user_cannot_access(client, other_user, make_dream, suffix):
    dream = make_dream(status=Dream.Status.DONE)
    client.force_login(other_user)
    assert client.get(f"/reves/{dream.pk}/{suffix}").status_code == 404


def test_other_user_cannot_modify(client, other_user, make_dream):
    dream = make_dream(transcript=FEAR_TEXT, status=Dream.Status.FAILED)
    client.force_login(other_user)
    assert client.post(f"/reves/{dream.pk}/supprimer/").status_code == 404
    assert client.post(f"/reves/{dream.pk}/relancer/").status_code == 404
    dream.refresh_from_db()
    assert dream.status == Dream.Status.FAILED


def test_delete(auth_client, make_dream):
    dream = make_dream()
    response = auth_client.post(f"/reves/{dream.pk}/supprimer/")
    assert response.status_code == 302
    assert response.url == "/reves/"
    assert not Dream.objects.filter(pk=dream.pk).exists()


def test_delete_processed_dream_removes_image(auth_client, make_dream, media_root, user):
    """Non-régression SR-22 : suppression d'un rêve complet (image + signal de nettoyage)."""
    dream = make_dream(transcript=FEAR_TEXT)
    process_dream(dream)
    image_path = media_root / dream.image.name
    assert image_path.exists()
    response = auth_client.post(f"/reves/{dream.pk}/supprimer/", follow=True)
    assert response.redirect_chain == [("/reves/", 302)]
    assert "Rêve supprimé." in response.content.decode()
    assert not Dream.objects.filter(pk=dream.pk).exists()
    assert not image_path.exists()


def test_delete_requires_post(auth_client, make_dream):
    dream = make_dream()
    assert auth_client.get(f"/reves/{dream.pk}/supprimer/").status_code == 405
