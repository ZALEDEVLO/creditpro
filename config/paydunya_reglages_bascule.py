"""Complement de configuration pour une bascule PayDunya fermee.

A importer APRES la configuration privee de production.
Ce module seul n'est pas une configuration Django complete.
Aucune lecture de secret et aucune activation financiere.
"""

PAYTECH_ENABLED = False
PAYTECH_OWNER_FLOW_ENABLED = False
PAYTECH_PRODUCTION_CONFIRMED = False
PAYTECH_IPN_ENABLED = False
PAYTECH_TRAITEMENT_ENABLED = False
PAYTECH_ATTRIBUTION_ENABLED = False
PAYTECH_API_KEY = ""
PAYTECH_API_SECRET = ""

PAYDUNYA_DEPLOYMENT_ENVIRONMENT = "production"
PAYDUNYA_MODE = "live"
PAYDUNYA_ENABLED = False
PAYDUNYA_TEST_ATTRIBUTION_ENABLED = False
PAYDUNYA_LIVE_ATTRIBUTION_ENABLED = False
PAYDUNYA_MASTER_KEY = ""
PAYDUNYA_PRIVATE_KEY = ""
PAYDUNYA_TOKEN = ""

__all__ = [
    nom for nom in globals()
    if nom.isupper() and not nom.startswith("_")
]
