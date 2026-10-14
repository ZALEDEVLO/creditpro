from django.core.exceptions import PermissionDenied

from .abonnement_acces_services import ecriture_metier_autorisee


def navigation_proprietaire(request):
    """Fournit l'autorisation d'affichage des actions d'écriture.

    Le contrôle de connexion existant est réutilisé avant
    de vérifier l'abonnement.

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

    # Import différé pour éviter de charger les vues
    # au moment de l'import du processeur de contexte.
    from .views import _proprietaire_de_la_requete

    try:
        proprietaire = _proprietaire_de_la_requete(request)
    except PermissionDenied:
        return contexte

    contexte["ecritures_autorisees"] = (
        ecriture_metier_autorisee(proprietaire)
    )

    return contexte