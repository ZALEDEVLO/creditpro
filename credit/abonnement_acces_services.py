from django.core.exceptions import PermissionDenied
from django.utils import timezone

from .abonnement_services import _verifier_date
from .models import Abonnement, Proprietaire


# ==================================================
# AUTORISATION DES ÉCRITURES MÉTIER
# ==================================================
def ecriture_metier_autorisee(
    proprietaire,
    *,
    maintenant=None,
):
    """Indique si un espace peut effectuer des écritures métier.

    Le propriétaire et son compte sont relus en base.
    Les dates enregistrées des abonnements font référence.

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

    return Abonnement.objects.filter(
        proprietaire_id=proprietaire_actuel.pk,
        annule_le__isnull=True,
        debut_le__lte=maintenant,
        fin_grace_le__gt=maintenant,
    ).exists()


def exiger_ecriture_metier(
    proprietaire,
    *,
    maintenant=None,
):
    """Refuse une écriture métier si l'espace n'y est pas autorisé."""

    if not ecriture_metier_autorisee(
        proprietaire,
        maintenant=maintenant,
    ):
        raise PermissionDenied(
            "Les écritures métier sont indisponibles pour cet espace. "
            "Un compte propriétaire actif, un e-mail vérifié "
            "et une période d'abonnement en cours "
            "ou en grâce sont nécessaires."
        )