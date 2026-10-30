from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .abonnement_acces_services import (
    ecriture_metier_autorisee,
)
from .models import (
    DetteFournisseur,
    Proprietaire,
    ReglementFournisseur,
    StatutPaiement,
)


# ==================================================
# CONTRÔLES COMMUNS
# ==================================================
def _verifier_proprietaire(proprietaire_id):
    """Vérifie que l'espace et son abonnement autorisent l'écriture."""

    proprietaire = get_object_or_404(
        Proprietaire.objects.select_related("utilisateur"),
        pk=proprietaire_id,
    )

    utilisateur = proprietaire.utilisateur

    if (
        not proprietaire.actif
        or not utilisateur.is_active
        or utilisateur.is_staff
        or utilisateur.is_superuser
        or not proprietaire.email_est_verifie
    ):
        raise ValidationError(
            "Cet espace propriétaire n'est pas autorisé "
            "à enregistrer des mouvements."
        )

    if not ecriture_metier_autorisee(proprietaire):
        raise ValidationError(
            "Les règlements fournisseurs et leurs annulations "
            "nécessitent une période d'abonnement "
            "en cours ou en grâce.",
            code="abonnement_non_valable",
        )

    return proprietaire


# ==================================================
# ENREGISTREMENT D'UN RÈGLEMENT FOURNISSEUR
# ==================================================
@transaction.atomic
def enregistrer_reglement_fournisseur(
    *,
    proprietaire_id,
    dette_id,
    montant,
    date_paiement,
    mode_paiement,
    reference="",
    note_interne="",
):
    """Enregistre un règlement autorisé sans dépasser le solde."""

    proprietaire = _verifier_proprietaire(proprietaire_id)

    # Tous les services modifiant les règlements d'une dette
    # doivent prendre ce même verrou avant de recalculer le solde.
    dette = get_object_or_404(
        DetteFournisseur.objects.select_for_update(),
        pk=dette_id,
        fournisseur__proprietaire=proprietaire,
    )

    reglement = ReglementFournisseur(
        dette=dette,
        montant=montant,
        date_paiement=date_paiement,
        mode_paiement=mode_paiement,
        reference=reference,
        note_interne=note_interne,
        statut=StatutPaiement.VALIDE,
    )

    # Vérifie les champs et les contraintes du modèle.
    reglement.full_clean()

    # Recalcule le solde depuis les mouvements enregistrés.
    solde = dette.solde

    if solde <= 0:
        raise ValidationError(
            "Cette dette ne possède plus de solde à payer."
        )

    if reglement.montant > solde:
        solde_affiche = f"{solde:,.0f}".replace(",", " ")

        raise ValidationError(
            "Le montant versé ne peut pas dépasser "
            f"le solde restant de {solde_affiche} FCFA."
        )

    reglement.save()

    return reglement


# ==================================================
# ANNULATION D'UN RÈGLEMENT FOURNISSEUR
# ==================================================
@transaction.atomic
def annuler_reglement_fournisseur(
    *,
    proprietaire_id,
    reglement_id,
    motif_annulation,
):
    """Annule un règlement autorisé sans supprimer son historique."""

    proprietaire = _verifier_proprietaire(proprietaire_id)

    if not isinstance(motif_annulation, str):
        raise ValidationError(
            "Le motif de l'annulation est obligatoire."
        )

    motif = motif_annulation.strip()

    if len(motif) < 3:
        raise ValidationError(
            "Le motif de l'annulation doit contenir "
            "au moins trois caractères."
        )

    if len(motif) > 2000:
        raise ValidationError(
            "Le motif de l'annulation ne peut pas dépasser "
            "2 000 caractères."
        )

    # Identifie la dette sans exposer un mouvement d'un autre espace.
    reglement_initial = get_object_or_404(
        ReglementFournisseur.objects.only("pk", "dette_id"),
        pk=reglement_id,
        dette__fournisseur__proprietaire=proprietaire,
    )

    # Même ordre de verrouillage que pour l'enregistrement :
    # d'abord la dette, puis le mouvement.
    dette = get_object_or_404(
        DetteFournisseur.objects.select_for_update(),
        pk=reglement_initial.dette_id,
        fournisseur__proprietaire=proprietaire,
    )

    reglement = get_object_or_404(
        ReglementFournisseur.objects.select_for_update(),
        pk=reglement_id,
        dette=dette,
    )

    # Après les contrôles d'accès et de motif, une répétition
    # ne change ni le motif ni la date initiale.
    if reglement.statut == StatutPaiement.ANNULE:
        return reglement

    reglement.statut = StatutPaiement.ANNULE
    reglement.motif_annulation = motif
    reglement.annule_le = timezone.now()

    reglement.full_clean()

    reglement.save(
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

    return reglement


@transaction.atomic
def comptabiliser_dette_fournisseur(*, proprietaire_id, dette_id):
    """Classe une dette soldee sans modifier les reglements ni les montants."""
    proprietaire = _verifier_proprietaire(proprietaire_id)
    dette = get_object_or_404(
        DetteFournisseur.objects.select_for_update(),
        pk=dette_id,
        fournisseur__proprietaire=proprietaire,
    )
    if dette.solde != 0:
        raise ValidationError(
            "Seule une dette fournisseur entièrement soldée, sans trop-versé, "
            "peut être comptabilisée.",
            code="dette_fournisseur_non_soldee",
        )
    if dette.comptabilisee_le is None:
        dette.comptabilisee_le = timezone.now()
        dette.save(update_fields=["comptabilisee_le", "modifie_le"])
    return dette
