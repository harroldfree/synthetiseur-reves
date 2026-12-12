#!/usr/bin/env bash
# Installation locale en une commande : ./setup.sh
set -euo pipefail

PYTHON=${PYTHON:-python3}
echo "→ Création de l'environnement virtuel (.venv)"
$PYTHON -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip >/dev/null
echo "→ Installation des dépendances"
pip install -r requirements-dev.txt

if [ ! -f .env ]; then
  cp .env.example .env
  SECRET=$(python -c "import secrets; print(secrets.token_urlsafe(50))")
  sed -i.bak "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=${SECRET}|" .env && rm -f .env.bak
  echo "→ Fichier .env créé : ajoutez GROQ_API_KEY et HF_TOKEN (ou AI_MODE=fake pour tester sans clé)"
fi

echo "→ Migrations"
python manage.py migrate
echo
echo "✔ Installation terminée."
echo "  Créer un administrateur : python manage.py createsuperuser"
echo "  Lancer le serveur       : source .venv/bin/activate && python manage.py runserver"
