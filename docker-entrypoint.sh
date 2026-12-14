#!/bin/sh
# Point d'entrée unique de l'image : le même conteneur sert de web ou de worker.
#   web    : migrations puis serveur ASGI Uvicorn (HTTP + flux temps réel)
#   worker : worker Celery (+ planificateur des tâches périodiques)
set -e
ROLE="${1:-web}"

case "$ROLE" in
  web)
    python manage.py migrate --noinput
    python manage.py ensure_bucket
    exec uvicorn config.asgi:application \
      --host 0.0.0.0 --port "${PORT:-8000}" \
      --workers "${WEB_CONCURRENCY:-2}" \
      --proxy-headers --forwarded-allow-ips="*" \
      --timeout-keep-alive 75 \
      --no-access-log
    ;;
  worker)
    exec celery -A config worker -B \
      --loglevel "${CELERY_LOG_LEVEL:-INFO}" \
      --concurrency "${CELERY_CONCURRENCY:-4}" \
      --schedule /tmp/celerybeat-schedule
    ;;
  *)
    exec "$@"
    ;;
esac
