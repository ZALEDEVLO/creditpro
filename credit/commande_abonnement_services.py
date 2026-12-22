"""Primitives locales des commandes, sans appel reseau.

Fonctions internes : l'appelant doit etre dans atomic et avoir verrouille
le proprietaire puis la transaction. Ne pas exposer comme actions HTTP.
"""
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.models import Q

from .models import (
    CommandeAbonnement,
    PrestatairePaiementAbonnement,
    StatutTransactionAbonnement,
    TransactionAbonnement,
)


def _exiger_transaction():
    if not connection.in_atomic_block:
        raise RuntimeError("Cette operation exige une transaction de base.")


def _verifier_conditions_commande(paiement, commande):
    champs = (
        "proprietaire_id", "offre_id", "nom_offre_applique",
        "type_offre_applique", "montant", "devise", "environnement",
    )
    if any(getattr(paiement, nom) != getattr(commande, nom) for nom in champs):
        raise ValidationError(
            "La tentative ne correspond pas a la commande.",
            code="commande_non_correspondante",
        )


def _commande_pour_transaction_verrouillee(paiement):
    _exiger_transaction()
    if paiement.commande_id:
        commande = CommandeAbonnement.objects.select_for_update().get(
            pk=paiement.commande_id,
        )
        _verifier_conditions_commande(paiement, commande)
        return commande
    commande = CommandeAbonnement(
        proprietaire_id=paiement.proprietaire_id,
        offre_id=paiement.offre_id,
        nom_offre_applique=paiement.nom_offre_applique,
        type_offre_applique=paiement.type_offre_applique,
        montant=paiement.montant,
        devise=paiement.devise,
        environnement=paiement.environnement,
        abonnement_id=paiement.abonnement_id,
    )
    commande.full_clean()
    commande.save(force_insert=True)
    paiement.commande = commande
    paiement.save(update_fields=["commande"])
    return commande


def _commande_a_paiement_confirme(commande):
    _exiger_transaction()
    if commande.abonnement_id:
        return True
    return TransactionAbonnement.objects.filter(commande=commande).filter(
        Q(statut=StatutTransactionAbonnement.PAYEE)
        | Q(paiement_confirme_le__isnull=False)
        | Q(abonnement__isnull=False)
    ).exists()


def _creer_tentative_commande_verrouillee(
    commande,
    proprietaire,
    *,
    prestataire=PrestatairePaiementAbonnement.PAYDUNYA,
):
    """Prepare localement une tentative pour le prestataire indique.

    Le defaut historique est transitoire : il preserve les appelants
    existants jusqu'au remplacement du parcours de paiement.
    Les nouveaux appelants PayTech doivent fournir prestataire="paytech".
    Aucun rattachement historique n'est reetiquete.
    Les controles de reprise restent a la charge du service appelant.
    """
    _exiger_transaction()
    if prestataire not in PrestatairePaiementAbonnement.values:
        raise ValidationError(
            "Ce prestataire de paiement n'est pas reconnu.",
            code="prestataire_invalide",
        )
    if commande.proprietaire_id != proprietaire.pk:
        raise ValidationError(
            "Cette commande appartient a un autre proprietaire.",
            code="commande_non_correspondante",
        )
    if _commande_a_paiement_confirme(commande):
        raise ValidationError(
            "Un paiement est deja confirme pour cette commande.",
            code="paiement_deja_confirme",
        )
    commande.full_clean()
    paiement = TransactionAbonnement(
        prestataire=prestataire,
        commande=commande,
        proprietaire=proprietaire,
        offre_id=commande.offre_id,
        nom_offre_applique=commande.nom_offre_applique,
        type_offre_applique=commande.type_offre_applique,
        montant=commande.montant,
        devise=commande.devise,
        environnement=commande.environnement,
        statut=StatutTransactionAbonnement.PREPAREE,
        email_facturation=proprietaire.email,
        moyen_paiement="",
    )
    paiement.full_clean()
    paiement.save(force_insert=True)
    return paiement
