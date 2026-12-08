"""Formulaires : saisie d'un rêve et filtres."""

from django import forms
from django.conf import settings
from django.db.models import Q

from .emotions import EMOTION_CHOICES

ALLOWED_AUDIO_TYPES = {
    "audio/webm",
    "audio/ogg",
    "audio/mpeg",
    "audio/mp3",
    "audio/mp4",
    "audio/x-m4a",
    "audio/m4a",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/flac",
    "video/webm",
}
ALLOWED_EXTENSIONS = {"webm", "ogg", "oga", "mp3", "mp4", "m4a", "wav", "flac", "mpeg", "mpga"}


class DreamCreateForm(forms.Form):
    """Saisie d'un rêve : enregistrement audio OU texte."""

    audio = forms.FileField(required=False, label="Fichier audio")
    text = forms.CharField(
        required=False,
        label="Ou racontez votre rêve par écrit",
        max_length=5000,
        widget=forms.Textarea(attrs={"rows": 5, "placeholder": "Cette nuit, je me trouvais…"}),
    )

    def clean_audio(self):
        """Valide le type et la taille du fichier audio.

        Returns:
            Le fichier, ou ``None``.

        Raises:
            forms.ValidationError: Si le fichier est trop lourd ou d'un format non supporté.
        """
        audio = self.cleaned_data.get("audio")
        if not audio:
            return None
        max_bytes = settings.MAX_AUDIO_MB * 1024 * 1024
        if audio.size > max_bytes:
            raise forms.ValidationError(
                f"Fichier trop volumineux (max {settings.MAX_AUDIO_MB} Mo)."
            )
        if audio.size < 1000:
            raise forms.ValidationError("Enregistrement trop court.")
        content_type = (getattr(audio, "content_type", "") or "").split(";")[0].strip()
        extension = audio.name.rsplit(".", 1)[-1].lower() if "." in audio.name else ""
        if content_type not in ALLOWED_AUDIO_TYPES and extension not in ALLOWED_EXTENSIONS:
            raise forms.ValidationError("Format audio non supporté.")
        return audio

    def clean(self):
        """Exige exactement une des deux saisies.

        Returns:
            Les données nettoyées.

        Raises:
            forms.ValidationError: Si aucune saisie, ou un texte trop court.
        """
        data = super().clean()
        text = (data.get("text") or "").strip()
        if not data.get("audio") and not text:
            raise forms.ValidationError("Enregistrez votre rêve ou écrivez-le.")
        if not data.get("audio") and len(text.split()) < 5:
            raise forms.ValidationError("Décrivez votre rêve en quelques phrases (5 mots minimum).")
        data["text"] = text
        return data


class DreamFilterForm(forms.Form):
    """Filtres de l'historique et du tableau de bord."""

    date_from = forms.DateField(
        required=False, label="Du", widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        required=False, label="Au", widget=forms.DateInput(attrs={"type": "date"})
    )
    emotion = forms.ChoiceField(
        required=False, label="Humeur", choices=[("", "Toutes")] + EMOTION_CHOICES
    )
    q = forms.CharField(required=False, label="Recherche", max_length=100)

    def filter(self, queryset):
        """Applique les filtres valides à un queryset de rêves.

        Args:
            queryset: Queryset de ``Dream``.

        Returns:
            Le queryset filtré.
        """
        if not self.is_valid():
            return queryset
        data = self.cleaned_data
        if data.get("date_from"):
            queryset = queryset.filter(created_at__date__gte=data["date_from"])
        if data.get("date_to"):
            queryset = queryset.filter(created_at__date__lte=data["date_to"])
        if data.get("emotion"):
            queryset = queryset.filter(emotion=data["emotion"])
        if data.get("q"):
            queryset = queryset.filter(
                Q(title__icontains=data["q"]) | Q(transcript__icontains=data["q"])
            )
        return queryset
