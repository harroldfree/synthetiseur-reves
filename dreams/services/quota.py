"""Quotas utilisateurs et garde-fou budgétaire (budget API ≤ 20 €)."""

from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.db.models import Sum
from django.utils import timezone

from .http import CallRecord

# Coûts estimés par appel réussi, en euros (tarifs publics, arrondis à la hausse).
# Groq Whisper turbo : 0,04 $/h d'audio, minimum 10 s facturées par requête.
GROQ_STT_EUR_PER_SECOND = Decimal("0.04") / Decimal(3600) * Decimal("0.95")
COST_PER_CALL_EUR = {
    ("groq", "analysis"): Decimal("0.0010"),
    ("huggingface", "image"): Decimal("0.0040"),
    ("pollinations", "image"): Decimal("0"),
}
MONTH_COST_CACHE_KEY = "dreams:month_cost"


def estimate_cost(record: CallRecord, audio_seconds: float | None = None) -> Decimal:
    """Estime le coût d'un appel API.

    Args:
        record: Trace de l'appel.
        audio_seconds: Durée de l'audio pour une transcription.

    Returns:
        Le coût estimé en euros (0 si l'appel a échoué).
    """
    if not record.success:
        return Decimal("0")
    if (record.provider, record.operation) == ("groq", "transcription"):
        seconds = max(Decimal(str(audio_seconds or 60)), Decimal(10))
        return (seconds * GROQ_STT_EUR_PER_SECOND).quantize(Decimal("0.00001"))
    return COST_PER_CALL_EUR.get((record.provider, record.operation), Decimal("0"))


def dreams_today(user) -> int:
    """Compte les rêves créés aujourd'hui par un utilisateur.

    Args:
        user: Utilisateur.

    Returns:
        Le nombre de rêves créés depuis minuit (heure locale).
    """
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    return user.dreams.filter(created_at__gte=start).count()


def can_create_dream(user) -> bool:
    """Vérifie le quota journalier de l'utilisateur.

    Args:
        user: Utilisateur.

    Returns:
        ``True`` si l'utilisateur peut encore enregistrer un rêve aujourd'hui.
    """
    if user.is_staff:
        return True
    return dreams_today(user) < settings.DREAMS["DAILY_DREAM_QUOTA"]


def month_cost() -> Decimal:
    """Coût API estimé du mois en cours (mis en cache 60 s).

    Returns:
        Le total en euros.
    """
    cached = cache.get(MONTH_COST_CACHE_KEY)
    if cached is not None:
        return cached
    from ..models import ApiCall

    start = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = ApiCall.objects.filter(created_at__gte=start).aggregate(s=Sum("cost_eur"))["s"]
    total = total or Decimal("0")
    cache.set(MONTH_COST_CACHE_KEY, total, 60)
    return total


def paid_apis_allowed() -> bool:
    """Indique si les APIs payantes peuvent encore être utilisées ce mois-ci.

    Returns:
        ``False`` dès que le coût estimé dépasse le seuil de sécurité du budget.
    """
    cfg = settings.DREAMS
    threshold = Decimal(str(cfg["MONTHLY_BUDGET_EUR"])) * Decimal(str(cfg["BUDGET_GUARD_RATIO"]))
    return month_cost() < threshold
