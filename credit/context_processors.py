from django.core.exceptions import PermissionDenied

from .abonnement_acces_services import ecriture_metier_autorisee


def navigation_proprietaire(request):
    """Fournit l'autorisation d'affichage des actions d'écriture.

    Le contrôle de connexion existant est réutilisé avant
    de vérifier l'accès métier de l'espace.

    En gestion manuelle, l'expiration de l'abonnement
    ne bloque pas cet accès.

    Ce contexte sert uniquement à l'affichage. Il ne remplace
    pas les contrôles d'accès des vues et des services.
    """

    contexte = {
        "ecritures_autorisees": False,
    }

    utilisateur = getattr(request, "user", None)

    if (
        utilisateur is None
        or not utilisateur.is_authenticated
        or not utilisateur.is_active
        or utilisateur.is_staff
        or utilisateur.is_superuser
        or not hasattr(request, "session")
    ):
        return contexte

    from .views import _proprietaire_de_la_requete

    try:
        proprietaire = _proprietaire_de_la_requete(request)
    except PermissionDenied:
        return contexte

    from .ma_boutique_services import boutique_visible_pour, url_depart_sso

    contexte["ma_boutique_visible"] = boutique_visible_pour(proprietaire)
    contexte["ma_boutique_sso_pret"] = bool(
        contexte["ma_boutique_visible"] and url_depart_sso() is not None
    )
    contexte["ma_boutique_sso_url"] = (
        url_depart_sso() if contexte["ma_boutique_sso_pret"] else None
    )

    contexte["ecritures_autorisees"] = (
        ecriture_metier_autorisee(proprietaire)
    )

    return contexte
