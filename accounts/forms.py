"""Formulaires d'authentification."""

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User


class SignUpForm(UserCreationForm):
    """Formulaire d'inscription avec e-mail obligatoire."""

    email = forms.EmailField(required=True, label="Adresse e-mail")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def clean_email(self) -> str:
        """Vérifie l'unicité de l'e-mail (insensible à la casse).

        Returns:
            L'e-mail normalisé en minuscules.

        Raises:
            forms.ValidationError: Si l'e-mail est déjà utilisé.
        """
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Cette adresse e-mail est déjà utilisée.")
        return email
