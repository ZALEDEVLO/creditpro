"""Paiements PayTech ordinaires interdits dans le profil local.

Les diagnostics isoles et tests utilisent leurs reglages explicites.
Ne pas importer des cles de production dans ce profil.
"""
PAYTECH_ENV = "test"
PAYTECH_ENABLED = False
PAYTECH_OWNER_FLOW_ENABLED = False
PAYTECH_PRODUCTION_CONFIRMED = False
PAYTECH_IPN_ENABLED = False
PAYTECH_TRAITEMENT_ENABLED = False
PAYTECH_ATTRIBUTION_ENABLED = False
PAYTECH_API_KEY = ""
PAYTECH_API_SECRET = ""
PAYTECH_PUBLIC_BASE_URL = ""
FACTURATION_PREPARATION_ENABLED = False
FACTURATION_APERCU_ENABLED = False

__all__ = [nom for nom in globals() if nom.isupper() and not nom.startswith("_")]
