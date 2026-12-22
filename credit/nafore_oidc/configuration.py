from urllib.parse import urlsplit
from django.conf import settings

PREFIXE = "/liaison/nafore/oidc/"


def configuration():
    if getattr(settings, "CREDITPRO_NAFORE_OIDC_ENABLED", False) is not True:
        return None
    owner = getattr(settings, "CREDITPRO_NAFORE_OIDC_PROPRIETAIRE_ID", None)
    client = getattr(settings, "CREDITPRO_NAFORE_OIDC_CLIENT_ID", None)
    callback = getattr(settings, "CREDITPRO_NAFORE_OIDC_REDIRECT_URI", None)
    if type(owner) is not int or owner <= 0 or not isinstance(client, str) or not client:
        return None
    if not isinstance(callback, str):
        return None
    try:
        uri = urlsplit(callback)
        if uri.scheme != "https" or not uri.hostname or uri.username or uri.password or uri.fragment or uri.query:
            return None
    except ValueError:
        return None
    return owner, client, callback


def parametres_fournisseur(cle_privee, issuer):
    return {
        "OIDC_ENABLED": True,
        "OIDC_RSA_PRIVATE_KEY": cle_privee,
        "OIDC_ISS_ENDPOINT": issuer,
        "OAUTH2_VALIDATOR_CLASS": "credit.nafore_oidc.validators.ValidateurNafore",
        "SCOPES": {"openid": "Identification du compte associe"},
        "DEFAULT_SCOPES": ["openid"],
        "PKCE_REQUIRED": True,
        "ALLOWED_REDIRECT_URI_SCHEMES": ["https"],
        "ALLOW_URI_WILDCARDS": False,
        "AUTHORIZATION_CODE_EXPIRE_SECONDS": 60,
        "ACCESS_TOKEN_EXPIRE_SECONDS": 120,
        "ID_TOKEN_EXPIRE_SECONDS": 120,
        "OIDC_RESPONSE_TYPES_SUPPORTED": ["code"],
        "OAUTH2_RESPONSE_TYPES_SUPPORTED": ["code"],
        "OAUTH2_GRANT_TYPES_SUPPORTED": ["authorization_code"],
        "OIDC_TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED": ["client_secret_basic"],
        "OAUTH2_TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED": ["client_secret_basic"],
        "OIDC_RP_INITIATED_LOGOUT_ENABLED": False,
        "OIDC_RP_INITIATED_REGISTRATION_ENABLED": False,
        "COMPLIANT_BCP_RFC9700_IMPLICIT_GRANT": True,
        "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
        "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
        "COMPLIANT_BCP_RFC9700_ACCESS_TOKEN_TRANSPORT": True,
        "COMPLIANT_BCP_RFC9700_AUTHZ_RESPONSE_ISS": True,
        "COMPLIANT_BCP_RFC9700_TOKEN_STORAGE": True,
    }
