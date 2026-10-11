from calendar import monthrange
from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    Abonnement,
    OffreAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)


DUREE_ESSAI_JOURS = 30
DUREE_GRACE_JOURS = 3
SEUIL_EXPIRATION_JOURS = 7


# ==================================================
# VALIDATION DES DATES
# ==================================================
def _verifier_date(valeur):
    if not isinstance(valeur, datetime):
        raise ValidationError(
            "Une date et une heure valides sont nécessaires."
        )

    if settings.USE_TZ and timezone.is_naive(valeur):
        raise ValidationError(
            "La date doit inclure un fuseau horaire."
        )

    if not settings.USE_TZ and timezone.is_aware(valeur):
        raise ValidationError(
            "La date doit correspondre à la configuration "
            "horaire du projet."
        )

    return valeur


# ==================================================
# CALCUL DES ÉCHÉANCES
# ==================================================
def ajouter_mois_calendaires(debut_le, nombre_mois):
    """Ajoute des mois et ajuste le jour si le mois est plus court."""

    _verifier_date(debut_le)

    if (
        isinstance(nombre_mois, bool)
        or not isinstance(nombre_mois, int)
        or nombre_mois < 1
    ):
        raise ValidationError(
            "Le nombre de mois doit être un entier positif."
        )

    # Les mois calendaires sont calculés dans le fuseau du projet.
    if settings.USE_TZ:
        debut_local = timezone.localtime(
            debut_le,
            timezone.get_default_timezone(),
        )
    else:
        debut_local = debut_le

    indice_mois = (
        debut_local.year * 12
        + debut_local.month
        - 1
        + nombre_mois
    )

    annee, mois_zero = divmod(indice_mois, 12)
    mois = mois_zero + 1

    if not 1 <= annee <= 9999:
        raise ValidationError(
            "L'échéance dépasse la plage de dates autorisée."
        )

    dernier_jour = monthrange(annee, mois)[1]
    jour = min(debut_local.day, dernier_jour)

    return debut_local.replace(
        year=annee,
        month=mois,
        day=jour,
    )


def calculer_dates_abonnement(type_offre, debut_le):
    """Prépare l'échéance et la fin de grâce sans écrire en base."""

    _verifier_date(debut_le)

    if type_offre == TypeOffreAbonnement.ESSAI:
        echeance_le = debut_le + timedelta(
            days=DUREE_ESSAI_JOURS,
        )

    elif type_offre == TypeOffreAbonnement.MENSUELLE:
        echeance_le = ajouter_mois_calendaires(
            debut_le,
            1,
        )

    elif type_offre == TypeOffreAbonnement.ANNUELLE:
        echeance_le = ajouter_mois_calendaires(
            debut_le,
            12,
        )

    else:
        raise ValidationError(
            "Ce type d'offre n'est pas reconnu."
        )

    fin_grace_le = echeance_le + timedelta(
        days=DUREE_GRACE_JOURS,
    )

    return echeance_le, fin_grace_le


# ==================================================
# ÉTAT D'UNE PÉRIODE D'ABONNEMENT
# ==================================================
def etat_abonnement(abonnement, maintenant=None):
    """Calcule l'état d'une période, pas l'état global du propriétaire."""

    if maintenant is None:
        maintenant = timezone.now()

    _verifier_date(maintenant)

    if abonnement.annule_le is not None:
        return "annule"

    if maintenant < abonnement.debut_le:
        return "a_venir"

    if maintenant >= abonnement.fin_grace_le:
        return "expire"

    if maintenant >= abonnement.echeance_le:
        return "grace"

    if abonnement.type_offre_applique == TypeOffreAbonnement.ESSAI:
        return "essai"

    if abonnement.echeance_le - maintenant <= timedelta(
        days=SEUIL_EXPIRATION_JOURS,
    ):
        return "expire_bientot"

    return "actif"


def abonnement_expire_bientot(abonnement, maintenant=None):
    """Détecte une échéance proche, y compris pour un essai."""

    if maintenant is None:
        maintenant = timezone.now()

    _verifier_date(maintenant)

    return (
        abonnement.annule_le is None
        and abonnement.debut_le <= maintenant
        and maintenant < abonnement.echeance_le
        and abonnement.echeance_le - maintenant
        <= timedelta(days=SEUIL_EXPIRATION_JOURS)
    )


# ==================================================
# ATTRIBUTION UNIQUE DE L'ESSAI GRATUIT
# ==================================================
@transaction.atomic
def attribuer_essai_gratuit(
    *,
    proprietaire_id,
    debut_le,
):
    """Attribue un seul essai, avec une date d'activation explicite.

    Ne doit pas être appelé depuis un simple affichage de page.
    La vue ou le service appelant doit contrôler les autorisations.
    """

    _verifier_date(debut_le)

    if debut_le > timezone.now():
        raise ValidationError(
            "L'essai ne peut pas commencer dans le futur."
        )

    try:
        proprietaire = (
            Proprietaire.objects
            .select_for_update()
            .get(pk=proprietaire_id)
        )
    except Proprietaire.DoesNotExist:
        raise ValidationError(
            "Ce propriétaire n'existe pas."
        ) from None

    # Un essai ancien ou annulé compte aussi comme déjà attribué.
    essai_existant = (
        Abonnement.objects
        .filter(
            proprietaire=proprietaire,
            type_offre_applique=TypeOffreAbonnement.ESSAI,
        )
        .order_by("cree_le", "pk")
        .first()
    )

    if essai_existant is not None:
        return essai_existant, False

    if Abonnement.objects.filter(
        proprietaire=proprietaire,
    ).exists():
        raise ValidationError(
            "Ce propriétaire possède déjà un historique d'abonnement. "
            "L'essai initial ne peut plus être attribué."
        )

    if (
        not proprietaire.actif
        or not proprietaire.utilisateur.is_active
        or proprietaire.utilisateur.is_staff
        or proprietaire.utilisateur.is_superuser
    ):
        raise ValidationError(
            "Cet espace ne peut pas recevoir un essai."
        )

    if not proprietaire.email_est_verifie:
        raise ValidationError(
            "L'e-mail du propriétaire doit être vérifié "
            "avant l'activation de l'essai."
        )

    try:
        offre = (
            OffreAbonnement.objects
            .select_for_update()
            .get(
                code="essai",
                type_offre=TypeOffreAbonnement.ESSAI,
                active=True,
            )
        )
    except OffreAbonnement.DoesNotExist:
        raise ValidationError(
            "L'offre d'essai est indisponible."
        ) from None

    offre.full_clean()

    echeance_le, fin_grace_le = calculer_dates_abonnement(
        offre.type_offre,
        debut_le,
    )

    abonnement = Abonnement(
        proprietaire=proprietaire,
        offre=offre,
        nom_offre_applique=offre.nom,
        type_offre_applique=offre.type_offre,
        prix_applique=offre.prix,
        debut_le=debut_le,
        echeance_le=echeance_le,
        fin_grace_le=fin_grace_le,
    )

    abonnement.full_clean()
    abonnement.save()

    return abonnement, True