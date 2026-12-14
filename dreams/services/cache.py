"""Cache des statistiques par utilisateur, avec invalidation par version.

Plutôt que de supprimer des clés une à une, on incrémente un numéro de version
par utilisateur à chaque changement : toutes les anciennes entrées deviennent
inaccessibles d'un coup et expirent seules.
"""

import hashlib

from django.core.cache import cache


def _version_key(user_id: int) -> str:
    """Clé du numéro de version d'un utilisateur."""
    return f"stats:v:{user_id}"


def user_version(user_id: int) -> int:
    """Version courante du cache d'un utilisateur.

    Args:
        user_id: Identifiant de l'utilisateur.

    Returns:
        Le numéro de version (1 au départ).
    """
    version = cache.get(_version_key(user_id))
    if version is None:
        cache.add(_version_key(user_id), 1, timeout=None)
        version = cache.get(_version_key(user_id), 1)
    return int(version)


def invalidate_user(user_id: int) -> None:
    """Invalide toutes les statistiques en cache d'un utilisateur.

    Args:
        user_id: Identifiant de l'utilisateur.
    """
    try:
        cache.incr(_version_key(user_id))
    except ValueError:
        cache.set(_version_key(user_id), 2, timeout=None)


def stats_key(user_id: int, params: str) -> str:
    """Clé de cache des statistiques pour une combinaison de filtres.

    Args:
        user_id: Identifiant de l'utilisateur.
        params: Filtres sérialisés (chaîne de requête).

    Returns:
        La clé de cache.
    """
    digest = hashlib.sha1(params.encode(), usedforsecurity=False).hexdigest()[:16]
    return f"stats:{user_id}:{user_version(user_id)}:{digest}"
