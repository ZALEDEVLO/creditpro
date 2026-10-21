"""Lancement test/live : reservation locale, reseau, enregistrement.

Appeler hors de toute transaction de base, avec un proprietaire
provenant du controle d'acces serveur. Les URL viennent du serveur.
Aucune attribution d'abonnement ; aucune relance automatique.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .models import (
    EnvironnementPaiementAbonnement, StatutTransactionAbonnement,
    TransactionAbonnement,
)
from .paydunya_services import (
    ErreurPayDunya, _configuration, _verifier_actions,
    creer_facture as creer_facture_sandbox,
)
from .transaction_abonnement_services import _verrouiller_proprietaire_autorise
from .paydunya_configuration import exiger_paiement_active, environnement_configure, mode_configure, exiger_sandbox
from .paydunya_protocol import token_valide, liens_facture


DOMAINES_PAIEMENT = ("paydunya.com", "app.paydunya.com")


def _exiger_execution_hors_transaction():
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured(
            "Le lancement PayDunya doit etre appele hors transaction de base."
        )
    if not getattr(settings, "PAYDUNYA_ENABLED", False):
        raise ImproperlyConfigured("L'integration PayDunya est desactivee.")
    exiger_paiement_active()


def _lien_local_valide(paiement):
    if paiement.environnement != environnement_configure():
        return False
    return paiement.url_paiement in liens_facture(paiement.reference_prestataire, mode_configure())


def _transaction_verrouillee(proprietaire, transaction_id):
    try:
        return TransactionAbonnement.objects.select_for_update().get(
            pk=transaction_id, proprietaire=proprietaire,
            environnement=environnement_configure(),
        )
    except TransactionAbonnement.DoesNotExist:
        raise ValidationError(
            "Cette transaction est introuvable.",
            code="transaction_introuvable",
        ) from None


def _enregistrer_incertain(*, proprietaire_id, transaction_id, erreur):
    # La reponse distante doit etre conservee meme si le compte a ete
    # suspendu entre la reservation et la reponse du prestataire.
    from .models import Proprietaire
    with transaction.atomic(durable=True):
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id)
        paiement.a_verifier = True
        paiement.motif_verification = "Creation PayDunya a examiner : " + erreur.code
        champs = ["a_verifier", "motif_verification", "modifie_le"]
        if paiement.statut == StatutTransactionAbonnement.CREATION_EN_COURS:
            paiement.creation_resultat_incertain = True
            champs.append("creation_resultat_incertain")
            if erreur.token_recupere and paiement.reference_prestataire is None:
                paiement.reference_prestataire = erreur.token_recupere
                champs.append("reference_prestataire")
        paiement.save(update_fields=champs)


def lancer_paiement_abonnement(*, proprietaire_id, transaction_id,
                                    callback_url, return_url, cancel_url):
    """Retourne (transaction_locale, facture_deja_existante).

    Si une facture valide est deja en attente, aucun appel API.
    Une creation en cours ou incertaine bloque tout nouveau lancement.
    Les erreurs apres reservation laissent la tentative non relancable.
    """
    _exiger_execution_hors_transaction()
    _configuration()

    # Phase 1 : reserver durablement la tentative.
    with transaction.atomic(durable=True):
        proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id)
        if paiement.a_verifier or paiement.creation_resultat_incertain:
            raise ValidationError(
                "Cette transaction necessite une verification avant toute action.",
                code="transaction_a_verifier",
            )
        if paiement.statut == StatutTransactionAbonnement.EN_ATTENTE:
            if not _lien_local_valide(paiement):
                raise ValidationError(
                    "La facture en attente doit etre examinee.")
            return paiement, True
        if paiement.statut != StatutTransactionAbonnement.PREPAREE:
            raise ValidationError(
                "Ce paiement a deja ete lance ou ne peut plus etre lance.",
                code="lancement_non_autorise",
            )
        if (
            paiement.reference_prestataire is not None or paiement.url_paiement
            or paiement.facture_creee_le is not None
            or paiement.paiement_confirme_le is not None
            or paiement.abonnement_id is not None
        ):
            raise ValidationError(
                "Cette preparation contient deja un resultat de paiement.")
        paiement.full_clean()
        # Valider les URL avant toute reservation ou requete distante.
        _verifier_actions(callback_url, return_url, cancel_url)
        if not paiement.email_facturation:
            raise ValidationError("L'adresse de facturation est absente.")
        donnees = {
            "transaction_id": paiement.pk, "montant": paiement.montant,
            "nom_offre": paiement.nom_offre_applique,
            "nom_client": proprietaire.nom,
            "email_facturation": paiement.email_facturation,
            "callback_url": callback_url, "return_url": return_url,
            "cancel_url": cancel_url,
        }
        paiement.statut = StatutTransactionAbonnement.CREATION_EN_COURS
        paiement.save(update_fields=["statut", "modifie_le"])

    # Phase 2 : aucun verrou de base pendant l'appel reseau.
    try:
        # Controle des identifiants et de l'absence de transaction.
        _configuration()
        resultat = creer_facture_sandbox(**donnees)
    except ErreurPayDunya as erreur:
        _enregistrer_incertain(
            proprietaire_id=proprietaire_id,
            transaction_id=transaction_id, erreur=erreur,
        )
        raise
    except Exception:
        erreur = ErreurPayDunya(
            "erreur_creation_interne", creation_incertaine=True)
        _enregistrer_incertain(
            proprietaire_id=proprietaire_id,
            transaction_id=transaction_id, erreur=erreur,
        )
        raise erreur from None

    # Phase 3 : enregistrer la facture sans attribuer de periode.
    from .models import Proprietaire
    with transaction.atomic(durable=True):
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id)
        if paiement.statut != StatutTransactionAbonnement.CREATION_EN_COURS:
            # Ne jamais retrograder un paiement deja confirme par un autre traitement.
            if (
                paiement.statut in (
                    StatutTransactionAbonnement.EN_ATTENTE, StatutTransactionAbonnement.PAYEE)
                and paiement.reference_prestataire == resultat["token"]
            ):
                return paiement, True
            raise ErreurPayDunya(
                "etat_local_inattendu_apres_creation", creation_incertaine=True)
        if paiement.reference_prestataire not in (None, resultat["token"]):
            raise ErreurPayDunya(
                "reference_locale_incoherente", creation_incertaine=True)
        paiement.reference_prestataire = resultat["token"]
        paiement.url_paiement = resultat["url_paiement"]
        paiement.facture_creee_le = timezone.now()
        paiement.dernier_code_prestataire = resultat["response_code"]
        paiement.statut = StatutTransactionAbonnement.EN_ATTENTE
        paiement.creation_resultat_incertain = False
        paiement.full_clean()
        paiement.save(update_fields=[
            "reference_prestataire", "url_paiement", "facture_creee_le",
            "dernier_code_prestataire", "statut", "creation_resultat_incertain", "modifie_le",
        ])
        return paiement, False


def lancer_paiement_abonnement_test(**kwargs):
    exiger_sandbox()
    return lancer_paiement_abonnement(**kwargs)
