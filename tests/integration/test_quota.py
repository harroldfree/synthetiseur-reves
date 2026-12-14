"""Tests des quotas journaliers, du journal des appels API et du garde-fou budgétaire."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.utils import timezone

from dreams.models import ApiCall, Dream
from dreams.services import pipeline, quota
from dreams.services.http import CallRecord

FEAR = "J'étais poursuivi par un monstre dans le noir et j'avais très peur de tomber."


@pytest.fixture
def small_quota(settings):
    settings.DREAMS = {**settings.DREAMS, "DAILY_DREAM_QUOTA": 2}


# --- Quota journalier ----------------------------------------------------------------
def test_dreams_today_ignores_yesterday(user):
    Dream.objects.create(user=user)
    old = Dream.objects.create(user=user)
    Dream.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=1))
    assert quota.dreams_today(user) == 1


def test_create_page_shows_remaining(auth_client, user, small_quota):
    Dream.objects.create(user=user)
    content = auth_client.get("/reves/nouveau/").content.decode()
    assert "Il vous reste <strong>1</strong> rêve aujourd" in content


def test_quota_blocks_text_dream(auth_client, user, small_quota):
    for _ in range(2):
        Dream.objects.create(user=user)
    response = auth_client.post("/reves/nouveau/", {"text": FEAR}, follow=True)
    assert response.redirect_chain == [("/reves/", 302)]
    assert "Quota atteint : 2 rêves par jour" in response.content.decode()
    assert Dream.objects.filter(user=user).count() == 2


def test_quota_blocks_audio_upload_json(auth_client, user, small_quota):
    for _ in range(2):
        Dream.objects.create(user=user)
    response = auth_client.post("/reves/nouveau/", {}, HTTP_ACCEPT="application/json")
    assert response.status_code == 429
    assert "Quota atteint" in response.json()["error"]


def test_staff_bypasses_quota(auth_client, user, settings):
    settings.DREAMS = {**settings.DREAMS, "DAILY_DREAM_QUOTA": 0}
    regular = User.objects.create_user("reg")
    assert not quota.can_create_dream(regular)
    user.is_staff = True
    user.save()
    assert quota.can_create_dream(user)
    content = auth_client.get("/reves/nouveau/").content.decode()
    assert "Il vous reste" not in content
    auth_client.post("/reves/nouveau/", {"text": FEAR})
    assert Dream.objects.filter(user=user).count() == 1


# --- Coût estimé et journal des appels -----------------------------------------------------
def test_estimate_cost():
    short = CallRecord("groq", "transcription", True, 200, 100, 1)
    assert quota.estimate_cost(short, 3) == quota.estimate_cost(short, 10)  # 10 s minimum
    assert quota.estimate_cost(short, 3600) == Decimal("0.03800")
    failed = CallRecord("huggingface", "image", False, 500, 100, 1)
    assert quota.estimate_cost(failed) == 0
    image = CallRecord("huggingface", "image", True, 200, 100, 1)
    assert quota.estimate_cost(image) == Decimal("0.0040")
    free = CallRecord("pollinations", "image", True, 200, 100, 1)
    assert quota.estimate_cost(free) == 0


def test_recorder_persists_api_calls_with_cost(user):
    dream = Dream.objects.create(user=user)
    record = pipeline.make_recorder(dream.pk)
    record.audio_seconds["value"] = 3600
    record(CallRecord("groq", "transcription", True, 200, 350, 1))
    record(CallRecord("groq", "analysis", False, 500, 900, 3, "boom"))
    calls = ApiCall.objects.order_by("id")
    assert calls[0].cost_eur == Decimal("0.03800")
    assert calls[0].dream == dream
    assert calls[1].cost_eur == 0
    assert calls[1].attempts == 3
    assert calls[1].error == "boom"
    assert str(calls[1]) == "groq/analysis échec (900 ms)"


def test_recorder_never_breaks_pipeline(user):
    record = pipeline.make_recorder(999999)  # rêve inexistant : clé étrangère invalide
    with patch.object(ApiCall.objects, "create", side_effect=RuntimeError("db down")):
        record(CallRecord("groq", "analysis", True, 200, 100, 1))


def test_pipeline_records_calls(user, settings):
    settings.DREAMS = {**settings.DREAMS, "GROQ_API_KEY": "key"}
    dream = Dream.objects.create(user=user, source=Dream.Source.TEXT, transcript=FEAR)

    def fake_request(method, url, **kwargs):
        response = MagicMock(status_code=200, ok=True, headers={})
        response.json.return_value = {
            "choices": [{"message": {"content": '{"title": "La fuite", "emotions": {"peur": 1}}'}}]
        }
        return response

    with patch("dreams.services.http.requests.request", side_effect=fake_request):
        pipeline.process_dream(dream.pk)
    call = ApiCall.objects.get()
    assert (call.provider, call.operation, call.success) == ("groq", "analysis", True)
    assert call.cost_eur == Decimal("0.0010")
    assert call.dream_id == dream.pk


def test_api_calls_kept_when_dream_deleted(user):
    dream = Dream.objects.create(user=user)
    ApiCall.objects.create(provider="groq", operation="analysis", dream=dream)
    dream.delete()
    assert ApiCall.objects.get().dream is None  # le coût reste compté dans le budget


# --- Garde-fou budgétaire ------------------------------------------------------------------
def test_month_cost_counts_current_month_only(db):
    ApiCall.objects.create(provider="huggingface", operation="image", cost_eur=Decimal("2"))
    old = ApiCall.objects.create(provider="huggingface", operation="image", cost_eur=Decimal("5"))
    ApiCall.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=40))
    assert quota.month_cost() == Decimal("2")


def test_month_cost_is_cached(db):
    assert quota.month_cost() == 0
    ApiCall.objects.create(provider="huggingface", operation="image", cost_eur=Decimal("3"))
    assert quota.month_cost() == 0  # valeur en cache (60 s)
    cache.clear()
    assert quota.month_cost() == Decimal("3")


def test_budget_guard(db):
    assert quota.paid_apis_allowed()
    ApiCall.objects.create(provider="huggingface", operation="image", cost_eur=Decimal("18"))
    cache.clear()
    assert not quota.paid_apis_allowed()  # 18 € ≥ 90 % de 20 €


def test_budget_exceeded_skips_huggingface(user, settings):
    settings.DREAMS = {**settings.DREAMS, "HF_TOKEN": "hf-test"}
    ApiCall.objects.create(provider="huggingface", operation="image", cost_eur=Decimal("19"))
    dream = Dream.objects.create(user=user, source=Dream.Source.TEXT, transcript=FEAR)
    with patch("dreams.services.images.hf_generate") as hf:
        pipeline.process_dream(dream.pk)
    hf.assert_not_called()
    dream.refresh_from_db()
    assert dream.status == Dream.Status.DONE
    assert dream.image_source == "local"


def test_api_call_admin_list(client, user, db):
    user.is_staff = user.is_superuser = True
    user.save()
    client.force_login(user)
    ApiCall.objects.create(provider="groq", operation="analysis", latency_ms=120)
    response = client.get("/admin/dreams/apicall/")
    assert response.status_code == 200
    assert "groq" in response.content.decode()


def test_api_call_admin_is_read_only(client, user, db):
    user.is_staff = user.is_superuser = True
    user.save()
    client.force_login(user)
    call = ApiCall.objects.create(provider="groq", operation="analysis", latency_ms=120)
    assert client.get("/admin/dreams/apicall/add/").status_code == 403
    response = client.post(f"/admin/dreams/apicall/{call.pk}/change/", {"provider": "huggingface"})
    assert response.status_code == 403
    call.refresh_from_db()
    assert call.provider == "groq"
    assert client.get(f"/admin/dreams/apicall/{call.pk}/change/").status_code == 200
