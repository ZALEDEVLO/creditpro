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
from .commande_abonnement_services import (
    _commande_pour_transaction_verrouillee, _commande_a_paiement_confirme,
)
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
    import re
    from .models import Proprietaire
    with transaction.atomic(durable=True):
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id)
        http = getattr(erreur, "http_prestataire", None)
        code = getattr(erreur, "code_prestataire", None)
        http_filtre = str(http) if type(http) is int and 100 <= http <= 599 else "inconnu"
        code_filtre = code if isinstance(code, str) and re.fullmatch(r"[0-9]{2,5}", code) else "inconnu"
        paiement.a_verifier = True
        paiement.motif_verification = (
            "Creation PayDunya a examiner : " + erreur.code
            + f" ; HTTP={http_filtre} ; code={code_filtre}"
        )
        champs = ["a_verifier", "motif_verification", "modifie_le"]
        if paiement.statut == StatutTransactionAbonnement.CREATION_EN_COURS:
            paiement.creation_resultat_incertain = True
            champs.append("creation_resultat_incertain")
        token = getattr(erreur, "token_recupere", None)
        if token_valide(token, mode_configure()) and paiement.reference_prestataire is None:
            paiement.reference_prestataire = token
            champs.append("reference_prestataire")
        paiement.save(update_fields=champs)


def _est_derniere_tentative(paiement):
    derniere = TransactionAbonnement.objects.filter(
        commande_id=paiement.commande_id,
    ).order_by("-cree_le", "-pk").values_list("pk", flat=True).first()
    return derniere == paiement.pk


def lancer_paiement_abonnement(*, proprietaire_id, transaction_id,
                               callback_url, return_url, cancel_url):
    """Reserve une seule fois, cree hors verrous, conserve la reponse distante.

    Une tentative remplacee ne doit pas etre relancee. Un retour API tardif
    reste rapprocheable mais n'est pas expose comme un lien a payer.
    """
    _exiger_execution_hors_transaction()
    _configuration()
    with transaction.atomic(durable=True):
        proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id)
        commande = _commande_pour_transaction_verrouillee(paiement)
        if _commande_a_paiement_confirme(commande):
            raise ValidationError("Cette commande a deja un paiement confirme.",
                                  code="paiement_deja_confirme")
        if not _est_derniere_tentative(paiement):
            raise ValidationError("Une tentative plus recente existe. Utilisez cette derniere.",
                                  code="tentative_remplacee")
        if paiement.a_verifier or paiement.creation_resultat_incertain:
            raise ValidationError("Cette transaction necessite une verification.",
                                  code="transaction_a_verifier")
        if paiement.statut == StatutTransactionAbonnement.EN_ATTENTE:
            if not _lien_local_valide(paiement):
                raise ValidationError("La facture en attente doit etre examinee.")
            return paiement, True
        if paiement.statut != StatutTransactionAbonnement.PREPAREE:
            raise ValidationError("Ce paiement ne peut plus etre lance.",
                                  code="lancement_non_autorise")
        if (paiement.reference_prestataire is not None or paiement.url_paiement
            or paiement.facture_creee_le is not None
            or paiement.paiement_confirme_le is not None
            or paiement.abonnement_id is not None):
            raise ValidationError("Cette preparation contient deja un resultat de paiement.")
        paiement.full_clean()
        _verifier_actions(callback_url, return_url, cancel_url)
        if not paiement.email_facturation:
            raise ValidationError("L'adresse de facturation est absente.")
        donnees = {
            "transaction_id": paiement.pk, "montant": paiement.montant,
            "nom_offre": paiement.nom_offre_applique, "nom_client": proprietaire.nom,
            "email_facturation": paiement.email_facturation,
            "callback_url": callback_url, "return_url": return_url, "cancel_url": cancel_url,
        }
        paiement.statut = StatutTransactionAbonnement.CREATION_EN_COURS
        paiement.save(update_fields=["statut", "modifie_le"])

    try:
        _configuration()
        resultat = creer_facture_sandbox(**donnees)
    except ErreurPayDunya as erreur:
        _enregistrer_incertain(proprietaire_id=proprietaire_id,
                              transaction_id=transaction_id, erreur=erreur)
        raise
    except Exception:
        erreur = ErreurPayDunya("erreur_creation_interne", creation_incertaine=True)
        _enregistrer_incertain(proprietaire_id=proprietaire_id,
                              transaction_id=transaction_id, erreur=erreur)
        raise erreur from None

    from .models import Proprietaire
    tardive = False
    try:
        with transaction.atomic(durable=True):
            proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
            paiement = _transaction_verrouillee(proprietaire, transaction_id)
            commande = _commande_pour_transaction_verrouillee(paiement)
            if paiement.statut != StatutTransactionAbonnement.CREATION_EN_COURS:
                if (paiement.statut in (StatutTransactionAbonnement.EN_ATTENTE,
                                       StatutTransactionAbonnement.PAYEE)
                    and paiement.reference_prestataire == resultat["token"]):
                    return paiement, True
                raise ErreurPayDunya("etat_local_inattendu_apres_creation", creation_incertaine=True)
            if paiement.reference_prestataire not in (None, resultat["token"]):
                raise ErreurPayDunya("reference_locale_incoherente", creation_incertaine=True)
            tardive = (not _est_derniere_tentative(paiement)
                       or _commande_a_paiement_confirme(commande))
            paiement.reference_prestataire = resultat["token"]
            paiement.url_paiement = resultat["url_paiement"]
            paiement.facture_creee_le = timezone.now()
            paiement.dernier_code_prestataire = resultat["response_code"]
            paiement.statut = StatutTransactionAbonnement.EN_ATTENTE
            paiement.creation_resultat_incertain = False
            if tardive:
                paiement.a_verifier = True
                paiement.motif_verification = (
                    "Creation PayDunya a examiner : facture_tardive_a_rapprocher"
                )
            paiement.full_clean()
            paiement.save(update_fields=[
                "reference_prestataire", "url_paiement", "facture_creee_le",
                "dernier_code_prestataire", "statut", "creation_resultat_incertain",
                "a_verifier", "motif_verification", "modifie_le",
            ])
    except Exception as exc:
        token = resultat.get("token") if isinstance(resultat, dict) else None
        erreur = ErreurPayDunya(
            exc.code if isinstance(exc, ErreurPayDunya) else "enregistrement_facture_non_abouti",
            creation_incertaine=True, http_prestataire=200,
            code_prestataire="00",
            token_recupere=token if token_valide(token, mode_configure()) else None,
        )
        _enregistrer_incertain(proprietaire_id=proprietaire_id,
                              transaction_id=transaction_id, erreur=erreur)
        raise erreur from None
    if tardive:
        # Lever APRES le commit : le token doit rester en base pour rapprochement.
        raise ErreurPayDunya("facture_tardive_a_rapprocher", creation_incertaine=False)
    return paiement, False


def lancer_paiement_abonnement_test(**kwargs):
    exiger_sandbox()
    return lancer_paiement_abonnement(**kwargs)
