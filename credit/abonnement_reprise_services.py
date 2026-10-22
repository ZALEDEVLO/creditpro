"""Preparation explicite d'une nouvelle tentative, sans reseau ni attribution.

Reserve a une action POST authentifiee et protegee CSRF. L'identite du
proprietaire vient du serveur. Aucun statut navigateur ne constitue une preuve.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.utils import timezone
from .models import TransactionAbonnement, StatutTransactionAbonnement
from .paydunya_configuration import exiger_paiement_active, environnement_configure
from .paydunya_protocol import token_valide, liens_facture
from .paydunya_configuration import mode_configure
from .abonnement_reprise_regles import decider_reprise
from .commande_abonnement_services import (
    _commande_pour_transaction_verrouillee, _commande_a_paiement_confirme,
    _creer_tentative_commande_verrouillee, _verifier_conditions_commande,
)
from .transaction_abonnement_services import _verrouiller_proprietaire_autorise


def _preparation_saine(paiement):
    return (
        paiement.statut == StatutTransactionAbonnement.PREPAREE
        and not paiement.a_verifier and not paiement.creation_resultat_incertain
        and paiement.reference_prestataire is None and not paiement.url_paiement
        and paiement.facture_creee_le is None and paiement.paiement_confirme_le is None
        and paiement.abonnement_id is None
    )


def _etat_final_verifie(paiement):
    attendu = {StatutTransactionAbonnement.ECHOUEE: "failed",
               StatutTransactionAbonnement.ANNULEE: "cancelled"}
    return (
        paiement.statut_prestataire == attendu.get(paiement.statut)
        and paiement.derniere_verification_reussie_le is not None
        and paiement.dernier_code_prestataire == "00"
        and paiement.montant_verifie == paiement.montant
        and token_valide(paiement.reference_prestataire, mode_configure())
    )


@transaction.atomic
def reprendre_transaction_abonnement(*, proprietaire_id, transaction_id,
                                     risque_accepte=False):
    """Retourne (tentative_a_afficher, creee).

    Ne relance JAMAIS l'API sur la tentative d'origine. Un second POST visant
    l'ancienne tentative retrouve la derniere preparation au lieu d'en creer
    une autre. Le verrou proprietaire serialise preparation et reprise.
    """
    if type(risque_accepte) is not bool:
        raise ValidationError("Acceptation du risque invalide.", code="acceptation_invalide")
    exiger_paiement_active()
    proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
    try:
        origine = TransactionAbonnement.objects.select_for_update().get(
            pk=transaction_id, proprietaire=proprietaire,
            environnement=environnement_configure(),
        )
    except TransactionAbonnement.DoesNotExist:
        raise ValidationError("Cette transaction est introuvable.",
                              code="transaction_introuvable") from None
    commande = _commande_pour_transaction_verrouillee(origine)
    if _commande_a_paiement_confirme(commande):
        raise ValidationError("Un paiement est confirme : verifier l'attribution, ne pas repayer.",
                              code="paiement_deja_confirme")
    tentatives = list(TransactionAbonnement.objects.select_for_update().filter(
        commande=commande,
    ).order_by("cree_le", "pk"))
    derniere = tentatives[-1]
    _verifier_conditions_commande(derniere, commande)

    # Verifier toutes les tentatives, pas seulement celle affichee au navigateur.
    finales = (StatutTransactionAbonnement.ECHOUEE, StatutTransactionAbonnement.ANNULEE)
    for tentative in tentatives:
        _verifier_conditions_commande(tentative, commande)
        if tentative.a_verifier and not tentative.creation_resultat_incertain:
            raise ValidationError("Une anomalie de paiement doit etre examinee.",
                                  code="anomalie_a_rapprocher")
    if derniere.statut in finales and not derniere.creation_resultat_incertain:
        if not _etat_final_verifie(derniere):
            raise ValidationError("L'etat final doit etre confirme par le serveur.",
                                  code="etat_final_non_verifie")
    if derniere.statut == StatutTransactionAbonnement.PREPAREE and not _preparation_saine(derniere):
        raise ValidationError("La preparation contient des donnees inattendues.",
                              code="preparation_incoherente")
    age = max(0, int((timezone.now() - derniere.modifie_le).total_seconds()))
    try:
        decision = decider_reprise(
            statut=derniere.statut, a_verifier=derniere.a_verifier,
            creation_incertaine=derniere.creation_resultat_incertain,
            lien_valide=derniere.url_paiement in liens_facture(
                derniere.reference_prestataire, mode_configure()),
            age_tentative_secondes=age, nombre_tentatives=len(tentatives),
            risque_accepte=risque_accepte,
            delai_incertain_secondes=getattr(settings, "PAYDUNYA_REPRISE_DELAI_SECONDES", 600),
            maximum_tentatives=getattr(settings, "PAYDUNYA_REPRISE_MAX_TENTATIVES", 5),
        )
    except ValueError:
        raise ImproperlyConfigured("Configuration des limites de reprise invalide.") from None
    if decision.action in {"continuer", "utiliser_preparation"}:
        return derniere, False
    if decision.action != "nouvelle_tentative":
        messages = {
            "attendre": "La creation est recente. Attendez avant une nouvelle tentative.",
            "confirmer_risque": "Une ancienne facture peut encore etre payable. Une acceptation explicite est necessaire.",
            "examiner": "Cette commande necessite un examen avant une nouvelle tentative.",
        }
        raise ValidationError(messages.get(decision.action, "Reprise non autorisee."),
                              code=decision.motif)
    # Une incertitude d'un ancien essai reste pertinente apres l'echec du dernier.
    anciennes_incertaines = [
        t for t in tentatives[:-1]
        if t.creation_resultat_incertain
        or t.statut == StatutTransactionAbonnement.CREATION_EN_COURS
    ]
    if anciennes_incertaines:
        delai = getattr(settings, "PAYDUNYA_REPRISE_DELAI_SECONDES", 600)
        if any((timezone.now() - t.modifie_le).total_seconds() < delai
               for t in anciennes_incertaines):
            raise ValidationError("Une ancienne creation est encore recente.",
                                  code="creation_recente_ou_incertaine")
        if not risque_accepte:
            raise ValidationError("Une ancienne facture peut encore etre payable.",
                                  code="ancienne_facture_possiblement_payable")
    if any(t.statut == StatutTransactionAbonnement.EN_ATTENTE
           and not t.creation_resultat_incertain for t in tentatives[:-1]):
        raise ValidationError("Une ancienne facture en attente doit etre rapprochee.",
                              code="ancienne_facture_en_attente")
    # Les anciennes tentatives et leurs indicateurs financiers restent intacts.
    paiement = _creer_tentative_commande_verrouillee(commande, proprietaire)
    return paiement, True
