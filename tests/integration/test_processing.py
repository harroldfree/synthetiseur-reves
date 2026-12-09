"""Tests du traitement d'un rêve à l'envoi : transcription puis analyse."""

from unittest.mock import patch

import pytest

from dreams.models import Dream
from dreams.services.groq import Transcription
from dreams.services.http import ApiError
from dreams.services.processing import analyze_dream, process_dream

FEAR_TEXT = "J'étais poursuivi par un monstre dans un couloir noir et j'avais très peur."
LLM_ANSWER = {
    "title": "Le couloir sans fin",
    "summary": "Une poursuite angoissante dans un couloir.",
    "emotions": {"peur": 0.8, "confusion": 0.2},
    "image_prompt": "A dark endless corridor, dreamlike",
}


@pytest.fixture
def groq_key(settings):
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": "test-key"}


@pytest.fixture
def text_dream(user):
    return Dream.objects.create(user=user, source=Dream.Source.TEXT, transcript=FEAR_TEXT)


def test_llm_analysis(text_dream, groq_key):
    with patch("dreams.services.groq.GroqClient.chat_json", return_value=LLM_ANSWER):
        analyze_dream(text_dream)
    text_dream.refresh_from_db()
    assert text_dream.status == Dream.Status.DONE
    assert text_dream.title == "Le couloir sans fin"
    assert text_dream.summary.startswith("Une poursuite")
    assert text_dream.emotion == "peur"
    assert text_dream.emotion_scores == {"peur": 0.8, "confusion": 0.2}
    assert text_dream.analysis_source == "groq"
    assert text_dream.image_prompt.startswith("A dark")
    assert "analysis_ms" in text_dream.timings


def test_llm_down_falls_back_to_lexicon(text_dream, groq_key):
    with patch("dreams.services.groq.GroqClient.chat_json", side_effect=ApiError("groq", "down")):
        analyze_dream(text_dream)
    text_dream.refresh_from_db()
    assert text_dream.status == Dream.Status.DONE
    assert text_dream.analysis_source == "lexique"
    assert text_dream.emotion == "peur"
    assert text_dream.title


def test_without_api_key_uses_lexicon(text_dream):
    analyze_dream(text_dream)
    text_dream.refresh_from_db()
    assert text_dream.status == Dream.Status.DONE
    assert text_dream.analysis_source == "lexique"


def test_audio_is_transcribed_then_analyzed(user, groq_key):
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    with (
        patch(
            "dreams.services.groq.GroqClient.transcribe",
            return_value=Transcription(FEAR_TEXT, duration=6.0),
        ),
        patch("dreams.services.groq.GroqClient.chat_json", return_value=LLM_ANSWER),
    ):
        process_dream(dream, b"audio", "reve.webm")
    dream.refresh_from_db()
    assert dream.transcript == FEAR_TEXT
    assert dream.status == Dream.Status.DONE
    assert set(dream.timings) == {"transcription_ms", "analysis_ms"}


def test_failed_transcription_skips_analysis(user, groq_key):
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    with (
        patch("dreams.services.groq.GroqClient.transcribe", side_effect=ApiError("groq", "x")),
        patch("dreams.services.groq.GroqClient.chat_json") as chat,
    ):
        process_dream(dream, b"audio", "reve.webm")
    chat.assert_not_called()
    dream.refresh_from_db()
    assert dream.status == Dream.Status.FAILED
    assert dream.title == ""


def test_detail_shows_analysis(auth_client, text_dream, groq_key):
    with patch("dreams.services.groq.GroqClient.chat_json", return_value=LLM_ANSWER):
        analyze_dream(text_dream)
    Dream.objects.filter(pk=text_dream.pk).update(timings={"analysis_ms": 850})
    content = auth_client.get(f"/reves/{text_dream.pk}/").content.decode()
    assert "Le couloir sans fin" in content
    assert "Émotions détectées" in content
    assert "80 %" in content
    assert "Traité en 850 ms" in content
