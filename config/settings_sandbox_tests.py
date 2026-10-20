"""
Configuration réservée aux tests automatisés de CréditPro.

À sélectionner explicitement avec :
    --settings=config.settings_sandbox_tests

Ne pas utiliser pour lancer Waitress.
Ne pas utiliser pour le sandbox accessible dans le navigateur.

La base de données est en mémoire.
Les emails sont conservés en mémoire.
Aucun prestataire de paiement n'est configuré dans ce fichier.
"""

from .settings_sandbox import *  # noqa: F403


# ==================================================
# BASE EN MÉMOIRE — AUCUN FICHIER SQLITE DU SANDBOX
# ==================================================
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
        "TEST": {
            "NAME": ":memory:",
        },
    },
}

DATABASE_ROUTERS = []

TEST_RUNNER = "django.test.runner.DiscoverRunner"


# ==================================================
# REQUÊTES HTTP SIMULÉES PAR LES TESTS
# ==================================================
ALLOWED_HOSTS = [
    "testserver",
    "localhost",
    "127.0.0.1",
]

SECURE_SSL_REDIRECT = False


# ==================================================
# EMAILS CONSERVÉS EN MÉMOIRE
# ==================================================
EMAIL_BACKEND = (
    "django.core.mail.backends.locmem.EmailBackend"
)
