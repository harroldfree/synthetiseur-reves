"""Formulaires d'authentification."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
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


class LoginForm(AuthenticationForm):
    """Connexion avec un message explicite pour un compte pas encore activé."""

    error_messages = {
        **AuthenticationForm.error_messages,
        "inactive": (
            "Votre compte n'est pas encore activé : cliquez sur le lien reçu par e-mail, "
            "ou demandez un nouvel e-mail d'activation."
        ),
    }

    def clean(self) -> dict:
        """Signale un compte non activé quand le mot de passe est correct.

        Django refuse les comptes inactifs avec le même message qu'un mauvais
        mot de passe. On ne précise la cause qu'à quelqu'un qui connaît le
        mot de passe, pour ne rien révéler aux autres.

        Returns:
            Les données nettoyées.

        Raises:
            forms.ValidationError: Si le compte existe, n'est pas activé et
                que le mot de passe est correct.
        """
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")
        if username and password:
            pending = User.objects.filter(username=username, is_active=False).first()
            if pending and pending.check_password(password):
                raise forms.ValidationError(self.error_messages["inactive"], code="inactive")
        return super().clean()


class ResendActivationForm(forms.Form):
    """Demande d'un nouvel e-mail d'activation."""

    email = forms.EmailField(label="Adresse e-mail")
