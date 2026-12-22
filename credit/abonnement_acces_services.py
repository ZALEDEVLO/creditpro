from django.core.exceptions import PermissionDenied
from django.utils import timezone

from .abonnement_services import _verifier_date
from .models import Proprietaire


# ==================================================
# AUTORISATION DES ECRITURES METIER
# ==================================================
def ecriture_metier_autorisee(
    proprietaire,
    *,
    maintenant=None,
):
    """Autorise les écritures selon l'activation manuelle de l'espace.

    Politique actuelle :
    - l'expiration d'un essai ne bloque pas les écritures ;
    - l'expiration d'un abonnement ne bloque pas les écritures ;
    - l'absence d'abonnement ne bloque pas les écritures ;
    - la suspension de l'espace ou du compte reste bloquante ;
    - la vérification de l'e-mail reste obligatoire.

    Le propriétaire et son compte sont relus en base pour tenir
    compte d'une suspension effectuée dans l'administration.

    L'argument maintenant est conservé pour la compatibilité
    avec les appels existants. Il ne détermine plus l'accès
    en fonction des dates d'abonnement.

    Cette fonction ne vérifie pas la preuve de connexion en session
    et n'autorise pas l'accès aux données d'un autre propriétaire.
    Le propriétaire doit provenir d'un contrôle d'accès de confiance.
    """

    if maintenant is None:
        maintenant = timezone.now()

    _verifier_date(maintenant)

    if (
        not isinstance(proprietaire, Proprietaire)
        or proprietaire.pk is None
    ):
        return False

    try:
        proprietaire_actuel = (
            Proprietaire.objects
            .select_related("utilisateur")
            .get(pk=proprietaire.pk)
        )
    except Proprietaire.DoesNotExist:
        return False

    utilisateur = proprietaire_actuel.utilisateur

    if (
        not proprietaire_actuel.actif
        or not utilisateur.is_active
        or utilisateur.is_staff
        or utilisateur.is_superuser
        or not proprietaire_actuel.email_est_verifie
    ):
        return False

    return True


def exiger_ecriture_metier(
    proprietaire,
    *,
    maintenant=None,
):
    """Refuse les écritures si l'espace n'est pas autorisé."""

    if not ecriture_metier_autorisee(
        proprietaire,
        maintenant=maintenant,
    ):
        raise PermissionDenied(
            "Les écritures métier sont indisponibles pour cet espace. "
            "Un compte propriétaire actif, un e-mail vérifié "
            "et un espace non suspendu sont nécessaires."
        )