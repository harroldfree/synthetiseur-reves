"""Tests de la transcription d'un rêve audio à l'envoi (API Groq simulée)."""

from unittest.mock import MagicMock, patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from dreams.models import Dream
from dreams.services.http import ApiError, QuotaExceededError
from dreams.services.transcription import ERROR_MESSAGE, QUOTA_MESSAGE, transcribe_dream


@pytest.fixture
def groq_key(settings):
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": "test-key"}


@pytest.fixture
def audio_dream(user):
    return Dream.objects.create(user=user, source=Dream.Source.AUDIO)


def _http_ok(payload):
    response = MagicMock(status_code=200, ok=True, headers={})
    response.json.return_value = payload
    return response


def test_success_through_http_layer(audio_dream, groq_key):
    with patch(
        "dreams.services.http.requests.request",
        return_value=_http_ok({"text": " Un train dans les nuages. ", "duration": 7.5}),
    ) as request:
        transcribe_dream(audio_dream, b"audio", "reve.webm")
    audio_dream.refresh_from_db()
    assert audio_dream.transcript == "Un train dans les nuages."
    assert audio_dream.audio_duration == 7.5
    assert audio_dream.status == Dream.Status.PENDING
    assert audio_dream.error_message == ""
    assert request.call_args.kwargs["headers"]["Authorization"] == "Bearer test-key"


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (QuotaExceededError("groq", "quota épuisé (429)", 429), QUOTA_MESSAGE),
        (ApiError("groq", "transcription vide"), ERROR_MESSAGE),
    ],
)
def test_api_errors_mark_dream_failed(audio_dream, groq_key, error, message):
    with patch("dreams.services.groq.GroqClient.transcribe", side_effect=error):
        transcribe_dream(audio_dream, b"audio", "reve.webm")
    audio_dream.refresh_from_db()
    assert audio_dream.status == Dream.Status.FAILED
    assert audio_dream.error_message == message
    assert audio_dream.transcript == ""


def test_missing_api_key_marks_dream_failed(audio_dream, settings):
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": ""}
    transcribe_dream(audio_dream, b"audio", "reve.webm")
    audio_dream.refresh_from_db()
    assert audio_dream.status == Dream.Status.FAILED
    assert audio_dream.error_message == ERROR_MESSAGE


def test_failed_transcription_shown_on_detail_page(auth_client, user, groq_key):
    upload = SimpleUploadedFile("reve.webm", b"\x1aE\xdf\xa3" + b"0" * 4000, "audio/webm")
    with patch("dreams.services.groq.GroqClient.transcribe", side_effect=ApiError("groq", "x")):
        response = auth_client.post("/reves/nouveau/", {"audio": upload}, follow=True)
    assert Dream.objects.get(user=user).status == Dream.Status.FAILED
    assert "La transcription a échoué" in response.content.decode()


def test_text_dream_never_calls_groq(auth_client, user):
    with patch("dreams.services.groq.GroqClient.transcribe") as transcribe:
        auth_client.post(
            "/reves/nouveau/", {"text": "Je marchais seul dans une ville vide la nuit."}
        )
    transcribe.assert_not_called()
    assert Dream.objects.get(user=user).status == Dream.Status.PENDING
