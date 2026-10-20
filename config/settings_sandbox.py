"""
Configuration isolée de CréditPro pour les essais de l'application.

À sélectionner explicitement avec :
    --settings=config.settings_sandbox

Ne pas utiliser comme configuration de production.
Ne pas importer ce fichier depuis settings.py.

Cet environnement utilise une base de données, des stockages
et des cookies distincts de la configuration locale habituelle.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


# ==================================================
# IDENTITÉ DE L'ENVIRONNEMENT
# ==================================================
DEBUG = False


# ==================================================
# CLÉ DJANGO DISTINCTE
# ==================================================
SECRET_KEY = os.environ.get(
    "DJANGO_SANDBOX_SECRET_KEY",
    "",
).strip()

if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SANDBOX_SECRET_KEY est absente ou vide."
    )

if SECRET_KEY == os.environ.get(
    "DJANGO_SECRET_KEY",
    "",
).strip():
    raise ImproperlyConfigured(
        "La clé Django sandbox doit être différente "
        "de la clé Django habituelle."
    )

SECRET_KEY_FALLBACKS = []


# ==================================================
# HÔTES DU SANDBOX
# ==================================================
ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "[::1]",
    "shading-untamed-curtsy.ngrok-free.dev",
]

CSRF_TRUSTED_ORIGINS = [
    "https://shading-untamed-curtsy.ngrok-free.dev",
]

USE_X_FORWARDED_HOST = False

# La reconnaissance du schéma HTTPS est effectuée par Waitress.
# Django utilise le schéma WSGI fourni par le serveur.
SECURE_PROXY_SSL_HEADER = None


# ==================================================
# BASE ET STOCKAGES DÉDIÉS
# ==================================================
SANDBOX_ROOT = BASE_DIR / "sandbox_data"  # noqa: F405

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": SANDBOX_ROOT / "db.sqlite3",
        "OPTIONS": {
            "transaction_mode": "IMMEDIATE",
            "timeout": 20,
        },
    },
}

MEDIA_ROOT = SANDBOX_ROOT / "private_media"
MEDIA_URL = "/fichiers-prives/"

STATIC_ROOT = SANDBOX_ROOT / "staticfiles"
STATIC_URL = "/static/"


# ==================================================
# EMAILS — AUCUN ENVOI SMTP
# ==================================================
EMAIL_BACKEND = (
    "django.core.mail.backends.console.EmailBackend"
)

EMAIL_HOST = ""
EMAIL_HOST_USER = ""
EMAIL_HOST_PASSWORD = ""

DEFAULT_FROM_EMAIL = "CreditPro Sandbox <sandbox@example.com>"
SERVER_EMAIL = "sandbox@example.com"


# ==================================================
# SESSIONS ET COOKIES DISTINCTS
# ==================================================
SESSION_ENGINE = "django.contrib.sessions.backends.db"

SESSION_COOKIE_NAME = "creditpro_sandbox_sessionid"
CSRF_COOKIE_NAME = "creditpro_sandbox_csrftoken"

SESSION_COOKIE_DOMAIN = None
CSRF_COOKIE_DOMAIN = None

SESSION_COOKIE_HTTPONLY = True

SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True


# ==================================================
# CACHE DÉDIÉ AU PROCESSUS SANDBOX
# ==================================================
CACHES = {
    "default": {
        "BACKEND": (
            "django.core.cache.backends.locmem.LocMemCache"
        ),
        "LOCATION": "creditpro-sandbox",
        "KEY_PREFIX": "creditpro-sandbox",
    },
}


# ==================================================
# HTTPS — SANDBOX DERRIÈRE NGROK
# ==================================================
SECURE_SSL_REDIRECT = True

SECURE_SSL_HOST = "shading-untamed-curtsy.ngrok-free.dev"

# Pas de politique HSTS persistante pendant ces essais temporaires.
SECURE_HSTS_SECONDS = 0


# ==================================================
# DIFFUSION DES FICHIERS STATIQUES — SANDBOX UNIQUEMENT
# ==================================================
MIDDLEWARE = list(MIDDLEWARE)  # noqa: F405

_position_securite = MIDDLEWARE.index(
    "django.middleware.security.SecurityMiddleware"
)

MIDDLEWARE.insert(
    _position_securite + 1,
    "whitenoise.middleware.WhiteNoiseMiddleware",
)

WHITENOISE_AUTOREFRESH = False
WHITENOISE_USE_FINDERS = False
WHITENOISE_MAX_AGE = 60
