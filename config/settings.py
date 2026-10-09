"""
Configuration locale de CréditPro.

Les secrets sont chargés depuis le fichier .env placé à la
racine du projet.

Ce fichier conserve le fonctionnement de développement local.
La configuration de production sera ajoutée séparément avant
la mise en ligne sur PythonAnywhere.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv


# ==================================================
# CHEMINS ET VARIABLES D'ENVIRONNEMENT
# ==================================================

BASE_DIR = Path(__file__).resolve().parent.parent

# Les variables déjà définies dans l'environnement sont prioritaires.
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
# BASE DE DONNÉES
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
# EMAILS — DÉVELOPPEMENT LOCAL UNIQUEMENT
# ==================================================

# Les emails sont affichés dans le terminal local.
# Le backend SMTP sera configuré avant le déploiement.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

DEFAULT_FROM_EMAIL = "CréditPro <no-reply@example.com>"

EMAIL_TIMEOUT = 10


# ==================================================
# SESSIONS ET COOKIES
# ==================================================

SESSION_ENGINE = "django.contrib.sessions.backends.db"

SESSION_COOKIE_HTTPONLY = True

SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# Valeurs adaptées au serveur local en HTTP uniquement.
# La configuration de production utilisera HTTPS.
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False

SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0