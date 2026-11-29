from django.conf import settings


def proprietaire_boutique_configure():
    if getattr(settings, "CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE", False) is not True:
        return None
    identifiant = getattr(settings, "CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID", None)
    if type(identifiant) is not int or identifiant <= 0:
        return None
    return identifiant


def boutique_visible_pour(proprietaire):
    identifiant = proprietaire_boutique_configure()
    if identifiant is None or proprietaire is None:
        return False
    utilisateur = proprietaire.utilisateur
    return bool(
        proprietaire.pk == identifiant
        and proprietaire.actif
        and proprietaire.email_est_verifie
        and utilisateur.is_active
        and not utilisateur.is_staff
        and not utilisateur.is_superuser
    )


def url_depart_sso():
    from urllib.parse import urlsplit

    if proprietaire_boutique_configure() is None:
        return None
    url = getattr(settings, "CREDITPRO_MA_BOUTIQUE_SSO_URL", None)
    if type(url) is not str or not url or len(url) > 300:
        return None
    if any(ord(c) <= 32 or ord(c) >= 127 for c in url) or any(c in url for c in "?#\\"):
        return None
    try:
        parties = urlsplit(url)
        parties.port
    except ValueError:
        return None
    if (
        parties.scheme != "https"
        or not parties.hostname
        or parties.username is not None
        or parties.password is not None
        or parties.path != "/liaison/creditpro/connexion/"
        or parties.query
        or parties.fragment
    ):
        return None
    return url
