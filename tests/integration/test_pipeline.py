"""Tests du pipeline : transcription, analyse, image, en arrière-plan et en temps réel."""

import io
import threading
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.utils import timezone
from PIL import Image

from dreams.models import Dream
from dreams.services import pipeline
from dreams.services.groq import Transcription
from dreams.services.http import ApiError, QuotaExceededError
from dreams.tasks import cleanup_stuck_dreams, process_dream_task

FEAR_TEXT = "J'étais poursuivi par un monstre dans un couloir noir et j'avais très peur."
LLM_ANSWER = {
    "title": "Le couloir sans fin",
    "summary": "Une poursuite angoissante dans un couloir.",
    "emotions": {"peur": 0.8, "confusion": 0.2},
    "image_prompt": "A dark endless corridor, dreamlike",
}


def _png_bytes() -> bytes:
    """Petite image PNG valide, comme en renverrait un fournisseur."""
    buffer = io.BytesIO()
    Image.new("RGB", (64, 64), (40, 20, 80)).save(buffer, format="PNG")
    return buffer.getvalue()


def _groq_mock():
    groq = MagicMock()
    groq.transcribe.return_value = Transcription(FEAR_TEXT, duration=30.0)
    groq.chat_json.return_value = LLM_ANSWER
    return groq


@pytest.fixture
def text_dream(user):
    return Dream.objects.create(user=user, source=Dream.Source.TEXT, transcript=FEAR_TEXT)


def _run(dream, *args):
    pipeline.process_dream(dream.pk, *args)
    dream.refresh_from_db()
    return dream


# --- Étapes du traitement ------------------------------------------------------
def test_audio_dream_full_pipeline(user):
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    with patch.object(pipeline, "build_groq_client", return_value=_groq_mock()):
        _run(dream, b"audio", "reve.webm")
    assert dream.status == Dream.Status.DONE
    assert dream.transcript == FEAR_TEXT
    assert dream.audio_duration == 30.0
    assert dream.title == "Le couloir sans fin"
    assert dream.emotion == "peur"
    assert dream.emotion_scores == {"peur": 0.8, "confusion": 0.2}
    assert dream.analysis_source == "groq"
    assert dream.image_prompt.startswith("A dark")
    assert dream.has_image and dream.image_source == "local"
    assert set(dream.timings) == {"transcription_ms", "analysis_ms", "image_ms"}


def test_llm_down_falls_back_to_lexicon(text_dream):
    groq = _groq_mock()
    groq.chat_json.side_effect = ApiError("groq", "down")
    with patch.object(pipeline, "build_groq_client", return_value=groq):
        _run(text_dream)
    assert text_dream.status == Dream.Status.DONE
    assert text_dream.analysis_source == "lexique"
    assert text_dream.emotion == "peur"


def test_text_dream_without_key_uses_lexicon(text_dream):
    _run(text_dream)
    assert text_dream.status == Dream.Status.DONE
    assert text_dream.analysis_source == "lexique"
    assert text_dream.has_image


def test_text_dream_never_transcribed(text_dream):
    groq = _groq_mock()
    with patch.object(pipeline, "build_groq_client", return_value=groq):
        _run(text_dream)
    groq.transcribe.assert_not_called()
    assert "transcription_ms" not in text_dream.timings


def test_huggingface_used_with_token(text_dream, settings):
    settings.DREAMS = {**settings.DREAMS, "HF_TOKEN": "hf-test"}
    with patch("dreams.services.images.hf_generate", return_value=_png_bytes()) as hf:
        _run(text_dream)
    assert hf.call_args.kwargs["token"] == "hf-test"
    assert text_dream.image_source == "huggingface"
    assert text_dream.image_source_label.startswith("FLUX.1-schnell")


def test_fake_mode_needs_no_api(user, settings):
    settings.DREAMS = {**settings.DREAMS, "AI_MODE": "fake", "HF_TOKEN": "hf-test"}
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    with patch("dreams.services.images.hf_generate") as hf:
        _run(dream, b"audio")
    hf.assert_not_called()
    assert dream.status == Dream.Status.DONE
    assert dream.transcript == pipeline.FAKE_TRANSCRIPT
    assert dream.image_source == "local"


# --- Erreurs : statut « échec » et message clair ---------------------------------
def test_transcription_failure_marks_failed(user):
    groq = _groq_mock()
    groq.transcribe.side_effect = ApiError("groq", "500")
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    with patch.object(pipeline, "build_groq_client", return_value=groq):
        _run(dream, b"audio")
    groq.chat_json.assert_not_called()
    assert dream.status == Dream.Status.FAILED
    assert "transcription a échoué" in dream.error_message
    assert dream.title == "" and not dream.image


def test_quota_error_message(user):
    groq = _groq_mock()
    groq.transcribe.side_effect = QuotaExceededError("groq", "429", 429)
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    with patch.object(pipeline, "build_groq_client", return_value=groq):
        _run(dream, b"audio")
    assert dream.status == Dream.Status.FAILED
    assert "saturé" in dream.error_message


def test_missing_key_fails_gracefully(user):
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    _run(dream, b"audio")
    assert dream.status == Dream.Status.FAILED


def test_unexpected_crash_is_caught(text_dream):
    with patch.object(pipeline, "analyze", side_effect=RuntimeError("boom")):
        _run(text_dream)
    assert text_dream.status == Dream.Status.FAILED
    assert "inattendue" in text_dream.error_message


def test_missing_dream_is_ignored(db):
    pipeline.process_dream(999999)


def test_build_groq_client(settings):
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": ""}
    assert pipeline.build_groq_client() is None
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": "key", "GROQ_REASONING_EFFORT": "medium"}
    client = pipeline.build_groq_client()
    assert client.api_key == "key"
    assert client.reasoning_effort == "medium"


# --- Modes d'exécution -------------------------------------------------------------
def test_submit_sync_mode_processes_immediately(text_dream):
    pipeline.submit(text_dream)
    text_dream.refresh_from_db()
    assert text_dream.status == Dream.Status.DONE


def test_submit_thread_mode_uses_executor(settings, user):
    settings.DREAMS = {**settings.DREAMS, "PIPELINE_MODE": "thread"}
    dream = Dream.objects.create(user=user)
    executor = MagicMock()
    with patch.object(pipeline, "get_executor", return_value=executor):
        pipeline.submit(dream, b"audio", "a.webm")
    executor.submit.assert_called_once_with(pipeline._run_in_thread, dream.pk, b"audio", "a.webm")


@pytest.mark.django_db(transaction=True)
def test_run_in_thread_processes_dream(text_dream):
    # Vrai thread, comme en production : il ouvre puis ferme sa propre connexion
    # à la base (avec PostgreSQL, fermer celle du test interromprait sa transaction).
    worker = threading.Thread(target=pipeline._run_in_thread, args=(text_dream.pk, None, "t.txt"))
    worker.start()
    worker.join(timeout=60)
    text_dream.refresh_from_db()
    assert text_dream.status == Dream.Status.DONE


def test_get_executor_is_singleton():
    assert pipeline.get_executor() is pipeline.get_executor()


def test_submit_celery_mode_stores_audio_and_enqueues(settings, user):
    settings.DREAMS = {**settings.DREAMS, "PIPELINE_MODE": "celery"}
    dream = Dream.objects.create(user=user)
    with patch.object(process_dream_task, "delay") as delay:
        pipeline.submit(dream, b"audio-bytes", "reve.webm")
    dream_id, key, filename = delay.call_args.args
    assert dream_id == dream.pk
    assert key.startswith("tmp/audio/") and key.endswith(".webm")
    assert default_storage.open(key).read() == b"audio-bytes"
    assert filename == "reve.webm"


def test_submit_celery_mode_text_dream_has_no_audio(settings, text_dream):
    settings.DREAMS = {**settings.DREAMS, "PIPELINE_MODE": "celery"}
    with patch.object(process_dream_task, "delay") as delay:
        pipeline.submit(text_dream)
    assert delay.call_args.args[1] is None


def test_task_processes_and_deletes_temp_audio(user, settings):
    settings.DREAMS = {**settings.DREAMS, "AI_MODE": "fake"}
    dream = Dream.objects.create(user=user, source=Dream.Source.AUDIO)
    key = pipeline.store_temp_audio(b"x" * 2000, "reve.webm")
    process_dream_task(dream.pk, key, "reve.webm")
    dream.refresh_from_db()
    assert dream.status == Dream.Status.DONE
    assert not default_storage.exists(key)


# --- Rêves bloqués ------------------------------------------------------------------
def test_cleanup_stuck_dreams(user):
    stuck = Dream.objects.create(user=user, status=Dream.Status.ANALYZING)
    fresh = Dream.objects.create(user=user, status=Dream.Status.ANALYZING)
    Dream.objects.filter(pk=stuck.pk).update(updated_at=timezone.now() - timedelta(hours=1))
    assert cleanup_stuck_dreams() == 1
    stuck.refresh_from_db()
    fresh.refresh_from_db()
    assert stuck.status == Dream.Status.FAILED
    assert "relancer" in stuck.error_message
    assert fresh.status == Dream.Status.ANALYZING


def test_cleanup_purges_old_temp_audio(user, settings):
    key = pipeline.store_temp_audio(b"x", "reve.webm")
    settings.DREAMS = {**settings.DREAMS, "STUCK_AFTER_MINUTES": -1}  # tout est « ancien »
    cleanup_stuck_dreams()
    assert not default_storage.exists(key)


# --- Temps réel -------------------------------------------------------------------
def test_pipeline_publishes_each_step(settings, text_dream):
    settings.REDIS_URL = "redis://redis:6379"
    with patch("dreams.services.events.publish") as publish:
        pipeline.process_dream(text_dream.pk)
    statuses = [call.args[2]["status"] for call in publish.call_args_list]
    assert statuses == ["analyzing", "imaging", "done"]
    assert publish.call_args.args[0] == "redis://redis:6379/2"


def test_ensure_bucket_without_s3(capsys):
    call_command("ensure_bucket")
    assert "stockage local" in capsys.readouterr().out
