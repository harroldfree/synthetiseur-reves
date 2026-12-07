#!/usr/bin/env python
"""Utilitaire de ligne de commande Django."""

import os
import sys


def main() -> None:
    """Exécute les commandes d'administration Django."""
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
