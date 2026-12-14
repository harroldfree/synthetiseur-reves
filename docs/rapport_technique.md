# Rapport technique : Synthétiseur de rêves

**Auteur :** Harrold NWAGOUM WAMENE, Mastère Data & IA, HETIC
**Dépôt GitHub :** <https://github.com/harroldfree/synthetiseur-reves>
**Suivi Jira :** <https://harroldnous.atlassian.net/jira/software/projects/SR/boards/1>
**Démonstration :** architecture complète lancée en local avec Docker Compose
(`docker compose up --build -d`), image publiée sur GitHub Container Registry.

> Les chiffres de ce rapport ont été mesurés sur le projet (tests, page Monitoring)

---

## 1. Architecture finale

### 1.1 Vue d'ensemble
Architecture en services, orchestrée par Docker Compose :

| Service | Rôle |
|---|---|
| `web` | Django 5.2 servi par Uvicorn (ASGI) : pages, envoi des rêves, flux temps réel SSE, `/metrics`, `/healthz` |
| `worker` | Celery : traitement IA des rêves + tâche périodique de déblocage |
| `db` | PostgreSQL 16 |
| `redis` | File de tâches Celery, cache, sessions, canal pub/sub temps réel |
| `storage` | Stockage objet compatible S3 (RustFS) : images et audio temporaire |
| `prometheus`, `grafana` | Collecte et visualisation des métriques (profil `monitoring`) |

Le code Django est découpé en trois applications (`core`, `accounts`, `dreams`) et une couche
`services` indépendante des vues, qui concentre toute la logique IA : on teste les clients
d'API sans base de données et on change de fournisseur sans toucher aux vues.

Le schéma d'architecture (flux complet d'un rêve, services et replis IA) est présenté dans
le [README](../README.md#architecture) du dépôt.

### 1.2 Flux de traitement d'un rêve
1. Le navigateur enregistre l'audio en Opus/WebM et l'envoie en `fetch`.
2. La vue valide l'envoi (type, taille, quota journalier), crée le `Dream` (`pending`),
   dépose l'audio dans le stockage objet et met une tâche Celery en file avec la seule clé
   du fichier. Elle répond aussitôt (201 + URL du rêve).
3. La page de détail ouvre un flux SSE ; la vue s'abonne au canal Redis du rêve **avant**
   de lire son état en base, pour ne rater aucun événement.
4. Le worker enchaîne transcription → analyse → image ; à chaque étape il met à jour la base
   et publie un événement, relayé instantanément au navigateur.
5. L'audio temporaire est supprimé, l'image WebP est rangée dans le stockage objet,
   l'événement final affiche le résultat.

### 1.3 Modèle de données
- `Dream` : utilisateur, statut, transcription, titre, résumé, émotion dominante, scores (JSON),
  prompt, image (stockage objet), durées par étape, source de chaque résultat.
  Index sur `(user, -created_at)` et `(user, emotion)`.
- `ApiCall` : fournisseur, opération, succès, code HTTP, latence, tentatives, coût estimé.
  Conservé si le rêve est supprimé, pour que le budget reste juste.

### 1.4 Conformité au cahier des charges et évolutions en cours de projet

**Conformité aux fonctionnalités minimales (dossier de production, 3.1)**

| Exigence | Réalisation |
|---|---|
| Authentification, espace utilisateur avec historique | Comptes avec confirmation par email ; historique des rêves propre à chaque utilisateur (données cloisonnées) |
| Enregistrement audio | Enregistrement dans le navigateur (`MediaRecorder`) ou envoi d'un fichier audio |
| Transcription | Groq Whisper Large v3 Turbo |
| Classification émotionnelle | LLM `openai/gpt-oss-120b` (Groq), repli sur un lexique local en cas d'échec |
| Génération d'image | FLUX.1-schnell (Hugging Face), puis Pollinations, puis image locale Pillow en secours |
| Micro-vidéo + ambiance sonore (bonus) | **Non réalisé** |
| Tableau de bord avec filtres, fréquences, émotions dominantes | Filtres par date et par humeur ; répartition des émotions, émotion dominante, fréquence par jour de la semaine, « Météo émotionnelle » |
| CI/CD : tests, lint, build, déploiement automatisé | GitHub Actions : ruff, tests et couverture sur PostgreSQL, build Docker et démarrage de la stack, publication de l'image sur GHCR. Déploiement en Docker Compose local, option autorisée par le §4 (voir §4) |
| README complet et script d'installation | `README.md`, `setup.sh` (Docker ou venv), `.env.example`, `Makefile` |

**Choix de classification.** Le cahier des charges cite NLTK ou Hugging Face. Un LLM a été
retenu, car il comprend le français et le contexte d'un récit (ironie, négation, émotions
mêlées) et renvoie dans le même appel un score par émotion, un titre et un résumé. Le lexique
local garantit une réponse même si l'API est indisponible.

**Évolutions en cours de projet**
- **LLM remplacé en cours de projet** : Llama 3.3 70B a été retiré par Groq ; le modèle étant
  un simple réglage (`GROQ_LLM_MODEL`), il a été remplacé par `openai/gpt-oss-120b`.
- **Graphique « Évolution hebdomadaire » remplacé par une « Météo émotionnelle »** : tonalité de
  chaque rêve (−100 à +100) dans le temps avec une tendance, plus parlante pour l'utilisateur.
- **Déploiement** : démonstration en Docker Compose local (architecture complète et gratuite)
  plutôt qu'un hébergement gratuit en mode dégradé (sans Redis, images perdues à chaque
  redéploiement).
- **Authentification renforcée** : confirmation par email, email unique, mot de passe de
  13 caractères minimum, limitation des tentatives de connexion, mot de passe oublié.

## 2. Gestion des appels API, quotas et erreurs

| Mécanisme | Implémentation | Fichier |
|---|---|---|
| Timeout | 30 s (texte), 60 s (image) par tentative | `services/http.py` |
| Retry | 2 nouvelles tentatives, backoff exponentiel 0,5 s → 1 s (+ jitter), `Retry-After` respecté, uniquement sur 408/425/429/5xx et erreurs réseau | `services/http.py` |
| Quota fournisseur | 402/429 final → `QuotaExceededError` → message dédié à l'utilisateur | `services/http.py`, `pipeline.py` |
| Repli analyse | LLM indisponible → classifieur lexical local | `services/analysis.py` |
| Repli image | FLUX (Hugging Face) → Pollinations → image abstraite Pillow | `services/images.py` |
| Validation des sorties IA | JSON forcé, émotions normalisées, champs manquants complétés | `services/analysis.py` |
| Quota utilisateur | 10 rêves par jour (staff exempté), message clair ou HTTP 429 | `services/quota.py`, `views.py` |
| Budget ≤ 20 € | coût estimé de chaque appel (`ApiCall`) ; à 90 % du budget, Hugging Face n'est plus appelé | `services/quota.py`, `pipeline.py` |
| Robustesse globale | toute exception → statut `failed` + message + bouton « Relancer » | `services/pipeline.py` |
| Worker interrompu | `acks_late` : la tâche est redonnée à un autre worker ; tâche périodique qui marque en échec les rêves figés depuis 10 min | `settings.py`, `tasks.py` |
| Durée maximale | limites Celery 150 s (douce) / 180 s (dure) | `settings.py` |

**Coût mesuré :** un rêve audio de 73 s a produit 3 appels journalisés :

| Appel | Latence | Coût estimé |
|---|---|---|
| Transcription Whisper (Groq) | 2,6 s | 0,00063 € |
| Analyse LLM (Groq) | 1,7 s | 0,00100 € |
| Image FLUX (Hugging Face) | 2,6 s | 0,00400 € |
| **Total** | | **≈ 0,0056 €** |

Un rêve coûte donc moins d'un centime : le budget de 20 € couvre plus de 3 000 rêves.
**Coût total relevé en décembre 2026** (Grafana) : **0,039 €** pour 21 appels journalisés
(7 rêves complets), soit 0,2 % du budget de 20 €. Les tests (276 automatisés, 2 tests de charge) n'ont
rien coûté : ils n'appellent aucune API (`AI_MODE=fake` et appels simulés).

## 3. Stratégie de tests

- **Pyramide** : beaucoup de tests unitaires rapides (services purs, sans base), des tests
  d'intégration Django sur les parcours critiques, un test de charge.
- **Isolation des APIs** : aucune requête réseau en test (une fixture la fait échouer).
  `AI_MODE=fake` et `unittest.mock` simulent les réponses et les erreurs (timeout, 429, 500,
  JSON invalide).
- **Fonctionnalités critiques couvertes** : authentification et cloisonnement des données
  (404 sur le rêve d'un autre utilisateur), envoi et validation audio, pipeline complet et chacun
  de ses chemins d'échec, replis IA, quotas, budget, tableau de bord, monitoring, réglages de
  production.
- **Résultat : 276 tests, couverture 96 %** (seuil de 70 % imposé par la CI),
  au vert sur SQLite et sur PostgreSQL 16.
- **Test de charge** (Locust, 50 utilisateurs simultanés, 2 min, `AI_MODE=fake`, Uvicorn +
  PostgreSQL 16) : historique, tableau de bord, création de rêves, sonde de santé.

  | Mesure | Avant SR-24 | Après SR-24 |
  |---|---|---|
  | Requêtes / débit | 3 094 / 26 req/s | 3 190 / 27 req/s |
  | Erreurs | 1 (500) | **0** |
  | Temps de réponse médian | 71 ms | **32 ms** |
  | p95 | 130 ms | **73 ms** |
  | Connexions PostgreSQL ouvertes après le test | 64 | 11 |

  La connexion (≈ 1 s) est volontairement lente : hachage PBKDF2 du mot de passe, ici 50 connexions
  simultanées au démarrage du test.
- **Non-régression** : chaque bug corrigé reçoit un test (SR-22 et SR-24, voir `docs/code_review.md`).

## 4. CI/CD

GitHub Actions, déclenché sur chaque push (`develop`, `main`, tags `v*`) et chaque PR :
1. **Lint** : `ruff` (PEP 8, imports, docstrings Google).
2. **Tests** sur PostgreSQL 16 (même moteur qu'en production), vérification des migrations,
   `check --deploy`, couverture ≥ 70 %, rapports JUnit et couverture archivés.
3. **Docker** : build de l'image puis démarrage de **toute l'architecture** `docker compose`
   dans la CI (APIs simulées) et vérification de `/healthz`.
4. **Publication** : sur `main` et sur les tags `v*`, l'image est poussée sur GitHub Container
   Registry. Aucun secret à gérer (jeton GitHub intégré).

**Déploiement :** le cahier des charges autorise Heroku, Render ou Docker Compose local ;
Docker Compose local a été retenu, car c'est la seule option gratuite qui fait tourner
l'architecture complète (worker Celery, Redis, stockage objet, monitoring). Le déploiement est
automatisé jusqu'à l'image : chaque release produit une image testée et publiée, et la mise en
service se fait en une commande (`docker compose up -d`).

Image Docker en deux étapes, exécutée sans droits administrateur, healthcheck, migrations
appliquées au démarrage, Uvicorn (ASGI) pour le web et le même conteneur en rôle `worker`.

La CI a révélé un défaut que SQLite masquait : un test du traitement en arrière-plan fermait la
connexion de sa propre transaction sous PostgreSQL. Le test a été réécrit avec un vrai thread,
comme en production.

## 5. Monitoring, logs, métriques clés

- **Prometheus + Grafana** : `/metrics` (protégé par jeton) expose des métriques calculées
  depuis la base, donc cohérentes quel que soit le nombre de processus. Tableau de bord Grafana
  provisionné : rêves par heure, taux d'échec des appels IA, coût du mois vs budget, appels par
  minute, latence p95 par API, durée du traitement p50/p95, émotions.
- **Logs structurés JSON** avec `request_id` corrélant requête HTTP, appels API et pipeline.
- **Page Monitoring** dans l'application (staff) : succès et latences par API sur 7 jours,
  durée du traitement, coût du mois, dernières erreurs.
- **Sentry** (optionnel) pour les exceptions.
- **Santé** : `/healthz` (base de données), healthcheck Docker.
- **Mesures relevées** dans Grafana, sur l'architecture Docker complète (worker Celery + Redis),
  avec de vrais appels aux APIs :

  | Indicateur | Valeur |
  |---|---|
  | Traitement complet d'un rêve (envoi → image) | **p50 4,8 s / p95 5,2 s** |
  | Latence p95 Groq Whisper (transcription) | ≈ 0,9 s |
  | Latence p95 Groq gpt-oss-120b (analyse) | ≈ 1,0 s |
  | Latence p95 FLUX.1-schnell (image) | ≈ 2,9 s |
  | Taux d'échec des appels IA | 0 % (21 appels) |
  | Coût API du mois | 0,039 € sur 20 € |

  Les premières mesures, sur le serveur de développement (traitement en threads, sans Redis),
  donnaient p50 8,9 s / p95 10,6 s. L'écart dépend aussi de la latence des APIs au moment de la
  mesure : ces chiffres sont indicatifs, sur un petit nombre de rêves.

  ![Rêves créés et utilisateurs](images/grafana-reves-utilisateurs.png)
  ![Taux d'échec et coût du mois](images/grafana-echecs-cout.png)
  ![Appels IA par minute](images/grafana-appels-par-minute.png)
  ![Latence p95 des APIs](images/grafana-latence-p95.png)
  ![Durée totale du traitement d'un rêve](images/grafana-duree-traitement.png)

## 6. Performance et optimisation

- **Serveur ASGI (Uvicorn)** : une connexion temps réel ouverte ne bloque aucun thread.
- **Celery** : l'utilisateur n'attend jamais une API pendant l'envoi ; on augmente le débit en
  ajoutant des workers (`--scale worker=3`).
- **SSE + Redis pub/sub** : mise à jour instantanée au lieu d'interroger le serveur.
- **Cache versionné** : statistiques du tableau de bord recalculées seulement quand un rêve
  change ; les changements de statut intermédiaires n'invalident rien.
- **Audio Opus** : fichiers bien plus légers qu'en WAV.
- **Whisper Turbo et FLUX schnell** : les variantes les plus rapides de chaque famille.
- Un seul appel LLM produit titre, résumé, émotions **et** prompt d'image.
- Images WebP, servies avec `ETag` et cache navigateur 7 jours (`immutable`).
- Listes : champs volumineux non chargés (`defer`), pagination, index composites.
- Fichiers statiques compressés et versionnés (WhiteNoise), pool de connexions PostgreSQL
  (SR-24 : temps de réponse médian divisé par deux), sessions en cache.
- UX : progression par étape en direct, `loading="lazy"`, navigation clavier, libellés ARIA,
  alternative texte au micro.

## 7. Difficultés techniques rencontrées et solutions

Les deux difficultés qui ont coûté le plus de temps sont la **fuite de connexions PostgreSQL**
(SR-24) et les problèmes de **temps réel et de suppression** (course SSE, bug SR-22). Dans les
deux cas, le symptôme n'apparaissait qu'à certaines conditions (charge, ordre des événements,
suppression d'un rêve déjà traité), et il a fallu du temps pour remonter à la cause. Le
découpage en petits tickets, chacun avec sa branche, sa PR et son test de non-régression, a
permis d'isoler chaque problème et de le corriger sans effet de bord.

Hors technique, le projet a été mené **seul**, sans relecteur pour le code ni partage des
tâches, et la **gestion du temps** a été une contrainte constante.

Difficultés rencontrées et solutions apportées :
- **Modèle LLM retiré par le fournisseur** (`model_not_found`) : Llama 3.3 a disparu de Groq ;
  le modèle étant configurable, passage à `openai/gpt-oss-120b` sans modifier le code.
- **Réponses JSON tronquées** (`json_validate_failed`) : la réflexion du nouveau modèle consommait
  toute la limite de tokens avant le JSON → `reasoning_effort=low` et limite portée à 1 500 tokens.
- **Crédit Hugging Face épuisé** (HTTP 402) : la cascade a basculé automatiquement sur
  Pollinations, ce qui a validé le repli ; le crédit a ensuite été rechargé.
- **Fuite de connexions PostgreSQL sous Uvicorn** (bug SR-24) : révélée par le test de charge
  (erreur 500 « too many clients », 64 connexions restées ouvertes). Les connexions persistantes
  ne sont pas réutilisées par Django sous un serveur ASGI → pool de connexions ; 0 erreur et
  temps de réponse médian divisé par deux.
- **Erreur 500 à la suppression d'un rêve** (bug SR-22) : champ différé relu après suppression
  par un signal ; corrigé et couvert par un test (voir `docs/code_review.md`).
- **Partage des fichiers entre web et worker** : deux conteneurs ne voient pas le même disque →
  stockage objet S3 ; l'audio transite par une clé, pas par le message Celery.
- **MinIO abandonné** : ses images Docker communautaires ne sont plus publiées → RustFS,
  compatible S3, sans changer le code.
- **Risque de perte d'événements temps réel** : abonnement Redis ouvert avant la lecture en base.
- **Anciens volumes Docker** : une base PostgreSQL créée par une version antérieure entrait en
  conflit avec l'historique des migrations → volumes recréés (`docker compose down -v`).

## 8. Répartition du travail

Projet réalisé en autonomie, découpé en tickets Jira (projet `SR`, <https://harroldnous.atlassian.net/jira/software/projects/SR/boards/1>) :
une branche et une PR par ticket, fusion dans `develop`, CI au vert.

**Chronologie réelle** (date de fusion de chaque PR dans `develop`) :

| Date | Lot | Tickets Jira | PR |
|---|---|---|---|
| 7 déc. 2026 | Initialisation | SR-1 | |
| 7 déc. 2026 | Authentification | SR-2, SR-17, SR-18, SR-19, SR-21, SR-23 | #1 à #4 |
| 8 déc. 2026 | Email unique | SR-20 | #6 |
| 8 déc. 2026 | Modèle de données, enregistrement et historique | SR-5, SR-6 | #7, #8 |
| 9 déc. 2026 | Transcription, analyse émotionnelle | SR-7, SR-8 | #9, #12 |
| 10 déc. 2026 | Image, pipeline temps réel, tableau de bord | SR-9, SR-10, SR-11 | #13 à #15 |
| 10 déc. 2026 | Bug : suppression d'un rêve | SR-22 | #16 |
| 10 déc. 2026 | Quotas et budget, monitoring | SR-12, SR-13 | #17, #18 |
| 12 déc. 2026 | Docker et déploiement | SR-14 | #19 |
| 13 déc. 2026 | CI/CD | SR-15 | #20 |
| 13 déc. 2026 | Bug : connexions PostgreSQL sous charge | SR-24 | #21 |
| 14 déc. 2026 | Documentation, release v1.0.0 | SR-16 | |

**Organisation et temps passé**
- Travail organisé en **sprints d'une semaine** dans Jira, sur environ **deux semaines** au total.
- La partie la plus longue a été le **pipeline IA** : transcription, analyse, génération
  d'image, avec leurs timeouts, retries et replis.
- L'état des tickets se consulte directement sur le board Jira (lien ci-dessus).
