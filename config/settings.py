"""
Configuration locale de CréditPro.

Les secrets sont chargés depuis le fichier .env placé à la
racine du projet.

Les variables déjà définies dans l'environnement sont prioritaires.

Ce fichier conserve le fonctionnement de développement local.
La configuration de production est définie séparément pour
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

load_dotenv(BASE_DIR / ".env", override=False)


# ==================================================
# LECTURE DES BOOLÉENS D'ENVIRONNEMENT
# ==================================================
def _lire_booleen_environnement(nom, *, defaut=False):
    valeur = os.environ.get(nom)

    if valeur is None:
        return defaut

    valeur = valeur.strip().lower()

    if valeur in {"1", "true", "yes", "on"}:
        return True

    if valeur in {"0", "false", "no", "off"}:
        return False

    raise ImproperlyConfigured(
        f"La variable {nom} doit contenir un booléen valide "
        "(true/false ou 1/0)."
    )


# ==================================================
# CLÉ SECRÈTE ET ENVIRONNEMENT LOCAL
# ==================================================
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")

if not SECRET_KEY.strip():
    raise ImproperlyConfigured(
        "La variable DJANGO_SECRET_KEY est absente ou vide. "
        "Configurez-la dans l'environnement ou dans le fichier .env."
    )

DEBUG = True

ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "[::1]",
    "shading-untamed-curtsy.ngrok-free.dev",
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
                "credit.context_processors.navigation_proprietaire",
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
TIME_ZONE = "UTC"

USE_I18N = True
USE_TZ = True


# ==================================================
# FICHIERS STATIQUES
# ==================================================
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"


# ==================================================
# IMAGES PRIVÉES DES PROPRIÉTAIRES
# ==================================================
MEDIA_ROOT = BASE_DIR / "private_media"

# Préfixe du stockage uniquement.
# Aucune route publique ne doit exposer ce dossier.
MEDIA_URL = "/fichiers-prives/"

# Permissions pour les nouveaux fichiers et dossiers.
# L'effet exact dépend du système d'exploitation.
FILE_UPLOAD_PERMISSIONS = 0o600
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o700


# ==================================================
# CLÉS PRIMAIRES
# ==================================================
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ==================================================
# EMAILS — VARIABLES D'ENVIRONNEMENT
# ==================================================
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

EMAIL_USE_TLS = True
EMAIL_USE_SSL = False

DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    "CréditPro <notifications@creditprogestion.com>",
)

EMAIL_TIMEOUT = 10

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

# Développement local en HTTP.
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False


# ==================================================
# HTTPS — DÉVELOPPEMENT LOCAL
# ==================================================
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0


# ==================================================
# PAYDUNYA — INTEGRATION SANDBOX DES ABONNEMENTS
# ==================================================

# Interrupteur de l'integration.
# Les services devront verifier ce reglage avant tout appel.
PAYDUNYA_ENABLED = _lire_booleen_environnement(
    "PAYDUNYA_ENABLED",
    defaut=False,
)

# Cette premiere integration accepte exclusivement le mode test.
PAYDUNYA_MODE = os.environ.get(
    "PAYDUNYA_MODE",
    "test",
).strip().lower()

if PAYDUNYA_MODE != "test":
    raise ImproperlyConfigured(
        "Cette integration PayDunya accepte uniquement "
        "PAYDUNYA_MODE=test. "
        "Le passage en production n'est pas encore implemente."
    )


# Identifiants : ne jamais les afficher dans les logs,
# les templates ou les reponses HTTP.
PAYDUNYA_MASTER_KEY = os.environ.get(
    "PAYDUNYA_MASTER_KEY",
    "",
).strip()

PAYDUNYA_PRIVATE_KEY = os.environ.get(
    "PAYDUNYA_PRIVATE_KEY",
    "",
).strip()

PAYDUNYA_TOKEN = os.environ.get(
    "PAYDUNYA_TOKEN",
    "",
).strip()


# Nom affiche sur les factures de test.
PAYDUNYA_STORE_NAME = os.environ.get(
    "PAYDUNYA_STORE_NAME",
    "CreditPro — Abonnements TEST",
).strip()


# Endpoint fixe : aucune URL de prestataire issue du navigateur.
PAYDUNYA_SANDBOX_API_BASE_URL = (
    "https://app.paydunya.com/sandbox-api/v1"
)


# Origine publique HTTPS du serveur de developpement.
# A renseigner plus tard pour les retours et l'IPN.
# Exemple de forme attendue : https://domaine-de-test
# Ne pas mettre de chemin ni de slash final.
PAYDUNYA_PUBLIC_BASE_URL = os.environ.get(
    "PAYDUNYA_PUBLIC_BASE_URL",
    "",
).strip().rstrip("/")


# Autorisation distincte pour attribuer des periodes
# a partir de paiements sandbox.
# A laisser desactivee hors d'une base de developpement isolee.
# Le futur service d'attribution devra verifier ce reglage.
PAYDUNYA_TEST_ATTRIBUTION_ENABLED = _lire_booleen_environnement(
    "PAYDUNYA_TEST_ATTRIBUTION_ENABLED",
    defaut=False,
)


# Controle de presence uniquement, pas validation des cles.
if PAYDUNYA_ENABLED:
    identifiants_paydunya = {
        "PAYDUNYA_MASTER_KEY": PAYDUNYA_MASTER_KEY,
        "PAYDUNYA_PRIVATE_KEY": PAYDUNYA_PRIVATE_KEY,
        "PAYDUNYA_TOKEN": PAYDUNYA_TOKEN,
    }

    identifiants_manquants = [
        nom
        for nom, valeur in identifiants_paydunya.items()
        if (
            not valeur
            or valeur.upper().startswith("REMPLACER")
            or set(valeur) == {"*"}
        )
    ]

    if identifiants_manquants:
        raise ImproperlyConfigured(
            "Configuration PayDunya incomplete. "
            "Variables absentes ou non renseignees : "
            + ", ".join(identifiants_manquants)
            + "."
        )

    if not PAYDUNYA_STORE_NAME:
        raise ImproperlyConfigured(
            "PAYDUNYA_STORE_NAME ne doit pas etre vide."
        )

CSRF_TRUSTED_ORIGINS = [
    "https://shading-untamed-curtsy.ngrok-free.dev",
]

# Paiements désactivés en production.
PAYDUNYA_ENABLED = False
PAYDUNYA_TEST_ATTRIBUTION_ENABLED = False
