"""Modèle de données des rêves."""

import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse

from .emotions import DEFAULT_EMOTION, EMOTION_CHOICES, EMOTIONS

IMAGE_SOURCE_LABELS = {
    "huggingface": "FLUX.1-schnell (Hugging Face)",
    "pollinations": "Pollinations",
    "local": "le générateur local (secours)",
}


def dream_image_path(instance: "Dream", filename: str) -> str:
    """Chemin de stockage d'une image : non devinable, rangé par utilisateur.

    Args:
        instance: Rêve propriétaire de l'image.
        filename: Nom proposé (seule l'extension est conservée).

    Returns:
        Le chemin relatif dans le stockage.
    """
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else "webp"
    return f"dreams/{instance.user_id}/{uuid.uuid4().hex}.{extension}"


class Dream(models.Model):
    """Un rêve raconté par un utilisateur et son analyse.

    L'audio brut n'est pas conservé (minimisation des données personnelles) :
    seuls la transcription et les résultats d'analyse sont stockés.
    L'image (WebP ~50-120 Ko) est placée dans le stockage de fichiers.
    """

    class Status(models.TextChoices):
        """Étapes du pipeline de traitement."""

        PENDING = "pending", "En attente"
        TRANSCRIBING = "transcribing", "Transcription"
        ANALYZING = "analyzing", "Analyse des émotions"
        IMAGING = "imaging", "Création de l'image"
        DONE = "done", "Terminé"
        FAILED = "failed", "Échec"

    class Source(models.TextChoices):
        """Mode de saisie du rêve."""

        AUDIO = "audio", "Audio"
        TEXT = "text", "Texte"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="dreams",
        verbose_name="utilisateur",
    )
    created_at = models.DateTimeField("créé le", auto_now_add=True)
    updated_at = models.DateTimeField("modifié le", auto_now=True)
    source = models.CharField("source", max_length=10, choices=Source.choices, default=Source.AUDIO)
    status = models.CharField(
        "statut", max_length=20, choices=Status.choices, default=Status.PENDING
    )
    error_message = models.CharField("message d'erreur", max_length=300, blank=True)

    title = models.CharField("titre", max_length=120, blank=True)
    transcript = models.TextField("transcription", blank=True)
    summary = models.TextField("résumé", blank=True)
    audio_duration = models.FloatField("durée audio (s)", null=True, blank=True)

    emotion = models.CharField(
        "émotion dominante", max_length=20, choices=EMOTION_CHOICES, blank=True
    )
    emotion_scores = models.JSONField("scores des émotions", default=dict, blank=True)
    analysis_source = models.CharField("source de l'analyse", max_length=20, blank=True)

    image_prompt = models.TextField("prompt de l'image", blank=True)
    image = models.FileField("image", upload_to=dream_image_path, max_length=200, blank=True)
    image_mime = models.CharField("type MIME de l'image", max_length=30, blank=True)
    image_source = models.CharField("source de l'image", max_length=20, blank=True)

    timings = models.JSONField("durées des étapes (ms)", default=dict, blank=True)

    class Meta:
        verbose_name = "rêve"
        verbose_name_plural = "rêves"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "-created_at"], name="dream_user_date_idx"),
            models.Index(fields=["user", "emotion"], name="dream_user_emotion_idx"),
        ]

    def __str__(self) -> str:
        """Représentation lisible."""
        return self.title or f"Rêve #{self.pk}"

    def get_absolute_url(self) -> str:
        """URL de la page de détail."""
        return reverse("dreams:detail", args=[self.pk])

    @property
    def is_processing(self) -> bool:
        """Indique si le pipeline est encore en cours."""
        return self.status not in {self.Status.DONE, self.Status.FAILED}

    @property
    def has_image(self) -> bool:
        """Indique si une image est disponible."""
        return bool(self.image_mime)

    @property
    def image_source_label(self) -> str:
        """Nom lisible du générateur de l'image (affiché sous l'image)."""
        return IMAGE_SOURCE_LABELS.get(self.image_source, "IA")

    @property
    def emotion_meta(self):
        """Métadonnées d'affichage de l'émotion dominante."""
        return EMOTIONS.get(self.emotion or DEFAULT_EMOTION, EMOTIONS[DEFAULT_EMOTION])

    @property
    def progress(self) -> int:
        """Avancement du pipeline en pourcentage (barre de progression)."""
        steps = {
            self.Status.PENDING: 5,
            self.Status.TRANSCRIBING: 25,
            self.Status.ANALYZING: 55,
            self.Status.IMAGING: 80,
            self.Status.DONE: 100,
            self.Status.FAILED: 100,
        }
        return steps.get(self.status, 0)

    @property
    def total_ms(self) -> int:
        """Durée totale de traitement en millisecondes."""
        return int(sum(v for v in (self.timings or {}).values() if isinstance(v, int | float)))

    def scores_display(self) -> list[tuple]:
        """Scores triés, prêts pour l'affichage.

        Returns:
            Liste de tuples ``(meta, pourcentage)``.
        """
        return [
            (EMOTIONS[code], round(value * 100))
            for code, value in sorted(
                (self.emotion_scores or {}).items(), key=lambda item: item[1], reverse=True
            )
            if code in EMOTIONS
        ]


class ApiCall(models.Model):
    """Journal des appels aux APIs externes (monitoring, quota, budget)."""

    created_at = models.DateTimeField("date", auto_now_add=True, db_index=True)
    provider = models.CharField("fournisseur", max_length=30)
    operation = models.CharField("opération", max_length=30)
    success = models.BooleanField("réussi", default=True)
    status_code = models.PositiveSmallIntegerField("code HTTP", null=True, blank=True)
    latency_ms = models.PositiveIntegerField("latence (ms)", default=0)
    attempts = models.PositiveSmallIntegerField("tentatives", default=1)
    cost_eur = models.DecimalField("coût estimé (€)", max_digits=8, decimal_places=5, default=0)
    error = models.CharField("erreur", max_length=300, blank=True)
    dream = models.ForeignKey(
        Dream,
        verbose_name="rêve",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="api_calls",
    )

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "appel API"
        verbose_name_plural = "appels API"
        indexes = [models.Index(fields=["provider", "created_at"], name="apicall_provider_idx")]

    def __str__(self) -> str:
        """Représentation lisible."""
        state = "ok" if self.success else "échec"
        return f"{self.provider}/{self.operation} {state} ({self.latency_ms} ms)"
