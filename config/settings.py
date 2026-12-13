"""Configuration Django du Synthétiseur de rêves.

Toute la configuration sensible ou dépendante de l'environnement est lue
depuis les variables d'environnement (fichier ``.env`` en local).
Voir ``.env.example``.
"""

import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    """Lit une variable d'environnement booléenne.

    Args:
        name: Nom de la variable.
        default: Valeur si la variable est absente.

    Returns:
        La valeur booléenne interprétée.
    """
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    """Lit une variable d'environnement entière.

    Args:
        name: Nom de la variable.
        default: Valeur si la variable est absente ou invalide.

    Returns:
        La valeur entière.
    """
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def env_list(name: str, default: str = "") -> list[str]:
    """Lit une liste séparée par des virgules.

    Args:
        name: Nom de la variable.
        default: Valeur par défaut (chaîne séparée par des virgules).

    Returns:
        La liste des éléments non vides.
    """
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


# --- Sécurité ---------------------------------------------------------------
# DJANGO_ENV=production active le durcissement HTTPS (site servi derrière un proxy TLS).
IS_PRODUCTION = os.getenv("DJANGO_ENV", "development") == "production"
DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-change-me")
if IS_PRODUCTION and SECRET_KEY == "dev-insecure-change-me":
    raise RuntimeError("DJANGO_SECRET_KEY doit être défini en production.")
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = [
    f"https://{host}"
    for host in ALLOWED_HOSTS
    if host not in {"localhost", "127.0.0.1", "web", "*"}
]

if IS_PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 3600)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    SECURE_REFERRER_POLICY = "same-origin"
    # Les sondes internes (Docker, Prometheus) parlent HTTP.
    SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^metrics$"]

# --- Applications -----------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core",
    "accounts",
    "dreams",
]

MIDDLEWARE = [
    "core.middleware.RequestLogMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Fichiers statiques servis par l'application (Uvicorn ne les sert pas).
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- Base de données --------------------------------------------------------
# SQLite en local, PostgreSQL via DATABASE_URL.
# Pas de connexions persistantes (CONN_MAX_AGE) : sous un serveur ASGI (Uvicorn), Django ne
# les réutilise pas et chaque requête en laisse une ouverte jusqu'à saturer PostgreSQL
# (« too many clients already »). Avec PostgreSQL, un pool de connexions par processus
# (Django 5.1+, psycopg_pool) réutilise un petit nombre de connexions en toute sécurité.
DATABASES = {"default": dj_database_url.config(default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")}
if DATABASES["default"]["ENGINE"] == "django.db.backends.postgresql":
    DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {
        "min_size": env_int("DB_POOL_MIN_SIZE", 1),
        "max_size": env_int("DB_POOL_MAX_SIZE", 10),
        "timeout": env_int("DB_POOL_TIMEOUT", 10),
    }
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Redis : cache, sessions, file de tâches, événements temps réel ----------
# Sans REDIS_URL, l'application fonctionne en mode dégradé (cache mémoire,
# traitement en threads, polling) : utile pour les tests et un hébergement minimal.
REDIS_URL = os.getenv("REDIS_URL", "").rstrip("/")


def redis_db(index: int) -> str:
    """Construit l'URL d'une base Redis logique.

    Args:
        index: Numéro de base (0 : Celery, 1 : cache, 2 : événements).

    Returns:
        L'URL complète, ou une chaîne vide si Redis n'est pas configuré.
    """
    return f"{REDIS_URL}/{index}" if REDIS_URL else ""


if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": redis_db(1),
            "KEY_PREFIX": "reves",
            "TIMEOUT": 600,
        }
    }
    SESSION_ENGINE = "django.contrib.sessions.backends.cached_db"
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# --- Authentification -------------------------------------------------------
# Politique de mot de passe : 13 caractères minimum, au moins une lettre et un chiffre,
# pas trop proche du nom ou de l'e-mail, pas dans la liste des mots de passe courants.
PASSWORD_MIN_LENGTH = env_int("PASSWORD_MIN_LENGTH", 13)
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": PASSWORD_MIN_LENGTH},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "accounts.validators.LettersAndDigitsValidator"},
]
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "dreams:list"
LOGOUT_REDIRECT_URL = "core:home"
# Limitation des tentatives de connexion (accounts/throttle.py).
LOGIN_MAX_ATTEMPTS = env_int("LOGIN_MAX_ATTEMPTS", 5)
LOGIN_MAX_ATTEMPTS_PER_IP = env_int("LOGIN_MAX_ATTEMPTS_PER_IP", 20)
LOGIN_LOCK_MINUTES = env_int("LOGIN_LOCK_MINUTES", 15)

# --- Emails -----------------------------------------------------------------
# Avec EMAIL_HOST_USER renseigné (Gmail : mot de passe d'application), les emails
# partent réellement en SMTP ; sinon ils s'affichent dans la console
# (développement, tests, CI) et aucun identifiant n'est nécessaire.
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend"
    if EMAIL_HOST_USER
    else "django.core.mail.backends.console.EmailBackend"
)
EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = env_int("EMAIL_TIMEOUT", 10)
DEFAULT_FROM_EMAIL = os.getenv(
    "DEFAULT_FROM_EMAIL", f"Synthétiseur de rêves <{EMAIL_HOST_USER or 'noreply@localhost'}>"
)
# Durée de validité des liens envoyés par email (activation), en secondes.
PASSWORD_RESET_TIMEOUT = env_int("ACCOUNT_LINK_TIMEOUT", 3 * 24 * 3600)

# --- Internationalisation ---------------------------------------------------
LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"
USE_I18N = True
USE_TZ = True

# --- Fichiers statiques -----------------------------------------------------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# Images générées des rêves (servies par une vue qui vérifie le propriétaire).
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
STATICFILES_DIRS = [BASE_DIR / "static"]

# Stockage objet S3 (MinIO en local, Cloudflare R2 / AWS S3 en production) si configuré :
# le serveur web et le worker Celery partagent alors les images et l'audio temporaire.
AWS_STORAGE_BUCKET_NAME = os.getenv("S3_BUCKET", "")
if AWS_STORAGE_BUCKET_NAME:
    DEFAULT_STORAGE = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": AWS_STORAGE_BUCKET_NAME,
            "endpoint_url": os.getenv("S3_ENDPOINT_URL") or None,
            "access_key": os.getenv("S3_ACCESS_KEY", ""),
            "secret_key": os.getenv("S3_SECRET_KEY", ""),
            "region_name": os.getenv("S3_REGION", "us-east-1"),
            "default_acl": None,
            "querystring_auth": True,
            "file_overwrite": False,
            "addressing_style": "path",
            "signature_version": "s3v4",
        },
    }
else:
    DEFAULT_STORAGE = {"BACKEND": "django.core.files.storage.FileSystemStorage"}

STORAGES = {
    "default": DEFAULT_STORAGE,
    "staticfiles": {
        "BACKEND": (
            "whitenoise.storage.CompressedManifestStaticFilesStorage"
            if IS_PRODUCTION
            else "django.contrib.staticfiles.storage.StaticFilesStorage"
        )
    },
}

# Uploads audio : limite stricte pour protéger la mémoire du serveur.
MAX_AUDIO_MB = env_int("MAX_AUDIO_MB", 10)
DATA_UPLOAD_MAX_MEMORY_SIZE = (MAX_AUDIO_MB + 1) * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = DATA_UPLOAD_MAX_MEMORY_SIZE

# --- Logs (JSON sur stdout ; LOG_PLAIN=1 pour un format texte en local) -------
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "core.logging.JsonFormatter"},
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "plain" if env_bool("LOG_PLAIN", False) else "json",
        }
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.server": {"level": "WARNING"},
        "dreams": {"level": LOG_LEVEL, "propagate": True},
    },
}

# --- Paramètres métier et IA ------------------------------------------------
DREAMS = {
    # "live" : vraies APIs ; "fake" : réponses simulées (tests, démo hors-ligne).
    "AI_MODE": os.getenv("AI_MODE", "live"),
    # "celery" : worker séparé (défaut si Redis) ; "thread" : pool en mémoire ;
    # "sync" : traitement dans la requête (tests).
    "PIPELINE_MODE": os.getenv("PIPELINE_MODE", "celery" if REDIS_URL else "thread"),
    "PIPELINE_WORKERS": env_int("PIPELINE_WORKERS", 2),
    # Un rêve bloqué plus longtemps que ce délai est marqué en échec (tâche périodique).
    "STUCK_AFTER_MINUTES": env_int("STUCK_AFTER_MINUTES", 10),
    # Jeton requis pour lire /metrics (Prometheus). Vide : endpoint désactivé.
    "METRICS_TOKEN": os.getenv("METRICS_TOKEN", ""),
    # Cache des statistiques du tableau de bord (secondes).
    "DASHBOARD_CACHE_SECONDS": env_int("DASHBOARD_CACHE_SECONDS", 600),
    "GROQ_API_KEY": os.getenv("GROQ_API_KEY", ""),
    "GROQ_BASE_URL": os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
    "GROQ_STT_MODEL": os.getenv("GROQ_STT_MODEL", "whisper-large-v3-turbo"),
    "GROQ_LLM_MODEL": os.getenv("GROQ_LLM_MODEL", "openai/gpt-oss-120b"),
    # Effort de réflexion du LLM (low/medium/high) ; vide si le modèle ne raisonne pas.
    "GROQ_REASONING_EFFORT": os.getenv("GROQ_REASONING_EFFORT", "low"),
    "HF_TOKEN": os.getenv("HF_TOKEN", ""),
    "HF_IMAGE_MODEL": os.getenv("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell"),
    "HF_PROVIDER": os.getenv("HF_PROVIDER", "auto"),
    "POLLINATIONS_FALLBACK": env_bool("POLLINATIONS_FALLBACK", True),
    "HTTP_TIMEOUT": env_int("HTTP_TIMEOUT", 30),
    "IMAGE_TIMEOUT": env_int("IMAGE_TIMEOUT", 60),
    "IMAGE_SIZE": env_int("IMAGE_SIZE", 768),
    "MAX_RETRIES": env_int("MAX_RETRIES", 2),
    "MAX_AUDIO_SECONDS": env_int("MAX_AUDIO_SECONDS", 300),
    # Quota de rêves par utilisateur et par jour (le personnel n'est pas limité).
    "DAILY_DREAM_QUOTA": env_int("DAILY_DREAM_QUOTA", 10),
    # Budget mensuel des APIs payantes ; au-delà de 90 %, on bascule sur les solutions gratuites.
    "MONTHLY_BUDGET_EUR": env_int("MONTHLY_BUDGET_EUR", 20),
    "BUDGET_GUARD_RATIO": 0.9,
}

# --- Celery -----------------------------------------------------------------
CELERY_BROKER_URL = redis_db(0) or "memory://"
CELERY_RESULT_BACKEND = None  # on ne lit jamais les résultats : l'état est en base
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_ACKS_LATE = True  # tâche réattribuée si le worker meurt en cours de route
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1  # tâches longues : pas de réservation en avance
CELERY_TASK_SOFT_TIME_LIMIT = 150
CELERY_TASK_TIME_LIMIT = 180
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = TIME_ZONE
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BEAT_SCHEDULE = {
    "cleanup-stuck-dreams": {"task": "dreams.cleanup_stuck_dreams", "schedule": 300.0},
}

# --- Sentry (optionnel) -----------------------------------------------------
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
if SENTRY_DSN:  # pragma: no cover - dépend d'un compte Sentry
    import sentry_sdk

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_RATE", "0.2")),
        send_default_pii=False,
    )
