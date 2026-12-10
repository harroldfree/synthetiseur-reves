"""Endpoint ``/metrics`` lu par Prometheus."""

import hmac
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Count
from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET

from .models import ApiCall, Dream
from .prometheus import Metric, quantile, render
from .services.quota import month_cost

CACHE_KEY = "metrics:body"


def collect() -> list[Metric]:
    """Calcule les métriques métier et techniques depuis la base.

    Returns:
        La liste des métriques.
    """
    now = timezone.now()
    hour_ago = now - timedelta(hours=1)
    day_ago = now - timedelta(days=1)

    dreams = Metric("reves_dreams", "gauge", "Nombre de rêves par statut")
    for status, count in Dream.objects.order_by().values_list("status").annotate(n=Count("id")):
        dreams.add(count, status=status)

    created = Metric("reves_dreams_created_last_hour", "gauge", "Rêves créés sur la dernière heure")
    created.add(Dream.objects.filter(created_at__gte=hour_ago).count())

    emotions = Metric("reves_dreams_by_emotion", "gauge", "Rêves terminés par émotion dominante")
    for emotion, count in (
        Dream.objects.filter(status=Dream.Status.DONE)
        .order_by()
        .values_list("emotion")
        .annotate(n=Count("id"))
    ):
        emotions.add(count, emotion=emotion or "inconnue")

    calls = Metric("reves_api_calls_total", "counter", "Appels aux APIs IA")
    for provider, operation, success, count in (
        ApiCall.objects.order_by()
        .values_list("provider", "operation", "success")
        .annotate(n=Count("id"))
    ):
        calls.add(count, provider=provider, operation=operation, success=str(success).lower())

    latency = Metric(
        "reves_api_latency_ms", "gauge", "Latence des appels API réussis (dernière heure)"
    )
    grouped: dict[tuple[str, str], list[float]] = {}
    for provider, operation, ms in ApiCall.objects.filter(
        created_at__gte=hour_ago, success=True
    ).values_list("provider", "operation", "latency_ms"):
        grouped.setdefault((provider, operation), []).append(ms)
    for (provider, operation), values in grouped.items():
        for q in (0.5, 0.95):
            latency.add(
                quantile(values, q), provider=provider, operation=operation, quantile=str(q)
            )

    pipeline = Metric(
        "reves_pipeline_duration_ms", "gauge", "Durée totale du traitement d'un rêve (24 h)"
    )
    totals = [
        float(sum(t.values()))
        for t in Dream.objects.filter(
            created_at__gte=day_ago, status=Dream.Status.DONE
        ).values_list("timings", flat=True)
        if t
    ]
    for q in (0.5, 0.95):
        pipeline.add(quantile(totals, q), quantile=str(q))

    cost = Metric("reves_api_cost_month_eur", "gauge", "Coût API estimé du mois en cours")
    cost.add(float(month_cost()))
    budget = Metric("reves_api_budget_eur", "gauge", "Budget API mensuel")
    budget.add(settings.DREAMS["MONTHLY_BUDGET_EUR"])
    users = Metric("reves_users", "gauge", "Nombre d'utilisateurs inscrits")
    users.add(get_user_model().objects.count())
    return [dreams, created, emotions, calls, latency, pipeline, cost, budget, users]


@require_GET
def metrics(request: HttpRequest) -> HttpResponse:
    """Expose les métriques au format Prometheus, protégées par jeton.

    Args:
        request: Requête HTTP (en-tête ``Authorization: Bearer <METRICS_TOKEN>``).

    Returns:
        Le texte des métriques ; 404 si l'endpoint est désactivé, 401 sans jeton valide.

    Raises:
        Http404: Si ``METRICS_TOKEN`` n'est pas configuré.
    """
    token = settings.DREAMS["METRICS_TOKEN"]
    if not token:
        raise Http404
    provided = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not hmac.compare_digest(provided, token):
        return HttpResponse(status=401)
    body = cache.get(CACHE_KEY)
    if body is None:
        body = render(collect())
        cache.set(CACHE_KEY, body, 10)  # protège la base si plusieurs scrapers
    return HttpResponse(body, content_type="text/plain; version=0.0.4; charset=utf-8")
