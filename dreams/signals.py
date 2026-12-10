"""Signaux : nettoyage des fichiers et invalidation du cache."""

import logging

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Dream
from .services.cache import invalidate_user

logger = logging.getLogger("dreams.signals")


@receiver(post_save, sender=Dream)
def invalidate_stats_on_save(sender, instance: Dream, update_fields=None, **kwargs) -> None:
    """Invalide les statistiques quand un rêve est terminé ou modifié.

    Les simples changements de statut intermédiaires sont ignorés.

    Args:
        sender: Modèle émetteur.
        instance: Rêve enregistré.
        update_fields: Champs mis à jour, si précisés.
        **kwargs: Arguments du signal.
    """
    if update_fields and set(update_fields) <= {"status", "updated_at", "error_message"}:
        return
    invalidate_user(instance.user_id)


@receiver(post_delete, sender=Dream)
def cleanup_on_delete(sender, instance: Dream, **kwargs) -> None:
    """Supprime l'image du stockage et invalide les statistiques.

    Args:
        sender: Modèle émetteur.
        instance: Rêve supprimé.
        **kwargs: Arguments du signal.
    """
    invalidate_user(instance.user_id)
    if instance.image:
        try:
            instance.image.delete(save=False)
        except Exception:  # noqa: BLE001 - un fichier orphelin ne doit pas bloquer la suppression
            logger.warning("image_delete_failed", extra={"dream_id": instance.pk}, exc_info=True)
