"""Reglages PayTech de production : inactifs par defaut, sans reseau.

Les variables PAYTECH_PROD_* sont distinctes des anciennes cles et du test.
PAYTECH_PRODUCTION_CONFIRMED est une declaration de l'operateur, pas une
validation distante de l'activation du compte marchand.
"""
import os
from django.core.exceptions import ImproperlyConfigured
from .settings import _lire_booleen_environnement

PAYTECH_ENV = "prod"
PAYTECH_PUBLIC_BASE_URL = "https://www.creditprogestion.com"
PAYTECH_ENABLED = _lire_booleen_environnement("PAYTECH_PROD_ENABLED", defaut=False)
PAYTECH_OWNER_FLOW_ENABLED = _lire_booleen_environnement("PAYTECH_PROD_OWNER_FLOW_ENABLED", defaut=False)
PAYTECH_PRODUCTION_CONFIRMED = _lire_booleen_environnement("PAYTECH_PRODUCTION_CONFIRMED", defaut=False)
PAYTECH_IPN_ENABLED = _lire_booleen_environnement("PAYTECH_PROD_IPN_ENABLED", defaut=False)
PAYTECH_TRAITEMENT_ENABLED = _lire_booleen_environnement("PAYTECH_PROD_TRAITEMENT_ENABLED", defaut=False)
PAYTECH_ATTRIBUTION_ENABLED = _lire_booleen_environnement("PAYTECH_PROD_ATTRIBUTION_ENABLED", defaut=False)
PAYTECH_API_KEY = os.environ.get("PAYTECH_PROD_API_KEY", "").strip()
PAYTECH_API_SECRET = os.environ.get("PAYTECH_PROD_API_SECRET", "").strip()

# Historique conserve en base, mais aucun paiement PayDunya ne peut etre active.
PAYDUNYA_DEPLOYMENT_ENVIRONMENT = "production"
PAYDUNYA_MODE = "live"
PAYDUNYA_ENABLED = False
PAYDUNYA_TEST_ATTRIBUTION_ENABLED = False
PAYDUNYA_LIVE_ATTRIBUTION_ENABLED = False
PAYDUNYA_MASTER_KEY = ""
PAYDUNYA_PRIVATE_KEY = ""
PAYDUNYA_TOKEN = ""
PAYDUNYA_PUBLIC_BASE_URL = "https://www.creditprogestion.com"

# Facturation definitive et apercus non actives dans ce profil de preparation.
FACTURATION_PREPARATION_ENABLED = False
FACTURATION_APERCU_ENABLED = False

if PAYTECH_ENABLED:
    if not PAYTECH_PRODUCTION_CONFIRMED:
        raise ImproperlyConfigured("Confirmer l'activation marchande PayTech avant l'integration de production.")
    for _valeur in (PAYTECH_API_KEY, PAYTECH_API_SECRET):
        if (
            not _valeur or not _valeur.isascii()
            or any(not c.isprintable() for c in _valeur)
            or _valeur.upper().startswith("REMPLACER") or set(_valeur) == {"*"}
        ):
            raise ImproperlyConfigured("Identifiants PayTech de production absents ou invalides.")
    if PAYTECH_OWNER_FLOW_ENABLED and not all((PAYTECH_IPN_ENABLED, PAYTECH_TRAITEMENT_ENABLED, PAYTECH_ATTRIBUTION_ENABLED)):
        raise ImproperlyConfigured("Le nouveau parcours payant exige reception IPN, traitement et attribution actives.")

__all__ = [nom for nom in globals() if nom.isupper() and not nom.startswith("_")]
