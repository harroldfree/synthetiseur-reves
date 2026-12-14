"""Jetons des liens d'activation de compte."""

from django.contrib.auth.tokens import PasswordResetTokenGenerator


class AccountActivationTokenGenerator(PasswordResetTokenGenerator):
    """Génère des jetons signés et horodatés pour activer un compte.

    L'état ``is_active`` entre dans la signature : dès que le compte est
    activé, le jeton ne correspond plus. Le lien est donc à usage unique,
    sans rien stocker en base.
    """

    key_salt = "accounts.tokens.AccountActivationTokenGenerator"

    def _make_hash_value(self, user, timestamp: int) -> str:
        """Construit la valeur signée du jeton.

        Args:
            user: Utilisateur à activer.
            timestamp: Horodatage de création du jeton.

        Returns:
            La chaîne à signer.
        """
        return f"{user.pk}{timestamp}{user.is_active}{user.email}"


activation_token = AccountActivationTokenGenerator()
