"""Configuration PayTech, sans appel reseau et desactivee par defaut."""
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError

API_BASE = "https://paytech.sn/api"


def environnement_api():
    valeur = getattr(settings, "PAYTECH_ENV", "test")
    if valeur not in ("test", "prod"):
        raise ImproperlyConfigured("PAYTECH_ENV doit valoir 'test' ou 'prod'.")
    return valeur


def environnement_configure():
    return "production" if environnement_api() == "prod" else "test"


def exiger_paiement_active():
    if getattr(settings, "PAYTECH_ENABLED", False) is not True:
        raise ImproperlyConfigured("L'integration PayTech est desactivee.")
    environnement = environnement_api()
    if environnement == "prod" and getattr(
        settings, "PAYTECH_PRODUCTION_CONFIRMED", False
    ) is not True:
        raise ImproperlyConfigured(
            "La confirmation explicite de l'activation PayTech en production est requise."
        )
    return environnement


def _secret(nom):
    valeur = getattr(settings, nom, "")
    if not isinstance(valeur, str):
        raise ImproperlyConfigured("Identifiants PayTech invalides.")
    valeur = valeur.strip()
    if (
        not valeur or not valeur.isascii()
        or any(not c.isprintable() for c in valeur)
        or valeur.upper().startswith("REMPLACER")
        or set(valeur) == {"*"}
    ):
        raise ImproperlyConfigured("Identifiants PayTech incomplets ou invalides.")
    return valeur


def headers_api():
    exiger_paiement_active()
    return {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "API_KEY": _secret("PAYTECH_API_KEY"),
        "API_SECRET": _secret("PAYTECH_API_SECRET"),
    }


def _url_https(valeur):
    if (
        not isinstance(valeur, str) or not valeur
        or len(valeur) > 2048 or valeur != valeur.strip()
        or "\\" in valeur or any(not c.isprintable() for c in valeur)
    ):
        raise ValidationError("URL HTTPS invalide.")
    try:
        parties = urlsplit(valeur)
        port = parties.port
        hote = parties.hostname
    except ValueError:
        raise ValidationError("URL HTTPS invalide.") from None
    if (
        parties.scheme != "https" or not hote
        or parties.username is not None or parties.password is not None
        or port not in (None, 443) or parties.fragment
    ):
        raise ValidationError("URL HTTPS invalide.")
    return parties


def verifier_urls(ipn_url, success_url, cancel_url):
    try:
        origine = _url_https(getattr(settings, "PAYTECH_PUBLIC_BASE_URL", ""))
        if origine.path not in ("", "/") or origine.query:
            raise ValidationError("Origine invalide.")
        for valeur in (ipn_url, success_url, cancel_url):
            url = _url_https(valeur)
            if url.hostname != origine.hostname or not url.path.startswith("/"):
                raise ValidationError("Origine differente.")
    except ValidationError:
        raise ImproperlyConfigured(
            "Configurer une origine publique HTTPS et des URL PayTech coherentes."
        ) from None
