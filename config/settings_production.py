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


# ==================================================
# NAFORE OIDC - FOURNISSEUR (ETEINT PAR DEFAUT)
# ==================================================

from pathlib import Path as _Path

INSTALLED_APPS = list(INSTALLED_APPS)
if "oauth2_provider" not in INSTALLED_APPS:
    INSTALLED_APPS.append("oauth2_provider")

MIDDLEWARE = list(MIDDLEWARE)
if "credit.nafore_oidc.middleware.GardeNaforeOIDC" not in MIDDLEWARE:
    MIDDLEWARE.append("credit.nafore_oidc.middleware.GardeNaforeOIDC")

ROOT_URLCONF = "config.urls_production"

NAFORE_OIDC_ISSUER = "https://www.creditprogestion.com/liaison/nafore/oidc"


def _entier_positif_env(nom):
    valeur = os.environ.get(nom, "").strip()
    if valeur.isascii() and valeur.isdigit() and int(valeur) > 0:
        return int(valeur)
    return None


CREDITPRO_NAFORE_OIDC_ENABLED = (
    _lire_booleen_environnement("CREDITPRO_NAFORE_OIDC_ENABLED", defaut=False) is True
)
CREDITPRO_NAFORE_OIDC_PROPRIETAIRE_ID = _entier_positif_env("CREDITPRO_NAFORE_OIDC_PROPRIETAIRE_ID")
CREDITPRO_NAFORE_OIDC_CLIENT_ID = os.environ.get("CREDITPRO_NAFORE_OIDC_CLIENT_ID", "").strip() or None
CREDITPRO_NAFORE_OIDC_REDIRECT_URI = os.environ.get("CREDITPRO_NAFORE_OIDC_REDIRECT_URI", "").strip() or None

if CREDITPRO_NAFORE_OIDC_ENABLED:
    from credit.nafore_oidc.configuration import parametres_fournisseur

    OAUTH2_PROVIDER = parametres_fournisseur(
        _Path(required_env("CREDITPRO_NAFORE_OIDC_RSA_KEY_FILE")).read_text(encoding="utf-8"),
        NAFORE_OIDC_ISSUER,
    )
else:
    OAUTH2_PROVIDER = {}


# ==================================================
# MA BOUTIQUE - BOUTON VERS NAFORE (ETEINT PAR DEFAUT)
# ==================================================

CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE = (
    _lire_booleen_environnement("CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE", defaut=False) is True
)
CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID = _entier_positif_env("CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID")
CREDITPRO_MA_BOUTIQUE_SSO_URL = os.environ.get("CREDITPRO_MA_BOUTIQUE_SSO_URL", "").strip() or None
