"""Vues : enregistrement, historique, détail, suivi en direct, image, relance, suppression."""

import hashlib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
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
from django.views.decorators.http import require_GET, require_POST

from .forms import DreamCreateForm, DreamFilterForm
from .models import Dream
from .services import events, pipeline

# Champs volumineux inutiles dans les listes : non chargés (performance).
LIGHT_FIELDS = ("transcript", "image_prompt", "summary")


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
    """Enregistre un rêve (audio ou texte).

    Un rêve audio est transcrit immédiatement, puis l'audio est oublié : il
    n'est jamais conservé. Le récit est ensuite analysé (titre, émotions).

    Args:
        request: Requête HTTP.

    Returns:
        Le formulaire (GET), une redirection ou du JSON (POST).
    """
    # Un envoi audio seul (fetch) a un request.POST vide : on lie toujours le formulaire en POST.
    form = (
        DreamCreateForm(request.POST, request.FILES)
        if request.method == "POST"
        else DreamCreateForm()
    )

    if request.method == "POST":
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
    dream = get_object_or_404(request.user.dreams.only("id"), pk=pk)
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
