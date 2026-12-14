"""Crée le bucket de stockage objet s'il n'existe pas (démarrage du conteneur)."""

import time

from django.conf import settings
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    """Commande ``python manage.py ensure_bucket``."""

    help = "Crée le bucket S3 configuré (S3_BUCKET) en attendant que le stockage réponde."

    def add_arguments(self, parser):
        """Déclare les options.

        Args:
            parser: Analyseur d'arguments.
        """
        parser.add_argument("--attempts", type=int, default=30)
        parser.add_argument("--delay", type=float, default=2.0)

    def handle(self, *args, **options):
        """Exécute la commande.

        Args:
            *args: Arguments positionnels.
            **options: Options.

        Raises:
            CommandError: Si le stockage reste injoignable.
        """
        bucket_name = settings.AWS_STORAGE_BUCKET_NAME
        if not bucket_name:
            self.stdout.write("Pas de stockage S3 configuré : stockage local utilisé.")
            return
        client = default_storage.connection.meta.client
        last_error = None
        for _ in range(options["attempts"]):
            try:
                existing = {b["Name"] for b in client.list_buckets().get("Buckets", [])}
                if bucket_name not in existing:
                    client.create_bucket(Bucket=bucket_name)
                    self.stdout.write(self.style.SUCCESS(f"Bucket « {bucket_name} » créé."))
                else:
                    self.stdout.write(f"Bucket « {bucket_name} » déjà présent.")
                return
            except Exception as exc:  # noqa: BLE001 - le stockage démarre peut-être encore
                last_error = exc
                time.sleep(options["delay"])
        raise CommandError(f"Stockage objet injoignable : {last_error}")
