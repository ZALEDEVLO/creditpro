"""Preparation idempotente d'un brouillon de facturation, sans envoi.

Aucun PDF, numero de facture, traitement fiscal ou appel PayTech.
L'appelant controle l'acces et fournit les identifiants depuis le serveur.
"""
import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.validators import validate_email
from django.db import connection, transaction

from .models import (
    CommandeAbonnement, DossierFacturationAbonnement, Proprietaire,
    TransactionAbonnement,
)


def token_valide(token):
    # Verification de format reprise de l'ancien module PayTech.
    return isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,255}", token) is not None


CHAMPS_COMMANDE = (
    "proprietaire_id", "offre_id", "nom_offre_applique", "type_offre_applique",
    "montant", "devise", "environnement",
)


def preparer_dossier_facturation(*, proprietaire_id, transaction_id):
    """Retourne (dossier, cree). L'etat reste toujours a_completer.

    L'email, le nom et les conditions ne sont jamais actualises au rejeu.
    La preparation n'emet aucun document fiscal et n'envoie aucun message.
    """
    if getattr(settings, "FACTURATION_PREPARATION_ENABLED", False) is not True:
        raise ImproperlyConfigured("Preparation des dossiers de facturation desactivee.")
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured("Appeler la preparation hors transaction externe.")
    with transaction.atomic(durable=True):
        try:
            proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
            paiement = TransactionAbonnement.objects.select_for_update().get(
                pk=transaction_id, proprietaire=proprietaire, prestataire="paytech", environnement="production",
            )
        except (Proprietaire.DoesNotExist, TransactionAbonnement.DoesNotExist):
            raise ValidationError("Paiement de production introuvable.", code="transaction_introuvable") from None
        if paiement.commande_id is None:
            raise ValidationError("Une commande rattachee est necessaire.", code="commande_absente")
        commande = CommandeAbonnement.objects.select_for_update().get(pk=paiement.commande_id)
        if any(getattr(commande, nom) != getattr(paiement, nom) for nom in CHAMPS_COMMANDE):
            raise ValidationError("Conditions de commande incoherentes.", code="commande_incoherente")
        existant = DossierFacturationAbonnement.objects.select_for_update().filter(commande=commande).first()
        if existant is not None:
            if existant.transaction_id != paiement.pk or existant.proprietaire_id != proprietaire.pk:
                raise ValidationError("Un dossier existe pour un autre paiement de cette commande.", code="dossier_autre_paiement")
            return existant, False
        if (
            paiement.statut != "payee" or paiement.paiement_confirme_le is None
            or paiement.statut_prestataire != "completed"
            or paiement.derniere_verification_reussie_le is None
            or paiement.dernier_code_prestataire != "1"
            or paiement.montant_verifie != paiement.montant or paiement.devise != "XOF"
            or paiement.creation_resultat_incertain or paiement.a_verifier
            or not token_valide(paiement.reference_prestataire)
        ):
            raise ValidationError("Un paiement confirme sans anomalie est necessaire.", code="preuves_paiement_incompletes")
        if paiement.abonnement_id is None or paiement.attribution_effectuee_le is None or commande.abonnement_id != paiement.abonnement_id:
            raise ValidationError("La periode doit etre attribuee et rattachee a la commande.", code="attribution_incomplete")
        paiement.full_clean()
        commande.full_clean()
        periode = paiement.abonnement
        email = (paiement.email_facturation or proprietaire.email or "").strip().lower()
        if not proprietaire.email_est_verifie or email != (proprietaire.email or "").strip().lower():
            raise ValidationError("L'adresse de facturation doit etre rapprochee du profil verifie.", code="email_facturation_a_verifier")
        validate_email(email)
        dossier = DossierFacturationAbonnement(
            commande=commande, transaction=paiement, proprietaire=proprietaire,
            nom_destinataire=proprietaire.nom, email_destinataire=email,
            nom_offre=paiement.nom_offre_applique, montant_commande=paiement.montant,
            devise=paiement.devise, debut_periode=periode.debut_le, fin_periode=periode.echeance_le,
            emetteur={},
        )
        dossier.full_clean()
        dossier.save(force_insert=True)
        return dossier, True
