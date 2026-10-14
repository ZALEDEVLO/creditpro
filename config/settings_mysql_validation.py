"""
Configuration dédiée à la validation de CréditPro sur MySQL.

Ce fichier n'est pas une configuration de production.

La configuration locale SQLite reste dans config/settings.py.
Les paramètres MySQL sont chargés depuis l'environnement
ou depuis le fichier .env déjà chargé par les paramètres locaux.

Les deux bases configurées doivent être réservées à la validation.
Aucune donnée métier réelle ne doit y être conservée.
"""

import os

from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403


# ==================================================
# LECTURE DES VARIABLES OBLIGATOIRES
# ==================================================
def _variable_obligatoire(nom, *, conserver_espaces=False):
    valeur = os.environ.get(nom, "")

    if not valeur.strip():
        raise ImproperlyConfigured(
            f"La variable {nom} est absente ou vide. "
            "Cette configuration ne peut pas utiliser SQLite "
            "comme solution de remplacement."
        )

    if conserver_espaces:
        return valeur

    return valeur.strip()


MYSQL_VALIDATION_HOST = _variable_obligatoire(
    "MYSQL_VALIDATION_HOST",
)

MYSQL_VALIDATION_USER = _variable_obligatoire(
    "MYSQL_VALIDATION_USER",
)

MYSQL_VALIDATION_PASSWORD = _variable_obligatoire(
    "MYSQL_VALIDATION_PASSWORD",
    conserver_espaces=True,
)

MYSQL_VALIDATION_NAME = _variable_obligatoire(
    "MYSQL_VALIDATION_NAME",
)

MYSQL_VALIDATION_TEST_NAME = _variable_obligatoire(
    "MYSQL_VALIDATION_TEST_NAME",
)


try:
    MYSQL_VALIDATION_PORT = int(
        os.environ.get("MYSQL_VALIDATION_PORT", "3306")
    )
except ValueError as erreur:
    raise ImproperlyConfigured(
        "MYSQL_VALIDATION_PORT doit contenir un nombre entier."
    ) from erreur


if not 1 <= MYSQL_VALIDATION_PORT <= 65535:
    raise ImproperlyConfigured(
        "MYSQL_VALIDATION_PORT doit être compris entre 1 et 65535."
    )


# ==================================================
# GARDE-FOUS SUR LES NOMS DES BASES
# ==================================================
# Autorise :
# - creditpro_validation
# - utilisateur$creditpro_validation sur PythonAnywhere
suffixe_validation = MYSQL_VALIDATION_NAME.rsplit("$", 1)[-1]

suffixe_tests = MYSQL_VALIDATION_TEST_NAME.rsplit("$", 1)[-1]


if suffixe_validation != "creditpro_validation":
    raise ImproperlyConfigured(
        "MYSQL_VALIDATION_NAME doit désigner une base dédiée "
        "nommée creditpro_validation, éventuellement précédée "
        "du préfixe utilisateur$ de PythonAnywhere."
    )


if suffixe_tests != "test_creditpro_validation":
    raise ImproperlyConfigured(
        "MYSQL_VALIDATION_TEST_NAME doit désigner une base dédiée "
        "nommée test_creditpro_validation, éventuellement précédée "
        "du préfixe utilisateur$ de PythonAnywhere."
    )


if MYSQL_VALIDATION_NAME == MYSQL_VALIDATION_TEST_NAME:
    raise ImproperlyConfigured(
        "La base de validation et la base de test "
        "doivent être différentes."
    )


# ==================================================
# BASE DE DONNÉES MYSQL DE VALIDATION
# ==================================================
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": MYSQL_VALIDATION_NAME,
        "USER": MYSQL_VALIDATION_USER,
        "PASSWORD": MYSQL_VALIDATION_PASSWORD,
        "HOST": MYSQL_VALIDATION_HOST,
        "PORT": str(MYSQL_VALIDATION_PORT),
        "CONN_MAX_AGE": 0,
        "OPTIONS": {
            "charset": "utf8mb4",
            "isolation_level": "read committed",
            "init_command": (
                "SET sql_mode='STRICT_TRANS_TABLES'"
            ),
        },
        "TEST": {
            "NAME": MYSQL_VALIDATION_TEST_NAME,
            "CHARSET": "utf8mb4",
        },
    },
}


# ==================================================
# ENVIRONNEMENT DE VALIDATION
# ==================================================
DEBUG = False

# Aucun email réel ne doit être envoyé pendant la validation.
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# Stockage distinct du dossier local des images métier.
MEDIA_ROOT = BASE_DIR / "private_media_mysql_validation"  # noqa: F405

# Cache distinct, limité au processus de validation.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "creditpro-mysql-validation",
    },
}