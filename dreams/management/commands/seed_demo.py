"""Crée un compte de démonstration avec un historique de rêves (sans appel API)."""

import random
from datetime import timedelta

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from dreams.models import Dream
from dreams.services import images
from dreams.services.analysis import lexicon_analysis

SAMPLES = [
    "Je volais au-dessus d'un lac calme et paisible, la lumière était douce.",
    "J'étais poursuivi par un monstre dans un couloir noir, j'avais peur de tomber.",
    "Je dansais à une fête joyeuse avec mes amis, je riais avec bonheur.",
    "Je cherchais ma grand-mère partout, j'étais seul et je pleurais sous la pluie.",
    "Une dispute éclatait au travail, j'étais furieux et je criais de rage.",
    "La maison changeait de forme, je tournais dans un labyrinthe absurde et flou.",
    "Soudain un dragon magique est apparu et la ville s'est transformée en forêt.",
]


class Command(BaseCommand):
    """Commande ``python manage.py seed_demo``."""

    help = "Crée l'utilisateur demo (mot de passe Demo-Reves-2026) et des rêves sur 8 semaines."

    def add_arguments(self, parser):
        """Déclare les options de la commande.

        Args:
            parser: Analyseur d'arguments.
        """
        parser.add_argument("--count", type=int, default=30)

    def handle(self, *args, **options):
        """Exécute la commande.

        Args:
            *args: Arguments positionnels.
            **options: Options de la commande.
        """
        user, created = User.objects.get_or_create(username="demo")
        if created:
            user.set_password("Demo-Reves-2026")
            user.save()
        rng = random.Random(7)
        now = timezone.now()
        for index in range(options["count"]):
            text = rng.choice(SAMPLES)
            analysis = lexicon_analysis(text)
            image = images.local_placeholder(analysis.emotion, seed=index, size=256)
            dream = Dream.objects.create(
                user=user,
                source=Dream.Source.TEXT,
                status=Dream.Status.DONE,
                transcript=text,
                title=analysis.title,
                summary=analysis.summary,
                emotion=analysis.emotion,
                emotion_scores=analysis.scores,
                analysis_source=analysis.source,
                image_prompt=analysis.image_prompt,
                image_mime=image.mime,
                image_source=image.source,
            )
            dream.image.save("reve.webp", ContentFile(image.data), save=True)
            Dream.objects.filter(pk=dream.pk).update(
                created_at=now - timedelta(days=rng.randint(0, 56), hours=rng.randint(0, 23))
            )
        self.stdout.write(self.style.SUCCESS(f"{options['count']} rêves créés pour « demo »."))
