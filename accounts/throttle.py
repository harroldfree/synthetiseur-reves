"""Limitation des tentatives de connexion (protection contre la force brute).

Les échecs sont comptés dans le cache, par nom d'utilisateur et par adresse IP :

- 5 échecs sur un même compte bloquent ce compte ;
- 20 échecs depuis une même adresse IP bloquent cette adresse (un attaquant
  qui essaie beaucoup de comptes différents), avec un seuil plus haut pour ne
  pas pénaliser un réseau partagé (école, entreprise).

Le blocage dure ``LOGIN_LOCK_MINUTES`` puis disparaît tout seul (expiration
du cache). Une connexion réussie remet le compteur du compte à zéro.
"""

import math
import time

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest

PREFIX = "login-throttle"


def client_ip(request: HttpRequest) -> str:
    """Adresse IP du client.

    Derrière un proxy, le serveur ASGI (``--proxy-headers``) place déjà la
    vraie adresse dans ``REMOTE_ADDR`` : on ne lit pas ``X-Forwarded-For``
    directement, car un client peut le falsifier.

    Args:
        request: Requête HTTP.

    Returns:
        L'adresse IP, ou ``"inconnue"``.
    """
    return request.META.get("REMOTE_ADDR") or "inconnue"


def _keys(username: str, ip: str) -> list[tuple[str, int]]:
    """Clés de cache surveillées et leur seuil de blocage.

    Args:
        username: Nom d'utilisateur saisi.
        ip: Adresse IP du client.

    Returns:
        Des couples (clé, nombre maximal d'échecs).
    """
    keys = [(f"{PREFIX}:ip:{ip}", settings.LOGIN_MAX_ATTEMPTS_PER_IP)]
    if username:
        keys.append((f"{PREFIX}:user:{username.strip().lower()}", settings.LOGIN_MAX_ATTEMPTS))
    return keys


def lock_remaining_seconds(username: str, ip: str) -> int:
    """Durée restante du blocage, en secondes.

    Args:
        username: Nom d'utilisateur saisi.
        ip: Adresse IP du client.

    Returns:
        Le nombre de secondes avant déblocage, ``0`` si rien n'est bloqué.
    """
    now = time.time()
    remaining = 0
    for key, _limit in _keys(username, ip):
        until = cache.get(f"{key}:lock")
        if until:
            remaining = max(remaining, math.ceil(until - now))
    return max(remaining, 0)


def register_failure(username: str, ip: str) -> None:
    """Enregistre un échec et bloque si un seuil est atteint.

    Args:
        username: Nom d'utilisateur saisi.
        ip: Adresse IP du client.
    """
    window = settings.LOGIN_LOCK_MINUTES * 60
    for key, limit in _keys(username, ip):
        cache.add(key, 0, window)
        try:
            failures = cache.incr(key)
        except ValueError:  # la clé vient d'expirer entre add et incr
            cache.set(key, 1, window)
            failures = 1
        if failures >= limit:
            cache.set(f"{key}:lock", time.time() + window, window)


def reset(username: str) -> None:
    """Remet à zéro le compteur d'un compte après une connexion réussie.

    Args:
        username: Nom d'utilisateur connecté.
    """
    key = f"{PREFIX}:user:{username.strip().lower()}"
    cache.delete_many([key, f"{key}:lock"])
