"""
Opérations financières de CréditPro.

L'utilisateur appelant doit venir du contexte de connexion
(request.user dans les vues), jamais d'un champ de formulaire.
"""

from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .abonnement_acces_services import (
    exiger_ecriture_metier,
)
from .models import (
    Dette,
    DetteFournisseur,
    ModePaiement,
    Paiement,
    Proprietaire,
    ReglementFournisseur,
    StatutPaiement,
)


# ==================================================
# ACCÈS À L'ESPACE PROPRIÉTAIRE
# ==================================================
def _proprietaire_autorise(utilisateur):
    """Retrouve le profil, relit son état et contrôle l'écriture métier."""

    if (
        utilisateur is None
        or not getattr(utilisateur, "is_authenticated", False)
        or getattr(utilisateur, "pk", None) is None
    ):
        raise PermissionDenied(
            "Une connexion est obligatoire."
        )

    try:
        proprietaire = Proprietaire.objects.select_related(
            "utilisateur",
        ).get(
            utilisateur_id=utilisateur.pk,
        )
    except Proprietaire.DoesNotExist:
        raise PermissionDenied(
            "Aucun espace propriétaire n'est associé à ce compte."
        ) from None

    # Utilise le compte relu en base, pas seulement l'objet reçu.
    if not proprietaire.utilisateur.is_active:
        raise PermissionDenied(
            "Ce compte de connexion est désactivé."
        )

    if not proprietaire.actif:
        raise PermissionDenied(
            "Cet espace propriétaire est désactivé."
        )

    # Vérifie l'éligibilité de l'espace et l'existence d'une période
    # d'abonnement en cours ou en grâce autorisant les écritures.
    exiger_ecriture_metier(proprietaire)

    return proprietaire


# ==================================================
# VALIDATION DU MONTANT
# ==================================================
def _valider_montant(valeur):
    """Accepte uniquement un montant positif en FCFA entiers."""

    try:
        montant = Decimal(str(valeur))
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError({
            "montant": "Saisissez un montant numérique valide.",
        }) from None

    if not montant.is_finite():
        raise ValidationError({
            "montant": "Le montant doit être un nombre fini.",
        })

    if montant <= 0:
        raise ValidationError({
            "montant": "Le montant doit être supérieur à zéro.",
        })

    if montant != montant.to_integral_value():
        raise ValidationError({
            "montant": "Saisissez un montant entier en FCFA.",
        })

    if montant > Decimal("99999999999999"):
        raise ValidationError({
            "montant": "Le montant dépasse la limite autorisée.",
        })

    return montant.quantize(Decimal("1"))


# ==================================================
# ENREGISTREMENT COMMUN
# ==================================================
@transaction.atomic
def _enregistrer_mouvement(
    *,
    utilisateur,
    modele_dette,
    modele_mouvement,
    relation_fiche,
    dette_id,
    montant,
    date_paiement,
    mode_paiement,
    reference,
    note_interne,
):
    """Contrôle l'accès, relit le solde et crée le mouvement."""

    proprietaire = _proprietaire_autorise(utilisateur)

    filtre_proprietaire = {
        f"{relation_fiche}__proprietaire_id": proprietaire.pk,
    }

    try:
        dette = modele_dette.objects.select_for_update().get(
            pk=dette_id,
            **filtre_proprietaire,
        )
    except modele_dette.DoesNotExist:
        # Même réponse pour une dette inexistante ou étrangère.
        raise ValidationError({
            "dette": "Cette dette est introuvable dans votre espace.",
        }) from None

    montant = _valider_montant(montant)
    solde = dette.solde

    if solde <= 0:
        raise ValidationError({
            "dette": "Cette dette n'a plus de solde à payer.",
        })

    if montant > solde:
        raise ValidationError({
            "montant": (
                "Le montant dépasse le solde restant "
                f"de {solde:,.0f} FCFA."
            ),
        })

    mouvement = modele_mouvement(
        dette=dette,
        montant=montant,
        date_paiement=(
            timezone.localdate()
            if date_paiement is None
            else date_paiement
        ),
        mode_paiement=mode_paiement,
        statut=StatutPaiement.VALIDE,
        reference=reference,
        note_interne=note_interne,
    )

    mouvement.full_clean()
    mouvement.save()

    return mouvement


# ==================================================
# SERVICES PUBLICS D'ENREGISTREMENT
# ==================================================
def enregistrer_encaissement(
    *,
    utilisateur,
    dette_id,
    montant,
    date_paiement=None,
    mode_paiement=ModePaiement.ESPECES,
    reference="",
    note_interne="",
):
    """Enregistre un versement reçu d'un client de cet espace."""

    return _enregistrer_mouvement(
        utilisateur=utilisateur,
        modele_dette=Dette,
        modele_mouvement=Paiement,
        relation_fiche="client",
        dette_id=dette_id,
        montant=montant,
        date_paiement=date_paiement,
        mode_paiement=mode_paiement,
        reference=reference,
        note_interne=note_interne,
    )


def enregistrer_reglement_fournisseur(
    *,
    utilisateur,
    dette_id,
    montant,
    date_paiement=None,
    mode_paiement=ModePaiement.ESPECES,
    reference="",
    note_interne="",
):
    """Enregistre un versement à un fournisseur de cet espace."""

    return _enregistrer_mouvement(
        utilisateur=utilisateur,
        modele_dette=DetteFournisseur,
        modele_mouvement=ReglementFournisseur,
        relation_fiche="fournisseur",
        dette_id=dette_id,
        montant=montant,
        date_paiement=date_paiement,
        mode_paiement=mode_paiement,
        reference=reference,
        note_interne=note_interne,
    )


# ==================================================
# ANNULATION COMMUNE
# ==================================================
@transaction.atomic
def _annuler_mouvement(
    *,
    utilisateur,
    modele_dette,
    modele_mouvement,
    relation_fiche,
    mouvement_id,
    motif,
):
    """Annule un mouvement autorisé sans le supprimer."""

    proprietaire = _proprietaire_autorise(utilisateur)

    filtre_mouvement = {
        f"dette__{relation_fiche}__proprietaire_id": proprietaire.pk,
    }
    filtre_dette = {
        f"{relation_fiche}__proprietaire_id": proprietaire.pk,
    }

    try:
        dette_id = modele_mouvement.objects.filter(
            **filtre_mouvement,
        ).values_list(
            "dette_id",
            flat=True,
        ).get(
            pk=mouvement_id,
        )
    except modele_mouvement.DoesNotExist:
        raise ValidationError(
            "Ce mouvement est introuvable dans votre espace."
        ) from None

    if not isinstance(motif, str) or not motif.strip():
        raise ValidationError({
            "motif_annulation": (
                "Le motif d'annulation est obligatoire."
            ),
        })

    # Même ordre que pour l'enregistrement : dette, puis mouvement.
    try:
        modele_dette.objects.select_for_update().get(
            pk=dette_id,
            **filtre_dette,
        )
    except modele_dette.DoesNotExist:
        raise ValidationError(
            "La dette associée est introuvable dans votre espace."
        ) from None

    try:
        mouvement = modele_mouvement.objects.select_for_update().get(
            pk=mouvement_id,
            dette_id=dette_id,
            **filtre_mouvement,
        )
    except modele_mouvement.DoesNotExist:
        raise ValidationError(
            "Le mouvement n'est plus accessible. "
            "Recommencez l'opération."
        ) from None

    if mouvement.statut == StatutPaiement.ANNULE:
        raise ValidationError(
            "Ce mouvement est déjà annulé."
        )

    mouvement.statut = StatutPaiement.ANNULE
    mouvement.motif_annulation = motif.strip()
    mouvement.annule_le = timezone.now()

    mouvement.full_clean()

    mouvement.save(
        update_fields=[
            "statut",
            "motif_annulation",
            "annule_le",
            "modifie_le",
        ],
    )

    return mouvement


# ==================================================
# SERVICES PUBLICS D'ANNULATION
# ==================================================
def annuler_encaissement(
    *,
    utilisateur,
    paiement_id,
    motif,
):
    """Annule un encaissement appartenant à cet espace."""

    return _annuler_mouvement(
        utilisateur=utilisateur,
        modele_dette=Dette,
        modele_mouvement=Paiement,
        relation_fiche="client",
        mouvement_id=paiement_id,
        motif=motif,
    )


def annuler_reglement_fournisseur(
    *,
    utilisateur,
    reglement_id,
    motif,
):
    """Annule un règlement appartenant à cet espace."""

    return _annuler_mouvement(
        utilisateur=utilisateur,
        modele_dette=DetteFournisseur,
        modele_mouvement=ReglementFournisseur,
        relation_fiche="fournisseur",
        mouvement_id=reglement_id,
        motif=motif,
    )