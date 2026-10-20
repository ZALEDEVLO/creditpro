"""
Point d'entrée WSGI réservé au sandbox CréditPro.

Ne pas utiliser pour le développement habituel
ni pour la production.

Utilise la configuration sandbox et sa base SQLite dédiée.
"""

import os
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.wsgi import get_wsgi_application


# ==================================================
# CONFIGURATION DJANGO DU SANDBOX
# ==================================================
os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_sandbox"

application = get_wsgi_application()


# ==================================================
# CONTRÔLES AU DÉMARRAGE
# ==================================================
if settings.SETTINGS_MODULE != "config.settings_sandbox":
    raise ImproperlyConfigured(
        "Le serveur sandbox doit utiliser config.settings_sandbox."
    )

if settings.DEBUG is not False:
    raise ImproperlyConfigured(
        "Le serveur sandbox doit fonctionner avec DEBUG=False."
    )

_base_attendue = (
    settings.BASE_DIR / "sandbox_data" / "db.sqlite3"
).resolve()

_base_configuree = Path(
    settings.DATABASES["default"]["NAME"]
).resolve()

if (
    settings.DATABASES["default"]["ENGINE"]
    != "django.db.backends.sqlite3"
    or _base_configuree != _base_attendue
):
    raise ImproperlyConfigured(
        "Le serveur sandbox doit utiliser sa base SQLite dédiée."
    )
