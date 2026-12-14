"""Administration Django."""

from django.contrib import admin

from .models import ApiCall, Dream


@admin.register(Dream)
class DreamAdmin(admin.ModelAdmin):
    """Liste des rêves avec filtres de diagnostic."""

    list_display = (
        "id",
        "title",
        "user",
        "emotion",
        "status",
        "analysis_source",
        "image_source",
        "created_at",
    )
    list_filter = ("status", "emotion", "source", "analysis_source", "image_source")
    search_fields = ("title", "transcript", "user__username")
    readonly_fields = ("timings", "emotion_scores", "created_at", "updated_at")


@admin.register(ApiCall)
class ApiCallAdmin(admin.ModelAdmin):
    """Journal des appels API (monitoring, coût)."""

    list_display = (
        "created_at",
        "provider",
        "operation",
        "success",
        "status_code",
        "latency_ms",
        "attempts",
        "cost_eur",
    )
    list_filter = ("provider", "operation", "success")
    readonly_fields = [f.name for f in ApiCall._meta.fields]

    def has_add_permission(self, request):
        """Le journal est alimenté par le pipeline uniquement."""
        return False

    def has_change_permission(self, request, obj=None):
        """Consultation seule : un appel enregistré ne se modifie pas."""
        return False
