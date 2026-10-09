"""
Configuration locale de CréditPro.

Les secrets sont chargés depuis le fichier .env placé à la
racine du projet.

Les variables déjà définies dans l'environnement sont prioritaires.

Ce fichier conserve le fonctionnement de développement local.
La configuration de production sera définie séparément pour
PythonAnywhere.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv


# ==================================================
# CHEMINS ET VARIABLES D'ENVIRONNEMENT
# ==================================================

BASE_DIR = Path(__file__).resolve().parent.parent

# Ne remplace pas les variables déjà définies dans l'environnement.
load_dotenv(BASE_DIR / ".env", override=False)


# ==================================================
# CLÉ SECRÈTE ET ENVIRONNEMENT LOCAL
# ==================================================

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")

if not SECRET_KEY.strip():
    raise ImproperlyConfigured(
        "La variable DJANGO_SECRET_KEY est absente ou vide. "
        "Configurez-la dans l'environnement ou dans le fichier .env."
    )

# Développement local uniquement.
DEBUG = True

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "[::1]",
]


# ==================================================
# APPLICATIONS
# ==================================================

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "credit.apps.CreditConfig",
]


# ==================================================
# MIDDLEWARES
# ==================================================

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]


# ==================================================
# ROUTAGE ET TEMPLATES
# ==================================================

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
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

WSGI_APPLICATION = "config.wsgi.application"


# ==================================================
# BASE DE DONNÉES LOCALE
# ==================================================

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        "OPTIONS": {
            "transaction_mode": "IMMEDIATE",
            "timeout": 20,
        },
    },
}


# ==================================================
# VALIDATION DES MOTS DE PASSE
# ==================================================

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "MinimumLengthValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "CommonPasswordValidator"
        ),
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "NumericPasswordValidator"
        ),
    },
]


# ==================================================
# LANGUE ET FUSEAU HORAIRE
# ==================================================

LANGUAGE_CODE = "fr"

# Conservation du fuseau actuel du projet.
TIME_ZONE = "UTC"

USE_I18N = True
USE_TZ = True


# ==================================================
# FICHIERS STATIQUES
# ==================================================

STATIC_URL = "/static/"

# Destination de la commande collectstatic.
STATIC_ROOT = BASE_DIR / "staticfiles"


# ==================================================
# CLÉS PRIMAIRES
# ==================================================

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ==================================================
# EMAILS — CONFIGURATION PAR VARIABLES D'ENVIRONNEMENT
# ==================================================

# Par défaut, les emails sont affichés dans le terminal local.
# Pour un envoi réel, le backend SMTP doit être défini
# explicitement dans l'environnement.
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend",
)

EMAIL_HOST = os.environ.get("EMAIL_HOST", "")

try:
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
except ValueError as exc:
    raise ImproperlyConfigured(
        "La variable EMAIL_PORT doit contenir un nombre entier."
    ) from exc

EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")

# Configuration STARTTLS prévue pour Brevo sur le port 587.
EMAIL_USE_TLS = True
EMAIL_USE_SSL = False

DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    "CréditPro <notifications@creditprogestion.com>",
)

EMAIL_TIMEOUT = 10

# Refuser une configuration SMTP incomplète.
if EMAIL_BACKEND == "django.core.mail.backends.smtp.EmailBackend":
    required_email_settings = {
        "EMAIL_HOST": EMAIL_HOST,
        "EMAIL_HOST_USER": EMAIL_HOST_USER,
        "EMAIL_HOST_PASSWORD": EMAIL_HOST_PASSWORD,
    }

    missing_email_settings = [
        name
        for name, value in required_email_settings.items()
        if not value.strip()
    ]

    if missing_email_settings:
        raise ImproperlyConfigured(
            "Configuration SMTP incomplète. Variables absentes ou vides : "
            + ", ".join(missing_email_settings)
            + "."
        )

    if not 1 <= EMAIL_PORT <= 65535:
        raise ImproperlyConfigured(
            "La variable EMAIL_PORT doit être comprise entre 1 et 65535."
        )


# ==================================================
# SESSIONS ET COOKIES
# ==================================================

SESSION_ENGINE = "django.contrib.sessions.backends.db"

SESSION_COOKIE_HTTPONLY = True

SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# Développement local en HTTP uniquement.
# Ces valeurs seront remplacées en production sous HTTPS.
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False


# ==================================================
# HTTPS — DÉVELOPPEMENT LOCAL
# ==================================================

SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0