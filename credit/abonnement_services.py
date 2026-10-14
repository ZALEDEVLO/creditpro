from calendar import monthrange
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    Proprietaire,
    TypeOffreAbonnement,
)


# ==================================================
# LECTURE DE LA CONFIGURATION
# ==================================================
def lire_parametres_abonnement():
    """Lit la configuration sans la créer ni la modifier."""

    try:
        return ParametresAbonnement.objects.get(pk=1)
    except ParametresAbonnement.DoesNotExist:
        raise ValidationError(
            "Les paramètres des abonnements ne sont pas initialisés."
        ) from None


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


def calculer_dates_abonnement(
    type_offre,
    debut_le,
    *,
    parametres=None,
):
    """Calcule l'échéance et la fin de grâce sans écrire en base.

    Si les paramètres sont fournis, aucune lecture en base
    n'est nécessaire.
    """

    _verifier_date(debut_le)

    if type_offre not in (
        TypeOffreAbonnement.ESSAI,
        TypeOffreAbonnement.MENSUELLE,
        TypeOffreAbonnement.ANNUELLE,
    ):
        raise ValidationError(
            "Ce type d'offre n'est pas reconnu."
        )

    if parametres is None:
        parametres = lire_parametres_abonnement()

    if type_offre == TypeOffreAbonnement.ESSAI:
        echeance_le = debut_le + timedelta(
            days=parametres.duree_essai_jours,
        )
    elif type_offre == TypeOffreAbonnement.MENSUELLE:
        echeance_le = ajouter_mois_calendaires(
            debut_le,
            1,
        )
    else:
        echeance_le = ajouter_mois_calendaires(
            debut_le,
            12,
        )

    fin_grace_le = echeance_le + timedelta(
        days=parametres.duree_grace_effective_jours,
    )

    return echeance_le, fin_grace_le


# ==================================================
# ÉTAT D'UNE PÉRIODE D'ABONNEMENT
# ==================================================
def etat_abonnement(
    abonnement,
    maintenant=None,
    *,
    parametres=None,
):
    """Calcule l'état d'une période, pas l'état global du propriétaire.

    Les dates enregistrées sur la période restent la référence.
    Le seuil d'échéance proche utilise la configuration courante.
    """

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

    if parametres is None:
        parametres = lire_parametres_abonnement()

    if abonnement.echeance_le - maintenant <= timedelta(
        days=parametres.seuil_expiration_jours,
    ):
        return "expire_bientot"

    return "actif"


def abonnement_expire_bientot(
    abonnement,
    maintenant=None,
    *,
    parametres=None,
):
    """Détecte une échéance proche, y compris pour un essai."""

    if maintenant is None:
        maintenant = timezone.now()

    _verifier_date(maintenant)

    if (
        abonnement.annule_le is not None
        or maintenant < abonnement.debut_le
        or maintenant >= abonnement.echeance_le
    ):
        return False

    if parametres is None:
        parametres = lire_parametres_abonnement()

    return (
        abonnement.echeance_le - maintenant
        <= timedelta(
            days=parametres.seuil_expiration_jours,
        )
    )


# ==================================================
# ATTRIBUTION UNIQUE DE L'ESSAI DEPUIS L'INSCRIPTION
# ==================================================
@transaction.atomic
def attribuer_essai_gratuit(
    *,
    proprietaire_id,
    debut_le=None,
):
    """Attribue un essai dont le début est la date d'inscription.

    Le début d'un nouvel essai vient de Proprietaire.cree_le.

    L'argument debut_le est conservé pour compatibilité.
    Pour une première attribution, il doit correspondre
    exactement à la date d'inscription s'il est fourni.

    Un essai existant, même expiré ou annulé, est retourné
    sans modification de ses dates ou de ses conditions.

    Ne doit pas être appelé depuis un simple affichage de page.
    L'appelant doit contrôler les autorisations.
    """

    maintenant = timezone.now()

    # Conserve la validation des anciens appels explicites.
    if debut_le is not None:
        _verifier_date(debut_le)

        if debut_le > maintenant:
            raise ValidationError(
                "L'essai ne peut pas commencer dans le futur.",
                code="debut_essai_futur",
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

    # Un essai ancien ou annulé compte comme déjà attribué.
    # Il n'est jamais déplacé ou prolongé par un nouvel appel.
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

    debut_inscription = _verifier_date(
        proprietaire.cree_le,
    )

    if debut_inscription > maintenant:
        raise ValidationError(
            "La date d'inscription du propriétaire est dans le futur.",
            code="inscription_future",
        )

    if (
        debut_le is not None
        and debut_le != debut_inscription
    ):
        raise ValidationError(
            "L'essai doit commencer à la date d'inscription "
            "du propriétaire.",
            code="debut_essai_inscription",
        )

    # Ordre des verrouillages : propriétaire, puis utilisateur.
    utilisateur = (
        get_user_model().objects
        .select_for_update()
        .get(pk=proprietaire.utilisateur_id)
    )

    if (
        not proprietaire.actif
        or not utilisateur.is_active
        or utilisateur.is_staff
        or utilisateur.is_superuser
    ):
        raise ValidationError(
            "Cet espace ne peut pas recevoir un essai."
        )

    if not proprietaire.email_est_verifie:
        raise ValidationError(
            "L'e-mail du propriétaire doit être vérifié "
            "avant l'activation de l'essai."
        )

    parametres = lire_parametres_abonnement()

    if not parametres.essai_active:
        raise ValidationError(
            "La période d'essai est actuellement désactivée."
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
        debut_inscription,
        parametres=parametres,
    )

    abonnement = Abonnement(
        proprietaire=proprietaire,
        offre=offre,
        nom_offre_applique=offre.nom,
        type_offre_applique=offre.type_offre,
        prix_applique=offre.prix,
        debut_le=debut_inscription,
        echeance_le=echeance_le,
        fin_grace_le=fin_grace_le,
    )

    abonnement.full_clean()
    abonnement.save()

    return abonnement, True