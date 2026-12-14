# 🌙 Synthétiseur de rêves

[![CI/CD](https://github.com/harroldfree/synthetiseur-reves/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/harroldfree/synthetiseur-reves/actions/workflows/ci.yml)

Racontez votre rêve à voix haute au réveil. L'application le **transcrit** (Whisper),
**analyse ses émotions** (LLM), le **met en image** (FLUX) et vous offre un **tableau de bord**
pour suivre l'évolution de vos nuits. L'avancement s'affiche **en temps réel**.

Suivi des tickets : [Jira (projet SR)](https://harroldnous.atlassian.net/jira/software/projects/SR/boards/1).

## Documents de rendu

| Document | Fichier |
|---|---|
| Rapport technique | [rendu/rapport_harrold.pdf](rendu/rapport_harrold.pdf) |
| Post-mortem individuel | [rendu/postmortem_harrold.pdf](rendu/postmortem_harrold.pdf) |
| Préparation de la code review | [docs/code_review.md](docs/code_review.md) |

---

## Sommaire
1. [Fonctionnalités](#fonctionnalités)
2. [Stack technique et choix](#stack-technique-et-choix)
3. [Architecture](#architecture)
4. [Démarrage rapide (Docker Compose)](#démarrage-rapide-docker-compose)
5. [Développement sans Docker](#développement-sans-docker)
6. [Variables d'environnement](#variables-denvironnement)
7. [Tests et qualité](#tests-et-qualité)
8. [CI/CD](#cicd)
9. [Gestion des APIs, quotas et budget](#gestion-des-apis-quotas-et-budget)
10. [Monitoring, métriques et logs](#monitoring-métriques-et-logs)
11. [Workflow Git](#workflow-git)
12. [Structure du projet](#structure-du-projet)

---

## Fonctionnalités

| Exigence du cahier des charges | Implémentation |
|---|---|
| Authentification, espace utilisateur | Inscription avec **confirmation par email**, email unique, politique de mot de passe (13 caractères, lettres et chiffres), mot de passe oublié, afficher/masquer le mot de passe, **limitation des tentatives de connexion** |
| Historique | Liste paginée et filtrable (date, humeur, mot-clé), détail, suppression, relance d'un rêve en échec |
| Enregistrement audio | `MediaRecorder` dans le navigateur (Opus/WebM), visualiseur de niveau, réécoute avant envoi ; import de fichier ou saisie texte en alternative |
| Transcription | Groq **Whisper Large v3 Turbo** (langue forcée `fr`) |
| Classification émotionnelle | LLM Groq **`openai/gpt-oss-120b`** (sortie JSON) sur 7 émotions + repli lexical local |
| Génération d'image | **FLUX.1-schnell** via Hugging Face Inference Providers, repli Pollinations puis image locale Pillow |
| Tableau de bord | Indicateurs, répartition des émotions, **météo émotionnelle** (tonalité de −100 à +100 dans le temps, avec tendance), intensité moyenne, fréquence par jour ; filtres date et humeur ; statistiques en cache |
| CI/CD | GitHub Actions : lint → tests PostgreSQL + couverture → build Docker et démarrage de l'architecture → publication de l'image |
| README + installation | `docker compose up` (architecture complète) ou `setup.sh` (venv + `.env`) |

En plus : suivi **temps réel** (SSE), **file de tâches Celery** persistante, **stockage objet S3**,
**quota journalier** et **garde-fou budgétaire**, **Prometheus + Grafana**, page Monitoring
intégrée, logs JSON, Sentry optionnel, mode `fake` pour les démos et tests sans consommer de crédits.

## Stack technique et choix

| Couche | Choix | Pourquoi |
|---|---|---|
| Backend | Django 5.2 LTS, Python 3.12 | Auth et admin intégrés, vues asynchrones, écosystème mature |
| Serveur | **Uvicorn** (ASGI) | Sert les pages classiques **et** les connexions temps réel sans bloquer de thread |
| Tâches | **Celery + Redis** | Traitement IA hors requête, survit aux redémarrages (`acks_late`), passage à l'échelle en ajoutant des workers |
| Temps réel | **Server-Sent Events** + Redis pub/sub | Le serveur pousse chaque étape instantanément ; plus simple que WebSocket pour un flux à sens unique |
| Cache / sessions | **Redis** | Statistiques du tableau de bord en cache, invalidées automatiquement |
| Base | PostgreSQL 16 (SQLite en développement) | Index composites `(user, date)` et `(user, émotion)` |
| Fichiers | **Stockage objet S3** (RustFS en local) | Images hors base, partagées entre web et worker ; audio temporaire supprimé après transcription |
| Front | Bootstrap 5.3 + HTMX + Chart.js | Pas d'étape de build JS, pages légères |
| IA | Groq Whisper Turbo, Groq gpt-oss-120b, FLUX.1-schnell | Rapides et peu coûteux : moins d'un centime par rêve |
| Observabilité | Logs JSON, `/metrics` Prometheus, Grafana, Sentry | Latences, taux d'erreur, coût, émotions |

> Le LLM initial (Llama 3.3 70B) a été retiré par Groq pendant le projet : le modèle est
> configurable (`GROQ_LLM_MODEL`) et a été remplacé par `openai/gpt-oss-120b` sans changer le code.
> MinIO n'est pas utilisé : ses images Docker communautaires ne sont plus publiées ;
> RustFS est une alternative S3 open source (Apache 2.0).

## Architecture

```mermaid
flowchart LR
    U[Navigateur<br/>MediaRecorder · HTMX · EventSource] -- 1. audio --> W[Web Django<br/>Uvicorn ASGI]
    W -- audio temporaire --> S3[(Stockage S3<br/>RustFS)]
    W -- Dream pending --> DB[(PostgreSQL)]
    W -- 2. tâche --> R[(Redis)]
    W -- 201 + URL --> U
    R -- file Celery --> K[Worker Celery]
    K -- 3. transcription --> G1[Groq Whisper]
    K -- 4. analyse JSON --> G2[Groq gpt-oss-120b]
    G2 -. échec .-> L[Lexique local]
    K -- 5. image --> H[HF FLUX.1-schnell]
    H -. échec ou budget atteint .-> PO[Pollinations]
    PO -. échec .-> PIL[Image Pillow]
    K -- image WebP --> S3
    K -- statut, résultats, coûts --> DB
    K -- événement par étape --> R
    R -- pub/sub --> W
    W -- SSE temps réel --> U
    P[Prometheus] -- /metrics --> W
    GF[Grafana] --> P
```

Points clés :
- **Réponse immédiate** : la requête d'envoi ne fait qu'enregistrer et mettre en file.
- **Temps réel** : la vue SSE s'abonne au canal Redis du rêve **avant** de lire son état en base,
  pour ne manquer aucun événement. Sans Redis, un rafraîchissement HTMX (5 s) prend le relais.
- **Robustesse** : chaque étape IA a un repli ; une tâche périodique débloque les rêves dont le
  worker a été interrompu ; toute erreur donne un message clair et un bouton « Relancer ».
- **Mode dégradé sans Redis** : l'application tourne aussi seule (threads, cache mémoire,
  rafraîchissement), pratique en développement.
- **Données personnelles minimisées** : l'audio est supprimé dès la transcription terminée.

## Démarrage rapide (Docker Compose)

Prérequis : Docker Desktop.

```bash
git clone https://github.com/harroldfree/synthetiseur-reves.git
cd synthetiseur-reves
cp .env.example .env          # ajoutez GROQ_API_KEY et HF_TOKEN (ou AI_MODE=fake)
docker compose up --build -d  # ou : make up
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py seed_demo   # optionnel : compte "demo" + 30 rêves
```

| Service | URL |
|---|---|
| Application | <http://localhost:8000> |
| Console stockage objet (RustFS) | <http://localhost:9001> |
| Grafana (`make up-monitoring`) | <http://localhost:3000> (admin / `GRAFANA_PASSWORD`) |
| Prometheus (`make up-monitoring`) | <http://localhost:9090> |

Services lancés : `web` (Uvicorn), `worker` (Celery + tâches périodiques), `db` (PostgreSQL),
`redis`, `storage` (RustFS) ; `prometheus` et `grafana` avec le profil `monitoring`.
Le tableau de bord Grafana « Synthétiseur de rêves » est provisionné automatiquement.

Commandes utiles : `make logs`, `make down` (les données sont conservées),
`docker compose up --scale worker=3 -d` (trois workers en parallèle).

L'image est aussi publiée par la CI sur GitHub Container Registry
(`ghcr.io/harroldfree/synthetiseur-reves`) à chaque version de `main`.

### Obtenir les clés
- **Groq** : <https://console.groq.com/keys>
- **Hugging Face** : <https://huggingface.co/settings/tokens> → jeton *fine-grained* avec la
  permission « Make calls to Inference Providers ».

> Le microphone ne fonctionne que sur `localhost` ou en HTTPS (règle des navigateurs).

## Développement sans Docker

```bash
./setup.sh                      # crée .venv, installe, génère .env, migre
source .venv/bin/activate       # Windows : .venv\Scripts\activate
python manage.py createsuperuser
python manage.py seed_demo      # optionnel
python manage.py runserver      # http://localhost:8000 (mode dégradé sans Redis)
```
Pour le mode complet sans Docker : lancez Redis, définissez `REDIS_URL`, puis
`celery -A config worker -B` dans un second terminal (Windows : ajouter `--pool=solo`).

## Variables d'environnement

| Variable | Défaut | Rôle |
|---|---|---|
| `DJANGO_SECRET_KEY` | clé de dev | Obligatoire en production |
| `DJANGO_ENV` | `development` | `production` active HTTPS, cookies sécurisés, HSTS |
| `DATABASE_URL` | SQLite | URL PostgreSQL |
| `REDIS_URL` | vide | Active Celery, le cache Redis, les sessions en cache et le temps réel |
| `S3_BUCKET`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | vide | Active le stockage objet |
| `GROQ_API_KEY` / `HF_TOKEN` | vide | Clés API |
| `AI_MODE` | `live` | `fake` = réponses simulées |
| `PIPELINE_MODE` | `celery` si Redis, sinon `thread` | `sync` = traitement dans la requête (tests) |
| `GROQ_STT_MODEL` / `GROQ_LLM_MODEL` / `HF_IMAGE_MODEL` | voir `.env.example` | Modèles interchangeables |
| `GROQ_REASONING_EFFORT` | `low` | Effort de réflexion du LLM (vide si le modèle ne raisonne pas) |
| `DAILY_DREAM_QUOTA` | `10` | Rêves par utilisateur et par jour (le staff n'est pas limité) |
| `MONTHLY_BUDGET_EUR` | `20` | Budget API ; à 90 %, les appels payants sont coupés |
| `EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD` | vide | Envoi réel des emails (sinon affichés dans la console) |
| `METRICS_TOKEN` | vide | Jeton de `/metrics` (vide = endpoint désactivé) |
| `LOG_PLAIN` / `LOG_LEVEL` | `0` / `INFO` | Logs texte au lieu de JSON / niveau de log |
| `SENTRY_DSN` | vide | Suivi des erreurs (optionnel) |
| `WEB_CONCURRENCY` / `CELERY_CONCURRENCY` | `2` / `4` | Processus web / tâches simultanées par worker |

## Tests et qualité

```bash
make lint     # ruff : PEP 8, imports, docstrings Google
make test     # pytest
make cov      # pytest + couverture (échoue sous 70 %)
make check    # migrations à jour + check --deploy
```

- **Unitaires** (`tests/unit`, sans base ni réseau) : appels HTTP résilients, client Groq,
  analyse et replis, cascade d'images, classifieur lexical, flux SSE (Redis simulé), format Prometheus.
- **Intégration** (`tests/integration`) : authentification et cloisonnement des données,
  pipeline complet (simulé et live mocké), Celery, stockage, SSE, cache, quotas et budget,
  monitoring, réglages de production.
- **Charge** (`loadtest/locustfile.py`) : parcours utilisateur réaliste avec `AI_MODE=fake`
  (`pip install -r loadtest/requirements.txt`, puis `make load`). Résultat avec 50 utilisateurs
  simultanés : 0 erreur, temps de réponse médian 32 ms, p95 73 ms.

**276 tests, couverture 96 %**, au vert sur SQLite et PostgreSQL. Aucun test n'appelle une
vraie API ni n'a besoin de Redis : la CI est rapide, gratuite et déterministe.

## CI/CD

`.github/workflows/ci.yml`, déclenché sur chaque push (`develop`, `main`, tags `v*`) et chaque PR :

1. **Lint** : `ruff check` et `ruff format --check`.
2. **Tests** sur PostgreSQL 16 : migrations à jour, `check --deploy`, couverture ≥ 70 %,
   rapports `coverage.xml` et `junit.xml` en artefacts.
3. **Docker** : build de l'image, démarrage de toute l'architecture `docker compose`
   (APIs simulées) et vérification de `/healthz`.
4. **Publication** (sur `main` et tags `v*`) : image poussée sur GitHub Container Registry
   (`latest`, version, sha).

## Gestion des APIs, quotas et budget

- **Timeouts** sur chaque appel (30 s, 60 s pour l'image) et limites de temps Celery (150/180 s).
- **Retries** avec backoff exponentiel + jitter sur 408/425/429/5xx et erreurs réseau,
  en respectant `Retry-After`. Pas de retry sur les autres 4xx.
- **Replis** : LLM → lexique ; FLUX → Pollinations → image locale.
- **Quota utilisateur** : 10 rêves par jour (message clair, HTTP 429 pour l'envoi audio).
- **Budget** : chaque appel est journalisé (`ApiCall`) avec sa latence et son coût estimé ;
  au-delà de 90 % de `MONTHLY_BUDGET_EUR`, Hugging Face n'est plus appelé.
- **Limites d'entrée** : 10 Mo, 5 min d'audio, 5 000 caractères, 1 500 tokens en sortie LLM.

## Monitoring, métriques et logs

- **Grafana** (profil `monitoring`) : rêves par heure, taux d'échec IA, coût du mois vs budget,
  appels par minute, latence p95 par API, durée du traitement p50/p95, répartition des émotions.
- **`/metrics`** (Prometheus, protégé par `METRICS_TOKEN`) : métriques calculées depuis la base,
  donc justes quel que soit le nombre de processus web et workers.
- **`/reves/monitoring/`** (staff) : succès, latences, coût et dernières erreurs dans l'application.
- **Logs JSON** : `http_request`, `api_call`, `api_retry`, `fallback`, `pipeline_done`…,
  corrélés par `request_id` ; en-têtes `X-Request-ID` et `Server-Timing` ; sonde `/healthz`.

## Workflow Git

- `main` : version stable, mise à jour par release.
- `develop` : intégration, chaque ticket y est fusionné par PR avec la CI au vert.
- `feature/SR-<n>-<description>` / `fix/SR-<n>-<description>` : une branche par ticket Jira.
  Commits conventionnels : `feat(dreams): …`, `fix(dreams): …`, `test: …`, `ci: …`, `docs: …`.

## Structure du projet

```
config/            settings, urls, asgi/wsgi, celery
core/              accueil, /healthz, logs JSON, middleware de traçage, ensure_bucket
accounts/          inscription, activation, connexion limitée, mot de passe oublié
dreams/
  emotions.py      référentiel des émotions, classifieur lexical, tonalité
  models.py        Dream, ApiCall
  views.py         historique, création, détail, image, SSE, tableau de bord, monitoring
  tasks.py         tâches Celery (traitement, déblocage)
  signals.py       suppression des images, invalidation du cache
  prometheus.py    format d'exposition Prometheus
  metrics_view.py  endpoint /metrics
  management/      seed_demo (données de démonstration)
  services/
    http.py        appels résilients (timeout, retries, traçage)
    groq.py        Whisper + LLM
    analysis.py    analyse du rêve + replis
    images.py      cascade de génération d'images, optimisation WebP
    pipeline.py    orchestration (Celery / threads / synchrone)
    events.py      temps réel Redis pub/sub → SSE
    cache.py       cache versionné par utilisateur
    quota.py       quotas, coûts, garde-fou budgétaire
templates/ static/ interface (Bootstrap, HTMX, Chart.js, EventSource)
monitoring/        Prometheus + Grafana (provisionnés)
tests/             unitaires + intégration
loadtest/          test de charge Locust
docs/              rapport technique (Markdown), préparation de la code review, captures
rendu/             rapport technique et post-mortem (PDF)
```
