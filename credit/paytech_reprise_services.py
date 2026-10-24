"""Reprise PayTech conservatrice, sans reseau ni nouvelle tentative.

Les seuls etats distants observes sont running et success. Une annulation
IPN ne prouve pas un etat final serveur. Tant que les autres etats ne sont
pas pris en charge, aucun nouveau paiement incertain n'est prepare ici.
"""
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction

from .models import TransactionAbonnement
from .paytech_configuration import environnement_configure, headers_api
from .paytech_services import lien_paiement, token_valide
from .commande_abonnement_services import _commande_pour_transaction_verrouillee
from .transaction_abonnement_services import _verrouiller_proprietaire_autorise

CHAMPS_COMMANDE = (
    "proprietaire_id", "offre_id", "nom_offre_applique", "type_offre_applique",
    "montant", "devise", "environnement",
)


def preparation_saine(paiement):
    return (
        paiement.statut == "preparee" and not paiement.a_verifier
        and not paiement.creation_resultat_incertain
        and paiement.reference_prestataire is None and not paiement.url_paiement
        and paiement.facture_creee_le is None and paiement.paiement_confirme_le is None
        and paiement.abonnement_id is None
    )


def lien_local_valide(paiement):
    token = paiement.reference_prestataire
    return token_valide(token) and paiement.url_paiement == lien_paiement(token)


def commande_correspondante(paiement, commande):
    return commande is None or all(
        getattr(paiement, nom) == getattr(commande, nom) for nom in CHAMPS_COMMANDE
    )


def evaluer_historique(tentatives, commande=None):
    """Retourne (action, code). Ne fait aucune lecture ni ecriture."""
    if not tentatives:
        return "examiner", "historique_vide"
    if (commande is not None and commande.abonnement_id is not None) or any(
        t.statut == "payee" or t.paiement_confirme_le is not None or t.abonnement_id is not None
        for t in tentatives
    ):
        return "verifier_attribution", "paiement_deja_confirme"
    if any(t.prestataire != "paytech" for t in tentatives):
        return "examiner", "historique_prestataires_distincts"
    if any(not commande_correspondante(t, commande) for t in tentatives):
        return "examiner", "conditions_commande_incoherentes"
    for ancienne in tentatives[:-1]:
        if (
            ancienne.a_verifier or ancienne.creation_resultat_incertain
            or ancienne.statut in ("creation_en_cours", "en_attente")
            or ancienne.reference_prestataire is not None or ancienne.url_paiement
            or ancienne.facture_creee_le is not None
        ):
            return "examiner", "ancienne_tentative_a_rapprocher"
    derniere = tentatives[-1]
    if derniere.a_verifier or derniere.creation_resultat_incertain or derniere.statut == "creation_en_cours":
        return "examiner", "creation_ou_paiement_a_rapprocher"
    if preparation_saine(derniere):
        return "utiliser_preparation", "preparation_existante"
    if derniere.statut == "en_attente" and lien_local_valide(derniere) and derniere.facture_creee_le is not None:
        return "continuer", "facture_existante"
    return "examiner", "etat_paytech_a_rapprocher"


@transaction.atomic
def reprendre_transaction_abonnement_paytech(*, proprietaire_id, transaction_id, risque_accepte=False):
    """Retourne la derniere tentative saine, False. Ne cree aucune tentative.

    risque_accepte reste compatible avec le formulaire, mais ne leve jamais
    une incertitude financiere ni les protections du lancement PayTech.
    """
    if type(risque_accepte) is not bool:
        raise ValidationError("Acceptation du risque invalide.", code="acceptation_invalide")
    headers_api()
    environnement = environnement_configure()
    proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
    try:
        origine = TransactionAbonnement.objects.select_for_update().get(
            pk=transaction_id, proprietaire=proprietaire,
            prestataire="paytech", environnement=environnement,
        )
    except TransactionAbonnement.DoesNotExist:
        raise ValidationError("Cette transaction PayTech est introuvable.", code="transaction_introuvable") from None
    commande = _commande_pour_transaction_verrouillee(origine)
    # Ne pas filtrer les autres tentatives par prestataire ou environnement :
    # leur presence peut justement signaler un historique incoherent.
    tentatives = list(TransactionAbonnement.objects.select_for_update().filter(
        commande=commande,
    ).order_by("cree_le", "pk"))
    action, code = evaluer_historique(tentatives, commande)
    if action in ("utiliser_preparation", "continuer"):
        return tentatives[-1], False
    message = (
        "Un paiement est deja confirme : verifier l'attribution, ne pas repayer."
        if action == "verifier_attribution"
        else "Un rapprochement est necessaire. Aucun nouvel essai de paiement n'a ete prepare."
    )
    raise ValidationError(message, code=code)
