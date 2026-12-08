"""Administration Django."""

from django.contrib import admin

from .models import Dream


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
