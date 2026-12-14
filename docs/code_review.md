# Préparation de la code review live (15 min)

Quatre sujets possibles, avec avant/après prêts à présenter.

---

## Ticket 1 (bug, SR-22) : « Erreur 500 à la suppression d'un rêve »

### Symptôme
Sur un rêve traité (avec image), cliquer sur « Supprimer » efface bien le rêve, mais
l'utilisateur obtient une **erreur 500** au lieu d'être renvoyé vers son historique.

### Méthodologie de debug
1. **Reproduire** : le test d'intégration `tests/integration/test_dreams.py::test_delete`
   échoue avec `Dream.DoesNotExist`.
2. **Isoler** : la vue `dream_delete` (`dreams/views.py`) chargeait le rêve avec
   `.only("id")`, pour ne lire que l'identifiant avant de supprimer.
3. **Cause** : après la suppression, le signal `post_delete` `cleanup_on_delete`
   (`dreams/signals.py`) lit `user_id` (invalidation du cache) et `image` (suppression du
   fichier). Ces champs étaient **différés** : Django tente de les relire en base… où la ligne
   n'existe plus, d'où l'exception et l'erreur 500.

### Avant
```python
dream = get_object_or_404(request.user.dreams.only("id"), pk=pk)
```

### Après
```python
# Chargement complet : le signal post_delete lit user_id et image après la suppression ;
# un champ différé (.only) serait relu en base, où la ligne n'existe plus (erreur 500).
dream = get_object_or_404(request.user.dreams, pk=pk)
```

### Test de non-régression
`test_delete_processed_dream_removes_image` traite un vrai rêve (image comprise), le supprime
et vérifie la redirection, le message « Rêve supprimé. », la disparition en base **et** la
suppression du fichier image.

### À retenir
- Une optimisation (`only`, `defer`) doit tenir compte de **tout** le code qui lira l'objet,
  y compris les signaux.
- Historique Git : `7f2b671` (correctif) et `4442eaf` (test), branche `fix/SR-22-suppression-reve`.

---

## Ticket 1 bis (bug, SR-24) : « Erreurs 500 sous charge »

### Symptôme
Invisible en développement : au test de charge (Locust, 50 utilisateurs), une erreur 500 sur
l'historique avec `FATAL: sorry, too many clients already`.

### Méthodologie de debug
1. **Mesurer** : rapport Locust (1 échec sur 3 094 requêtes) et logs JSON du serveur
   (trace `OperationalError`).
2. **Observer** : `select state, count(*) from pg_stat_activity` → **64 connexions** inactives
   restées ouvertes après le test, avec un seul processus web.
3. **Cause** : `CONN_MAX_AGE=600` garde une connexion par thread pour la réutiliser ; sous un
   serveur ASGI (Uvicorn), Django ne les réutilise pas et chaque requête en laisse une ouverte.

### Avant
```python
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=env_int("DB_CONN_MAX_AGE", 600),
        conn_health_checks=True,
    )
}
```

### Après
```python
DATABASES = {
    "default": dj_database_url.config(default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}
if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
    DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {
        "min_size": env_int("DB_POOL_MIN_SIZE", 1),
        "max_size": env_int("DB_POOL_MAX_SIZE", 10),
        "timeout": env_int("DB_POOL_TIMEOUT", 10),
    }
```

### Résultat mesuré
0 erreur, médiane 71 → 32 ms, p95 130 → 73 ms, connexions 64 → 11.

### À retenir
- Un réglage valable en WSGI peut devenir un bug en ASGI : toujours tester dans les conditions de
  production (même serveur, même base, en charge).
- Le test de charge fait partie de la stratégie de tests : il a trouvé ce que 274 tests
  fonctionnels ne pouvaient pas voir.

---

## Ticket 2 (refactor) : « Rendre les appels IA résilients »

### Avant (approche naïve)
```python
response = requests.post(url, files=..., headers=...)
text = response.json()["text"]
```
Problèmes : pas de timeout (un worker peut rester bloqué indéfiniment), une erreur 503
passagère fait échouer le rêve, aucune trace de latence ni de coût, code dupliqué pour
chaque fournisseur.

### Après
Une fonction unique `request_with_retry` (`dreams/services/http.py`) utilisée par tous les clients :
- timeout systématique ;
- retries uniquement sur les erreurs temporaires (408/425/429/5xx, réseau), backoff
  exponentiel + jitter, respect de `Retry-After` ;
- pas de retry sur les 4xx (inutile et coûteux) ;
- un `CallRecord` envoyé à un callback → table `ApiCall` (latence, tentatives, coût) ;
- exceptions typées (`ApiError`, `QuotaExceededError`) pour des messages utilisateur adaptés.

### Choix techniques à défendre
- **Testabilité** : `sleep` et `session` sont injectables → tests instantanés
  (`tests/unit/test_http.py`).
- **Lisibilité** : la logique métier (`pipeline.py`) ne contient plus de code réseau.
- **Performance / coût** : on n'insiste pas sur les erreurs définitives.
- **Découplage** : les services ne dépendent pas de Django, le callback fait le lien avec la base.

---

## Ticket 3 (choix de conception) : éviter une course dans le flux temps réel

### Risque
Avec une implémentation naïve, la page de détail pourrait rester sur « Transcription… »
alors que le rêve est terminé, et il faudrait recharger à la main.

### Cause : une course entre deux opérations
Implémentation naïve de la vue SSE :
1. lire l'état du rêve en base ;
2. s'abonner au canal Redis.

Si le worker publie un événement **entre** 1 et 2 (Groq est très rapide), personne ne
l'écoute : il est perdu, Redis pub/sub ne garde rien en mémoire.

### Solution retenue
Inverser l'ordre : s'abonner d'abord, puis lire l'état et l'envoyer. Un événement publié
pendant la lecture est alors mis en attente dans l'abonnement et relayé juste après
(voir `dreams/services/events.py::stream_events`). Le pire cas devient un doublon
d'événement, sans conséquence. En dernier filet, un polling HTMX toutes les 5 s reste actif.

### Test
`tests/unit/test_events.py::test_stream_relays_events_until_final` vérifie, avec un Redis
simulé, l'abonnement au bon canal, le keep-alive, le relais des étapes et l'arrêt sur
l'événement final.
