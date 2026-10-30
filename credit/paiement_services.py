from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .abonnement_acces_services import (
    ecriture_metier_autorisee,
)
from .models import (
    ZERO,
    Dette,
    Paiement,
    Proprietaire,
    StatutPaiement,
)


# ==================================================
# CONTRÔLES COMMUNS
# ==================================================
def _verifier_proprietaire(proprietaire_id):
    """
    Verrouille et vérifie l'espace propriétaire et son compte.

    Vérifie également qu'une période d'abonnement en cours
    ou en grâce autorise les écritures métier.

    Cette fonction doit être appelée dans une transaction.

    Ordre de verrouillage utilisé par ces services :
    propriétaire, utilisateur, dette, puis paiement.
    """

    proprietaire = get_object_or_404(
        Proprietaire.objects.select_for_update(),
        pk=proprietaire_id,
    )

    utilisateur = get_object_or_404(
        get_user_model().objects.select_for_update(),
        pk=proprietaire.utilisateur_id,
    )

    if (
        not proprietaire.actif
        or not utilisateur.is_active
        or utilisateur.is_staff
        or utilisateur.is_superuser
        or not proprietaire.email_est_verifie
    ):
        raise ValidationError(
            "Cet espace propriétaire n'est pas autorisé "
            "à enregistrer des mouvements.",
            code="proprietaire_non_autorise",
        )

    if not ecriture_metier_autorisee(proprietaire):
        raise ValidationError(
            "Les encaissements et leurs annulations nécessitent "
            "une période d'abonnement en cours ou en grâce.",
            code="abonnement_non_valable",
        )

    return proprietaire


def _valider_motif_annulation(motif_annulation):
    """Retourne un motif normalisé et valide."""

    if not isinstance(motif_annulation, str):
        raise ValidationError(
            "Le motif de l'annulation est obligatoire.",
            code="motif_obligatoire",
        )

    motif = motif_annulation.strip()

    if len(motif) < 3:
        raise ValidationError(
            "Le motif de l'annulation doit contenir "
            "au moins trois caractères.",
            code="motif_trop_court",
        )

    if len(motif) > 2000:
        raise ValidationError(
            "Le motif de l'annulation ne peut pas dépasser "
            "2 000 caractères.",
            code="motif_trop_long",
        )

    return motif


# ==================================================
# ENREGISTREMENT D'UN ENCAISSEMENT
# ==================================================
@transaction.atomic
def enregistrer_encaissement(
    *,
    proprietaire_id,
    dette_id,
    montant,
    date_paiement,
    mode_paiement,
    reference="",
    note_interne="",
):
    """Enregistre un paiement autorisé sans dépasser le solde."""

    proprietaire = _verifier_proprietaire(proprietaire_id)

    # Tous les services modifiant les encaissements d'une dette
    # doivent verrouiller cette dette avant de recalculer le solde.
    dette = get_object_or_404(
        Dette.objects.select_for_update(),
        pk=dette_id,
        client__proprietaire=proprietaire,
    )

    paiement = Paiement(
        dette=dette,
        montant=montant,
        date_paiement=date_paiement,
        mode_paiement=mode_paiement,
        reference=reference,
        note_interne=note_interne,
        statut=StatutPaiement.VALIDE,
    )

    # Vérifie les champs et les contraintes du modèle.
    paiement.full_clean()

    # Le calcul inclut uniquement les mouvements validés.
    solde = dette.solde

    if solde <= ZERO:
        raise ValidationError(
            "Cette dette ne possède plus de solde à encaisser.",
            code="dette_sans_solde",
        )

    if paiement.montant > solde:
        solde_affiche = f"{solde:,.0f}".replace(",", " ")

        raise ValidationError(
            "Le montant reçu ne peut pas dépasser "
            f"le solde restant de {solde_affiche} FCFA.",
            code="montant_superieur_au_solde",
        )

    paiement.save()

    return paiement


# ==================================================
# ANNULATION D'UN ENCAISSEMENT
# ==================================================
@transaction.atomic
def annuler_encaissement(
    *,
    proprietaire_id,
    paiement_id,
    motif_annulation,
):
    """Annule un encaissement autorisé sans supprimer son historique."""

    proprietaire = _verifier_proprietaire(proprietaire_id)

    # Identifie la dette sans exposer un mouvement d'un autre espace.
    paiement_initial = get_object_or_404(
        Paiement.objects.only("pk", "dette_id"),
        pk=paiement_id,
        dette__client__proprietaire=proprietaire,
    )

    # Même ordre de verrouillage que pour l'enregistrement :
    # propriétaire, utilisateur, dette, puis paiement.
    dette = get_object_or_404(
        Dette.objects.select_for_update(),
        pk=paiement_initial.dette_id,
        client__proprietaire=proprietaire,
    )

    paiement = get_object_or_404(
        Paiement.objects.select_for_update(),
        pk=paiement_id,
        dette=dette,
        dette__client__proprietaire=proprietaire,
    )

    # Pour un espace autorisé, une répétition ne change
    # ni le motif ni la date initiale.
    # Aucun nouveau motif n'est nécessaire pour retourner
    # une opération déjà annulée.
    if paiement.statut == StatutPaiement.ANNULE:
        return paiement

    motif = _valider_motif_annulation(motif_annulation)

    paiement.statut = StatutPaiement.ANNULE
    paiement.motif_annulation = motif
    paiement.annule_le = timezone.now()

    paiement.full_clean()

    paiement.save(
        update_fields=[
            "statut",
            "motif_annulation",
            "annule_le",
            "modifie_le",
        ],
    )

    # Une annulation reouvre la dette dans la liste courante.
    if dette.comptabilisee_le is not None:
        dette.comptabilisee_le = None
        dette.save(update_fields=["comptabilisee_le", "modifie_le"])

    return paiement

# Classement interne des dettes clients soldées.
@transaction.atomic
def comptabiliser_dette(*, proprietaire_id, dette_id):
    proprietaire = _verifier_proprietaire(proprietaire_id)
    dette = get_object_or_404(
        Dette.objects.select_for_update(),
        pk=dette_id,
        client__proprietaire=proprietaire,
    )
    if dette.solde != ZERO:
        raise ValidationError(
            "Seule une dette entièrement soldée, sans trop-perçu, "
            "peut être comptabilisée.",
            code="dette_non_soldee",
        )
    if dette.comptabilisee_le is None:
        dette.comptabilisee_le = timezone.now()
        dette.save(update_fields=["comptabilisee_le", "modifie_le"])
    return dette
