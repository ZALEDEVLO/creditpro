"""
Configuration de production de CréditPro sur PythonAnywhere.

Les paramètres communs sont hérités de settings.py.
Les secrets sont lus depuis l'environnement ou le .env privé
du serveur, chargé par settings.py.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *
from .settings import _lire_booleen_environnement


def required_env(name):
    value = os.environ.get(name, "")

    if not value.strip():
        raise ImproperlyConfigured(
            f"La variable de production {name} est absente ou vide."
        )

    return value


# ==================================================
# ENVIRONNEMENT DE PRODUCTION
# ==================================================

DEBUG = False

ALLOWED_HOSTS = [
    "www.creditprogestion.com",
]

CSRF_TRUSTED_ORIGINS = [
    "https://www.creditprogestion.com",
]


# ==================================================
# BASE MYSQL — AUCUN REPLI VERS SQLITE
# ==================================================

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": required_env("MYSQL_DATABASE"),
        "USER": required_env("MYSQL_USER"),
        "PASSWORD": required_env("MYSQL_PASSWORD"),
        "HOST": required_env("MYSQL_HOST"),
        "PORT": "3306",
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "charset": "utf8mb4",
            "isolation_level": "read committed",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    },
}


# ==================================================
# EMAILS — BREVO SMTP
# ==================================================

EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"

EMAIL_HOST = "smtp-relay.brevo.com"
EMAIL_PORT = 587

EMAIL_HOST_USER = required_env("EMAIL_HOST_USER")
EMAIL_HOST_PASSWORD = required_env("EMAIL_HOST_PASSWORD")

EMAIL_USE_TLS = True
EMAIL_USE_SSL = False
EMAIL_TIMEOUT = 10

DEFAULT_FROM_EMAIL = (
    "CréditPro <notifications@creditprogestion.com>"
)

SERVER_EMAIL = DEFAULT_FROM_EMAIL


# ==================================================
# SESSIONS ET COOKIES — HTTPS
# ==================================================

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"


# ==================================================
# SÉCURITÉ
# ==================================================

# La redirection HTTP vers HTTPS sera activée dans PythonAnywhere,
# après l'installation du certificat HTTPS.
SECURE_SSL_REDIRECT = False

SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# HSTS sera activé après validation du fonctionnement HTTPS.
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False


# ==================================================
# PAIEMENTS — DÉSACTIVÉS EN PRODUCTION
# ==================================================

# Activation live explicite, independante des variables du sandbox.
PAYDUNYA_DEPLOYMENT_ENVIRONMENT = "production"
PAYDUNYA_MODE = "live"
PAYDUNYA_TEST_ATTRIBUTION_ENABLED = False
PAYDUNYA_ENABLED = _lire_booleen_environnement("PAYDUNYA_LIVE_ENABLED", defaut=False)
PAYDUNYA_LIVE_ATTRIBUTION_ENABLED = _lire_booleen_environnement(
    "PAYDUNYA_LIVE_ATTRIBUTION_ENABLED", defaut=False,
)
PAYDUNYA_MASTER_KEY = os.environ.get("PAYDUNYA_LIVE_MASTER_KEY", "").strip()
PAYDUNYA_PRIVATE_KEY = os.environ.get("PAYDUNYA_LIVE_PRIVATE_KEY", "").strip()
PAYDUNYA_TOKEN = os.environ.get("PAYDUNYA_LIVE_TOKEN", "").strip()
PAYDUNYA_PUBLIC_BASE_URL = "https://www.creditprogestion.com"
PAYDUNYA_STORE_NAME = "CreditPro — Abonnements"

if PAYDUNYA_ENABLED:
    if not PAYDUNYA_LIVE_ATTRIBUTION_ENABLED:
        raise ImproperlyConfigured("Activer l'attribution live avant d'accepter des paiements reels.")
    for _nom in ("PAYDUNYA_LIVE_MASTER_KEY", "PAYDUNYA_LIVE_PRIVATE_KEY", "PAYDUNYA_LIVE_TOKEN"):
        required_env(_nom)
    if PAYDUNYA_PRIVATE_KEY.startswith("test_"):
        raise ImproperlyConfigured("La cle privee live ne doit pas etre une cle sandbox.")
