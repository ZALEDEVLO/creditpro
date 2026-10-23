"""Lancement PayTech : reservation durable, reseau, enregistrement.

A appeler hors transaction depuis un controleur avec controle d'acces.
Aucune attribution, aucune confirmation de paiement, aucune relance auto.
"""
import re

from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from .commande_abonnement_services import (
    _commande_a_paiement_confirme,
    _commande_pour_transaction_verrouillee,
)
from .models import (
    PrestatairePaiementAbonnement, Proprietaire,
    StatutTransactionAbonnement, TransactionAbonnement,
)
from .paytech_configuration import (
    environnement_configure, headers_api, verifier_urls,
)
from .paytech_services import (
    ErreurPayTech, creer_demande_paiement, lien_paiement, token_valide,
)
from .transaction_abonnement_services import _verrouiller_proprietaire_autorise


def _exiger_hors_transaction():
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured(
            "Le lancement PayTech doit etre appele hors transaction de base."
        )
    headers_api()


def _transaction_verrouillee(proprietaire, transaction_id, environnement):
    try:
        return TransactionAbonnement.objects.select_for_update().get(
            pk=transaction_id,
            proprietaire=proprietaire,
            environnement=environnement,
            prestataire=PrestatairePaiementAbonnement.PAYTECH,
        )
    except TransactionAbonnement.DoesNotExist:
        raise ValidationError(
            "Cette transaction PayTech est introuvable.",
            code="transaction_introuvable",
        ) from None


def _enregistrer_incertain(*, proprietaire_id, transaction_id, environnement, erreur):
    with transaction.atomic(durable=True):
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id, environnement)
        code = erreur.code
        if not isinstance(code, str) or not re.fullmatch(r"[a-z_]{1,100}", code):
            code = "erreur_creation_interne"
        http = erreur.http_prestataire
        http = str(http) if type(http) is int and 100 <= http <= 599 else "inconnu"
        succes = erreur.succes_prestataire
        succes = str(succes) if type(succes) is int and -9999 <= succes <= 9999 else "inconnu"
        token = erreur.token_recupere
        champs = ["a_verifier", "motif_verification", "modifie_le"]
        if paiement.statut == StatutTransactionAbonnement.CREATION_EN_COURS:
            paiement.creation_resultat_incertain = True
            champs.append("creation_resultat_incertain")
        if token_valide(token) and paiement.reference_prestataire is None:
            conflit = TransactionAbonnement.objects.filter(
                prestataire=PrestatairePaiementAbonnement.PAYTECH,
                environnement=environnement, reference_prestataire=token,
            ).exclude(pk=paiement.pk).exists()
            if conflit:
                code = "reference_paytech_deja_utilisee"
            else:
                paiement.reference_prestataire = token
                champs.append("reference_prestataire")
        elif token_valide(token) and paiement.reference_prestataire != token:
            code = "reference_locale_incoherente"
        paiement.a_verifier = True
        paiement.motif_verification = (
            f"Creation PayTech a examiner : {code} ; HTTP={http} ; success={succes}"
        )
        paiement.save(update_fields=champs)


def _enregistrer_facture(*, proprietaire_id, transaction_id, environnement, resultat):
    if not isinstance(resultat, dict) or not token_valide(resultat.get("token")):
        raise ErreurPayTech("resultat_creation_invalide")
    token = resultat["token"]
    if resultat.get("url_paiement") != lien_paiement(token) or type(resultat.get("success")) is not int or resultat["success"] != 1:
        raise ErreurPayTech("resultat_creation_invalide", token_recupere=token)
    with transaction.atomic(durable=True):
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id, environnement)
        if paiement.statut != StatutTransactionAbonnement.CREATION_EN_COURS:
            if (
                paiement.statut in (
                    StatutTransactionAbonnement.EN_ATTENTE,
                    StatutTransactionAbonnement.PAYEE,
                )
                and paiement.reference_prestataire == token
            ):
                return paiement, True
            raise ErreurPayTech(
                "etat_local_inattendu_apres_creation", token_recupere=token,
            )
        if paiement.reference_prestataire not in (None, token):
            raise ErreurPayTech("reference_locale_incoherente", token_recupere=token)
        paiement.reference_prestataire = token
        paiement.url_paiement = resultat["url_paiement"]
        paiement.facture_creee_le = timezone.now()
        paiement.dernier_code_prestataire = "1"
        paiement.statut = StatutTransactionAbonnement.EN_ATTENTE
        paiement.creation_resultat_incertain = False
        paiement.full_clean()
        paiement.save(update_fields=[
            "reference_prestataire", "url_paiement", "facture_creee_le",
            "dernier_code_prestataire", "statut", "creation_resultat_incertain",
            "modifie_le",
        ])
        return paiement, False


def lancer_paiement_abonnement_paytech(
    *, proprietaire_id, transaction_id, ipn_url, success_url, cancel_url,
):
    """Retourne (transaction_locale, facture_deja_existante).

    Une creation incertaine ne peut jamais etre relancee par cette fonction.
    Les URL sont construites par le serveur, pas fournies par le navigateur.
    """
    _exiger_hors_transaction()
    verifier_urls(ipn_url, success_url, cancel_url)
    environnement = environnement_configure()
    with transaction.atomic(durable=True):
        proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
        paiement = _transaction_verrouillee(proprietaire, transaction_id, environnement)
        if paiement.a_verifier or paiement.creation_resultat_incertain:
            raise ValidationError(
                "Cette tentative necessite une verification.",
                code="transaction_a_verifier",
            )
        if paiement.statut == StatutTransactionAbonnement.EN_ATTENTE:
            if (
                not token_valide(paiement.reference_prestataire)
                or paiement.url_paiement != lien_paiement(paiement.reference_prestataire)
                or paiement.facture_creee_le is None
            ):
                raise ValidationError(
                    "La facture en attente doit etre examinee.",
                    code="facture_a_verifier",
                )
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
                "Cette preparation contient deja un resultat de paiement.",
                code="preparation_incoherente",
            )
        paiement.full_clean()
        commande = _commande_pour_transaction_verrouillee(paiement)
        if _commande_a_paiement_confirme(commande):
            raise ValidationError(
                "Cette commande est deja financee.", code="paiement_deja_confirme",
            )
        autres = TransactionAbonnement.objects.filter(
            commande=commande,
        ).exclude(pk=paiement.pk)
        risque = autres.filter(
            Q(statut__in=[
                StatutTransactionAbonnement.CREATION_EN_COURS,
                StatutTransactionAbonnement.EN_ATTENTE,
            ])
            | Q(a_verifier=True) | Q(creation_resultat_incertain=True)
            | Q(reference_prestataire__isnull=False)
            | ~Q(url_paiement="")
        ).exists()
        if risque:
            raise ValidationError(
                "Une autre tentative de cette commande exige un rapprochement.",
                code="autre_tentative_a_verifier",
            )
        donnees = {
            "transaction_id": paiement.pk,
            "montant": paiement.montant,
            "nom_offre": paiement.nom_offre_applique,
            "devise": paiement.devise,
            "moyen_paiement": paiement.moyen_paiement,
            "ipn_url": ipn_url,
            "success_url": success_url,
            "cancel_url": cancel_url,
        }
        paiement.statut = StatutTransactionAbonnement.CREATION_EN_COURS
        paiement.save(update_fields=["statut", "modifie_le"])

    resultat = None
    try:
        resultat = creer_demande_paiement(**donnees)
        return _enregistrer_facture(
            proprietaire_id=proprietaire_id,
            transaction_id=transaction_id,
            environnement=environnement,
            resultat=resultat,
        )
    except ErreurPayTech as erreur:
        _enregistrer_incertain(
            proprietaire_id=proprietaire_id,
            transaction_id=transaction_id,
            environnement=environnement,
            erreur=erreur,
        )
        raise
    except Exception:
        token = resultat.get("token") if isinstance(resultat, dict) else None
        erreur = ErreurPayTech(
            "erreur_creation_interne",
            token_recupere=token if token_valide(token) else None,
        )
        _enregistrer_incertain(
            proprietaire_id=proprietaire_id,
            transaction_id=transaction_id,
            environnement=environnement,
            erreur=erreur,
        )
        raise erreur from None
