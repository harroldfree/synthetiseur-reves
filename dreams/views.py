"""Vues : enregistrement, historique, détail, suivi en direct, image, relance, tableau de bord."""

import hashlib
import statistics
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import (
    FileResponse,
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseNotModified,
    JsonResponse,
    StreamingHttpResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .emotions import EMOTIONS, mood_score
from .forms import DreamCreateForm, DreamFilterForm
from .models import ApiCall, Dream
from .prometheus import quantile
from .services import events, pipeline
from .services.cache import stats_key
from .services.quota import can_create_dream, dreams_today, month_cost

# Champs volumineux inutiles dans les listes : non chargés (performance).
LIGHT_FIELDS = ("transcript", "image_prompt", "summary")
# Nombre maximal de rêves affichés sur la courbe de météo émotionnelle.
MOOD_POINTS = 60


def _wants_json(request: HttpRequest) -> bool:
    """Indique si le client attend une réponse JSON (appel ``fetch``).

    Args:
        request: Requête HTTP.

    Returns:
        ``True`` si l'en-tête ``Accept`` demande du JSON.
    """
    return "application/json" in request.headers.get("Accept", "")


@login_required
def dream_list(request: HttpRequest) -> HttpResponse:
    """Historique des rêves de l'utilisateur, filtrable et paginé.

    Args:
        request: Requête HTTP.

    Returns:
        La page d'historique.
    """
    form = DreamFilterForm(request.GET or None)
    queryset = form.filter(request.user.dreams.defer(*LIGHT_FIELDS))
    page = Paginator(queryset, 12).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    return render(
        request,
        "dreams/list.html",
        {"form": form, "page": page, "querystring": params.urlencode()},
    )


@login_required
def dream_create(request: HttpRequest) -> HttpResponse:
    """Enregistre un rêve (audio ou texte) et lance son traitement en arrière-plan.

    Le quota journalier est vérifié avant tout enregistrement. L'audio n'est
    jamais conservé : seul le texte transcrit est gardé.

    Args:
        request: Requête HTTP.

    Returns:
        Le formulaire (GET), une redirection ou du JSON (POST).
    """
    quota = settings.DREAMS["DAILY_DREAM_QUOTA"]
    remaining = None if request.user.is_staff else max(quota - dreams_today(request.user), 0)
    # Un envoi audio seul (fetch) a un request.POST vide : on lie toujours le formulaire en POST.
    form = (
        DreamCreateForm(request.POST, request.FILES)
        if request.method == "POST"
        else DreamCreateForm()
    )

    if request.method == "POST":
        if not can_create_dream(request.user):
            message = f"Quota atteint : {quota} rêves par jour. Revenez demain !"
            if _wants_json(request):
                return JsonResponse({"error": message}, status=429)
            messages.warning(request, message)
            return redirect("dreams:list")
        if not form.is_valid():
            if _wants_json(request):
                errors = [e for errs in form.errors.values() for e in errs]
                return JsonResponse({"error": " ".join(errors)}, status=400)
        else:
            audio_file = form.cleaned_data.get("audio")
            dream = Dream.objects.create(
                user=request.user,
                source=Dream.Source.AUDIO if audio_file else Dream.Source.TEXT,
                transcript="" if audio_file else form.cleaned_data["text"],
            )
            audio_bytes = audio_file.read() if audio_file else None
            filename = audio_file.name if audio_file else "texte.txt"
            pipeline.submit(dream, audio_bytes, filename)
            if _wants_json(request):
                return JsonResponse({"id": dream.pk, "url": dream.get_absolute_url()}, status=201)
            return redirect(dream)

    return render(
        request,
        "dreams/create.html",
        {
            "form": form,
            "remaining": remaining,
            "max_seconds": settings.DREAMS["MAX_AUDIO_SECONDS"],
            "max_mb": settings.MAX_AUDIO_MB,
        },
    )


@login_required
def dream_detail(request: HttpRequest, pk: int) -> HttpResponse:
    """Page de détail d'un rêve.

    Args:
        request: Requête HTTP.
        pk: Identifiant du rêve.

    Returns:
        La page de détail (404 si le rêve appartient à un autre utilisateur).
    """
    dream = get_object_or_404(request.user.dreams, pk=pk)
    return render(request, "dreams/detail.html", {"dream": dream})


@login_required
@require_GET
def dream_status(request: HttpRequest, pk: int) -> HttpResponse:
    """Fragment HTML de suivi du traitement (rafraîchi par HTMX).

    Quand le traitement est terminé, l'en-tête ``HX-Refresh`` recharge la page
    pour afficher le résultat complet.

    Args:
        request: Requête HTTP.
        pk: Identifiant du rêve.

    Returns:
        Le fragment de statut.
    """
    dream = get_object_or_404(
        request.user.dreams.only("id", "status", "error_message", "updated_at"), pk=pk
    )
    response = render(request, "dreams/_status.html", {"dream": dream})
    if not dream.is_processing:
        response["HX-Refresh"] = "true"
    return response


@login_required
@require_GET
def dream_image(request: HttpRequest, pk: int) -> HttpResponse:
    """Sert l'image d'un rêve, avec cache navigateur.

    L'image passe par Django pour vérifier que l'utilisateur en est le
    propriétaire ; l'ETag et le cache navigateur évitent de la retransférer.

    Args:
        request: Requête HTTP.
        pk: Identifiant du rêve.

    Returns:
        L'image, un 304 si elle est déjà en cache, ou 404.
    """
    dream = get_object_or_404(request.user.dreams.only("id", "image", "image_mime"), pk=pk)
    if not dream.image:
        return HttpResponse(status=404)
    etag = f'"{hashlib.md5(dream.image.name.encode(), usedforsecurity=False).hexdigest()}"'
    if request.headers.get("If-None-Match") == etag:
        return HttpResponseNotModified()
    try:
        handle = dream.image.open("rb")
    except (FileNotFoundError, OSError):
        return HttpResponse(status=404)
    response = FileResponse(handle, content_type=dream.image_mime or "image/webp")
    response["ETag"] = etag
    response["Cache-Control"] = "private, max-age=604800, immutable"
    return response


async def dream_events(request: HttpRequest, pk: int) -> HttpResponse:
    """Flux Server-Sent Events de l'avancement d'un rêve (vue asynchrone).

    Une connexion ouverte ne bloque aucun thread : le serveur ASGI peut en
    tenir des milliers. Le navigateur se reconnecte seul en cas de coupure.

    Args:
        request: Requête HTTP.
        pk: Identifiant du rêve.

    Returns:
        Une réponse ``text/event-stream``.
    """
    user = await request.auser()
    if not user.is_authenticated:
        return HttpResponse(status=401)
    dream = (
        await Dream.objects.filter(user=user, pk=pk).only("id", "status", "error_message").afirst()
    )
    if dream is None:
        raise Http404
    initial = events.event_payload(
        dream.status, dream.get_status_display(), dream.progress, dream.error_message
    )
    redis_url = f"{settings.REDIS_URL}/2" if settings.REDIS_URL else ""
    response = StreamingHttpResponse(
        events.stream_events(redis_url, dream.pk, initial), content_type="text/event-stream"
    )
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"  # désactive la mise en tampon d'un éventuel proxy
    response["Content-Encoding"] = "identity"  # empêche GZip de retenir les événements
    return response


@login_required
@require_POST
def dream_delete(request: HttpRequest, pk: int) -> HttpResponse:
    """Supprime un rêve de l'utilisateur.

    Args:
        request: Requête HTTP.
        pk: Identifiant du rêve.

    Returns:
        Une redirection vers l'historique.
    """
    # Chargement complet : le signal post_delete lit user_id et image après la suppression ;
    # un champ différé (.only) serait relu en base, où la ligne n'existe plus (erreur 500).
    dream = get_object_or_404(request.user.dreams, pk=pk)
    dream.delete()
    messages.success(request, "Rêve supprimé.")
    return redirect("dreams:list")


@login_required
@require_POST
def dream_retry(request: HttpRequest, pk: int) -> HttpResponse:
    """Relance l'analyse d'un rêve dont le texte est disponible.

    Args:
        request: Requête HTTP.
        pk: Identifiant du rêve.

    Returns:
        Une redirection vers le détail du rêve.
    """
    dream = get_object_or_404(request.user.dreams, pk=pk)
    if not dream.transcript:
        messages.error(request, "L'audio n'est pas conservé : enregistrez à nouveau ce rêve.")
        return redirect(dream)
    dream.status = Dream.Status.PENDING
    dream.error_message = ""
    dream.save(update_fields=["status", "error_message", "updated_at"])
    pipeline.submit(dream)
    return redirect(dream)


def compute_dashboard(queryset) -> dict:
    """Calcule les statistiques du tableau de bord.

    Args:
        queryset: Rêves terminés et déjà filtrés.

    Returns:
        Un dictionnaire de KPIs et de séries prêtes pour Chart.js.
    """
    queryset = queryset.order_by()  # supprime l'ordre par défaut qui fausserait le GROUP BY
    total = queryset.count()
    by_emotion = dict(
        queryset.values_list("emotion").annotate(n=Count("id")).values_list("emotion", "n")
    )
    ordered = sorted(by_emotion.items(), key=lambda item: item[1], reverse=True)
    dominant_code = ordered[0][0] if ordered else None

    intensity: dict[str, list[float]] = defaultdict(list)
    weekday = Counter()
    weeks = set()
    mood = []
    for created_at, emotion, scores, title in queryset.order_by("created_at").values_list(
        "created_at", "emotion", "emotion_scores", "title"
    ):
        local = timezone.localtime(created_at)
        weekday[local.weekday()] += 1
        weeks.add(local.isocalendar()[:2])
        for code in EMOTIONS:
            intensity[code].append(float((scores or {}).get(code, 0)))
        meta = EMOTIONS.get(emotion) or EMOTIONS["neutre"]
        mood.append(
            {
                "date": local.date().isoformat(),
                "score": mood_score(scores),
                "title": title or "Rêve sans titre",
                "emotion": f"{meta.emoji} {meta.label}",
                "color": meta.color,
            }
        )
    mood = mood[-MOOD_POINTS:]
    window = 3
    trend = [
        round(statistics.fmean(p["score"] for p in mood[max(0, i - window + 1) : i + 1]))
        for i in range(len(mood))
    ]

    emotions_present = [code for code, _ in ordered]
    return {
        "total": total,
        "dominant": EMOTIONS.get(dominant_code) if dominant_code else None,
        "per_week": round(total / max(len(weeks), 1), 1),
        "distinct": len(by_emotion),
        "chart": {
            "donut": {
                "labels": [EMOTIONS[c].label for c in emotions_present],
                "values": [by_emotion[c] for c in emotions_present],
                "colors": [EMOTIONS[c].color for c in emotions_present],
            },
            "mood": {"points": mood, "trend": trend},
            "radar": {
                "labels": [m.label for c, m in EMOTIONS.items() if c != "neutre"],
                "values": [
                    round(statistics.fmean(intensity[c]) * 100, 1) if intensity[c] else 0
                    for c in EMOTIONS
                    if c != "neutre"
                ],
            },
            "weekday": {
                "labels": ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"],
                "values": [weekday[i] for i in range(7)],
            },
        },
    }


@login_required
def dashboard(request: HttpRequest) -> HttpResponse:
    """Tableau de bord : fréquences, émotions dominantes, évolution.

    Les statistiques sont mises en cache par utilisateur et par filtre, et
    invalidées automatiquement dès qu'un rêve est ajouté, terminé ou supprimé.

    Args:
        request: Requête HTTP.

    Returns:
        La page du tableau de bord.
    """
    form = DreamFilterForm(request.GET or None)
    key = stats_key(request.user.pk, request.GET.urlencode())
    stats = cache.get(key)
    if stats is None:
        queryset = form.filter(
            request.user.dreams.filter(status=Dream.Status.DONE).defer(*LIGHT_FIELDS)
        )
        stats = compute_dashboard(queryset)
        stats["dominant"] = stats["dominant"].code if stats["dominant"] else None
        cache.set(key, stats, settings.DREAMS["DASHBOARD_CACHE_SECONDS"])
    context = {**stats, "dominant": EMOTIONS.get(stats["dominant"]) if stats["dominant"] else None}
    return render(request, "dreams/dashboard.html", {"form": form, **context})


@staff_member_required
def monitoring(request: HttpRequest) -> HttpResponse:
    """Monitoring des APIs IA : taux de succès, latences, coût du mois.

    Args:
        request: Requête HTTP.

    Returns:
        La page de monitoring (réservée aux administrateurs).
    """
    since = timezone.now() - timedelta(days=7)
    calls = ApiCall.objects.filter(created_at__gte=since).values_list(
        "provider", "operation", "success", "latency_ms"
    )
    grouped: dict[tuple, list] = defaultdict(list)
    for provider, operation, success, latency in calls:
        grouped[(provider, operation)].append((success, latency))
    rows = []
    for (provider, operation), items in sorted(grouped.items()):
        latencies = [latency for ok, latency in items if ok]
        rows.append(
            {
                "provider": provider,
                "operation": operation,
                "count": len(items),
                "success_rate": round(100 * sum(ok for ok, _ in items) / len(items), 1),
                "p50": int(quantile(latencies, 0.5)),
                "p95": int(quantile(latencies, 0.95)),
            }
        )
    dreams = Dream.objects.filter(created_at__gte=since, status=Dream.Status.DONE).values_list(
        "timings", flat=True
    )
    totals = [sum(t.values()) for t in dreams if t]
    budget = Decimal(str(settings.DREAMS["MONTHLY_BUDGET_EUR"]))
    cost = month_cost()
    return render(
        request,
        "dreams/monitoring.html",
        {
            "rows": rows,
            "pipeline_p50": int(quantile(totals, 0.5)),
            "pipeline_p95": int(quantile(totals, 0.95)),
            "dream_count": len(totals),
            "failed": Dream.objects.filter(
                created_at__gte=since, status=Dream.Status.FAILED
            ).count(),
            "month_cost": cost,
            "budget": budget,
            "budget_pct": round(float(cost / budget * 100), 2) if budget else 0,
            "recent_errors": ApiCall.objects.filter(success=False).order_by("-created_at")[:10],
        },
    )
