"""Règles de robustesse des mots de passe propres au projet."""

import re

from django.core.exceptions import ValidationError

LETTER = re.compile(r"[^\W\d_]")  # une lettre, accents compris
DIGIT = re.compile(r"\d")


class LettersAndDigitsValidator:
    """Exige au moins une lettre et au moins un chiffre dans le mot de passe."""

    def validate(self, password: str, user=None) -> None:
        """Vérifie la présence d'une lettre et d'un chiffre.

        Args:
            password: Mot de passe proposé.
            user: Utilisateur concerné (non utilisé).

        Raises:
            ValidationError: S'il manque une lettre ou un chiffre.
        """
        if not LETTER.search(password) or not DIGIT.search(password):
            raise ValidationError(
                "Le mot de passe doit contenir au moins une lettre et au moins un chiffre.",
                code="password_no_letters_and_digits",
            )

    def get_help_text(self) -> str:
        """Texte d'aide affiché sous le champ mot de passe.

        Returns:
            La consigne.
        """
        return "Votre mot de passe doit contenir au moins une lettre et au moins un chiffre."
