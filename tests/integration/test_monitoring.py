"""Tests du monitoring : endpoint /metrics (Prometheus) et page Monitoring."""

import pytest

from dreams.models import ApiCall, Dream


@pytest.fixture
def done_dream(user):
    return Dream.objects.create(
        user=user,
        source=Dream.Source.TEXT,
        status=Dream.Status.DONE,
        emotion="peur",
        timings={"analysis": 400, "image": 600},
    )


@pytest.fixture
def metrics_token(settings):
    settings.DREAMS = {**settings.DREAMS, "METRICS_TOKEN": "s3cret"}
    return "s3cret"


# --- /metrics -----------------------------------------------------------------
def test_metrics_disabled_without_token(client, db, settings):
    settings.DREAMS = {**settings.DREAMS, "METRICS_TOKEN": ""}
    assert client.get("/metrics").status_code == 404


def test_metrics_rejects_missing_or_bad_token(client, db, metrics_token):
    assert client.get("/metrics").status_code == 401
    assert client.get("/metrics", HTTP_AUTHORIZATION="Bearer wrong").status_code == 401


def test_metrics_exposes_business_and_api_metrics(client, done_dream, metrics_token):
    ApiCall.objects.create(provider="groq", operation="analysis", latency_ms=200, cost_eur="0.001")
    response = client.get("/metrics", HTTP_AUTHORIZATION=f"Bearer {metrics_token}")
    body = response.content.decode()
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/plain; version=0.0.4")
    assert 'reves_dreams{status="done"} 1' in body
    assert 'reves_dreams_by_emotion{emotion="peur"} 1' in body
    assert 'reves_api_calls_total{operation="analysis",provider="groq",success="true"} 1' in body
    assert 'reves_api_latency_ms{operation="analysis",provider="groq",quantile="0.95"} 200' in body
    assert 'reves_pipeline_duration_ms{quantile="0.5"} 1000' in body
    assert "reves_api_cost_month_eur 0.001" in body
    assert "reves_users 1" in body


def test_metrics_are_cached(client, done_dream, metrics_token):
    auth = {"HTTP_AUTHORIZATION": f"Bearer {metrics_token}"}
    client.get("/metrics", **auth)
    Dream.objects.create(user=done_dream.user, source=Dream.Source.TEXT)
    body = client.get("/metrics", **auth).content.decode()
    assert 'reves_dreams{status="pending"}' not in body


def test_metrics_get_only(client, db, metrics_token):
    response = client.post("/metrics", HTTP_AUTHORIZATION=f"Bearer {metrics_token}")
    assert response.status_code == 405


# --- Page Monitoring ------------------------------------------------------------
def test_monitoring_requires_staff(auth_client):
    response = auth_client.get("/reves/monitoring/")
    assert response.status_code == 302
    assert "/admin/login/" in response["Location"]


def test_monitoring_page(auth_client, user, done_dream):
    user.is_staff = True
    user.save()
    ApiCall.objects.create(provider="groq", operation="analysis", latency_ms=120, cost_eur="2")
    ApiCall.objects.create(provider="groq", operation="analysis", success=False, error="boom")
    response = auth_client.get("/reves/monitoring/")
    assert response.status_code == 200
    row = response.context["rows"][0]
    assert row["count"] == 2
    assert row["success_rate"] == 50.0
    assert row["p50"] == 120
    assert response.context["dream_count"] == 1
    assert response.context["pipeline_p50"] == 1000
    assert response.context["budget_pct"] == 10.0
    content = response.content.decode()
    assert "boom" in content
    assert "Rêves terminés" in content
    assert "10,00 % de 20 €" in content
    assert 'style="width: 10.0%"' in content
    assert "Monitoring" in content


def test_monitoring_link_only_for_staff(auth_client, user):
    assert "/reves/monitoring/" not in auth_client.get("/reves/").content.decode()
    user.is_staff = True
    user.save()
    assert "/reves/monitoring/" in auth_client.get("/reves/").content.decode()
