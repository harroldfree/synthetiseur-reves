# 🌙 Synthétiseur de rêves

Racontez votre rêve à voix haute au réveil : l'application le transcrit, analyse ses émotions,
le met en image et vous offre un tableau de bord pour suivre l'évolution de vos nuits.

Projet Bloc 3, Mastère Data & IA, HETIC.

> Projet en cours de construction.

## Installation (développement)

Prérequis : Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows : .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
python manage.py migrate
python manage.py runserver         # http://localhost:8000
```

## Qualité

```bash
ruff check . && ruff format --check .
```
