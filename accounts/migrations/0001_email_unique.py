"""Unicité de l'e-mail garantie par la base de données.

Le formulaire d'inscription vérifie déjà que l'e-mail est libre, mais deux
inscriptions simultanées peuvent passer cette vérification en même temps
(situation de concurrence). Seule une contrainte en base l'empêche.

Le modèle ``User`` appartient à Django : on ajoute donc l'index en SQL.
Index unique sur ``LOWER(email)`` (insensible à la casse), limité aux e-mails
non vides pour ne pas gêner les comptes créés sans e-mail (``createsuperuser``).
Syntaxe compatible PostgreSQL et SQLite.
"""

from django.db import migrations

INDEX = "accounts_user_email_ci_uniq"


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunSQL(
            sql=f"CREATE UNIQUE INDEX {INDEX} ON auth_user (LOWER(email)) WHERE email <> '';",
            reverse_sql=f"DROP INDEX {INDEX};",
        ),
    ]
