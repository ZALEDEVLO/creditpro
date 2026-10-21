"""Selection explicite test/live ; controles distincts pour services et interface."""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from .paydunya_protocol import API_BASES, ENVIRONNEMENTS, verifier_mode


def mode_configure():
    mode = getattr(settings, "PAYDUNYA_MODE", "test")
    try:
        verifier_mode(mode)
    except ValueError:
        raise ImproperlyConfigured(
            "PAYDUNYA_MODE doit etre test ou live.") from None
    production = getattr(
        settings, "PAYDUNYA_DEPLOYMENT_ENVIRONMENT", "development") == "production"
    if production and mode != "live":
        raise ImproperlyConfigured(
            "Le sandbox est interdit sur le deploiement de production.")
    if mode == "live" and (getattr(settings, "DEBUG", True) or not production):
        raise ImproperlyConfigured(
            "Le live exige DEBUG=False et un deploiement de production explicite.")
    return mode


def environnement_configure():
    return ENVIRONNEMENTS[mode_configure()]


def exiger_paiement_active():
    """Garde des services : DEBUG n'est pas un interrupteur du protocole sandbox.

    Les tests de services fonctionnent avec DEBUG=False. La separation de
    deploiement, les identifiants et le mode restent obligatoires.
    L'interface/IPN et l'attribution sandbox gardent leur exigence DEBUG=True.
    """
    mode = mode_configure()
    if not getattr(settings, "PAYDUNYA_ENABLED", False):
        raise ImproperlyConfigured("Le paiement est desactive.")
    return mode


def paiement_active():
    """Disponibilite de l'interface et de l'IPN, pas garde des services internes."""
    try:
        mode = exiger_paiement_active()
    except ImproperlyConfigured:
        return False
    if mode == "test" and not getattr(settings, "DEBUG", False):
        return False
    return True


def attribution_active():
    if not paiement_active():
        return False
    mode = mode_configure()
    nom = "PAYDUNYA_LIVE_ATTRIBUTION_ENABLED" if mode == "live" else "PAYDUNYA_TEST_ATTRIBUTION_ENABLED"
    return bool(getattr(settings, nom, False))


def exiger_attribution():
    exiger_paiement_active()
    if not attribution_active():
        raise ImproperlyConfigured(
            "L'attribution de cet environnement est desactivee.")


def exiger_sandbox():
    if mode_configure() != "test":
        raise ImproperlyConfigured(
            "Cette fonction de compatibilite est reservee au sandbox.")
