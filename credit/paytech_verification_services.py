"""Verification serveur PayTech, sans creation ni attribution d'abonnement.

Seuls les etats running et success observes sur le diagnostic sont pris en
charge. Tout autre etat exige un examen, sans deduction d'echec ou d'annulation.
La reponse observee ne fournit pas currency/env : ces valeurs viennent du
contexte local de creation, pas d'une pretendue verification de champs absents.
L'appelant controle l'acces ; une IPN doit retrouver la transaction en base.
"""
from decimal import Decimal, InvalidOperation
from uuid import UUID

import httpx
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .models import (
    NotificationAbonnement, Proprietaire, TransactionAbonnement,
    StatutTransactionAbonnement, TypeNotificationAbonnement,
)
from .paytech_configuration import API_BASE, environnement_configure, headers_api
from .paytech_services import ErreurPayTech, token_valide, _objet_sans_doublons

PREFIXE_VERIFICATION = "Verification PayTech : "
ETATS_OBSERVES = {"running": "pending", "success": "completed"}
CHAMPS_CONTEXTE = (
    "proprietaire_id", "offre_id", "nom_offre_applique", "type_offre_applique",
    "montant", "devise", "environnement", "prestataire", "commande_id",
)


def _erreur(code, http=None, succes=None):
    filtre = succes if type(succes) is int and -9999 <= succes <= 9999 else None
    return ErreurPayTech(
        code, creation_incertaine=False,
        http_prestataire=http, succes_prestataire=filtre,
    )


def _hors_transaction():
    headers = headers_api()
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured("La consultation PayTech doit etre effectuee hors transaction de base.")
    return headers


def _montant(valeur):
    if isinstance(valeur, bool) or not isinstance(valeur, (str, int, float, Decimal)):
        raise _erreur("montant_prestataire_invalide")
    try:
        montant = Decimal(str(valeur))
    except (InvalidOperation, ValueError):
        raise _erreur("montant_prestataire_invalide") from None
    if not montant.is_finite() or montant <= 0 or montant > Decimal("99999999999999") or montant != montant.to_integral_value():
        raise _erreur("montant_prestataire_invalide")
    return montant


def consulter_facture_paytech(
    *, token, transaction_id, montant_attendu,
    environnement_attendu, devise_attendue="XOF",
):
    """GET authentifie. Les champs *_local proviennent du contexte local."""
    headers = _hors_transaction()
    if not token_valide(token):
        raise ValidationError("Reference PayTech inexploitable.")
    try:
        reference = str(UUID(str(transaction_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValidationError("Reference locale invalide.") from None
    if devise_attendue != "XOF" or environnement_attendu != environnement_configure():
        raise ImproperlyConfigured("Contexte local PayTech incompatible.")
    attendu = _montant(montant_attendu)
    try:
        with httpx.Client(
            timeout=httpx.Timeout(20.0, connect=10.0),
            follow_redirects=False, trust_env=False, verify=True,
        ) as client:
            reponse = client.request(
                "GET", API_BASE + "/payment/get-status",
                params={"token_payment": token}, headers=headers,
            )
    except httpx.RequestError:
        raise _erreur("consultation_reseau_indisponible") from None
    if len(reponse.content) > 131072:
        raise _erreur("reponse_trop_volumineuse", reponse.status_code)
    try:
        donnees = reponse.json(object_pairs_hook=_objet_sans_doublons)
    except (ValueError, UnicodeError, RecursionError):
        raise _erreur("json_verification_invalide", reponse.status_code) from None
    if not isinstance(donnees, dict):
        raise _erreur("structure_verification_invalide", reponse.status_code)
    succes = donnees.get("success")
    if reponse.status_code != 200 or type(succes) is not int or succes != 1:
        raise _erreur("consultation_non_acceptee", reponse.status_code, succes)
    facture = donnees.get("payment")
    if not isinstance(facture, dict):
        raise _erreur("facture_absente", 200, 1)
    if facture.get("token") != token:
        raise _erreur("token_non_correspondant", 200, 1)
    if facture.get("ref_command") != reference:
        raise _erreur("transaction_non_correspondante", 200, 1)
    montant = _montant(facture.get("item_price"))
    montant_xof = _montant(facture.get("item_price_xof"))
    if montant != attendu or montant_xof != attendu:
        raise _erreur("montant_non_correspondant", 200, 1)
    etat = facture.get("state")
    if not isinstance(etat, str) or etat not in ETATS_OBSERVES:
        raise _erreur("statut_paytech_non_pris_en_charge", 200, 1)
    return {
        "token": token, "transaction_id": reference,
        "montant": montant, "montant_xof": montant_xof,
        "etat_paytech": etat, "statut": ETATS_OBSERVES[etat], "success": 1,
        "environnement_local": environnement_attendu, "devise_locale": "XOF",
    }


def _verrouiller(proprietaire_id, transaction_id, environnement):
    try:
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        return TransactionAbonnement.objects.select_for_update().get(
            pk=transaction_id, proprietaire=proprietaire,
            prestataire="paytech", environnement=environnement,
        )
    except (Proprietaire.DoesNotExist, TransactionAbonnement.DoesNotExist):
        raise ValidationError("Cette transaction PayTech est introuvable.", code="transaction_introuvable") from None


def _notification(paiement, type_notification):
    NotificationAbonnement.objects.get_or_create(
        transaction=paiement, type_notification=type_notification,
    )


def _anomalie(paiement, code):
    paiement.a_verifier = True
    if not paiement.motif_verification or paiement.motif_verification.startswith((
        PREFIXE_VERIFICATION, "Creation PayTech a examiner : ",
    )):
        paiement.motif_verification = PREFIXE_VERIFICATION + code
    paiement.save(update_fields=["a_verifier", "motif_verification", "modifie_le"])
    _notification(paiement, TypeNotificationAbonnement.VERIFICATION_REQUISE)


def _correspondance(resultat, paiement, token, contexte):
    if paiement.reference_prestataire != token:
        return "reference_locale_modifiee"
    if any(getattr(paiement, nom) != valeur for nom, valeur in contexte.items()):
        return "conditions_locales_modifiees"
    if not isinstance(resultat, dict):
        return "structure_verification_invalide"
    if resultat.get("token") != token or resultat.get("transaction_id") != str(paiement.pk):
        return "reference_non_correspondante"
    if resultat.get("environnement_local") != paiement.environnement or resultat.get("devise_locale") != "XOF" or paiement.devise != "XOF":
        return "contexte_local_non_correspondant"
    for nom in ("montant", "montant_xof"):
        valeur = resultat.get(nom)
        if not isinstance(valeur, Decimal) or not valeur.is_finite() or valeur != paiement.montant:
            return "montant_non_correspondant"
    etat = resultat.get("etat_paytech")
    if not isinstance(etat, str) or etat not in ETATS_OBSERVES or resultat.get("statut") != ETATS_OBSERVES[etat]:
        return "statut_non_correspondant"
    if type(resultat.get("success")) is not int or resultat["success"] != 1:
        return "consultation_non_acceptee"
    return None


def verifier_paiement_abonnement_paytech(*, proprietaire_id, transaction_id):
    """Retourne (transaction, nouvellement_confirmee), sans attribution.

    En TEST, les 3000 XOF nominaux ne prouvent pas un encaissement de 3000.
    Cette fonction ne convertit jamais une transaction TEST en PRODUCTION.
    """
    _hors_transaction()
    environnement = environnement_configure()
    with transaction.atomic(durable=True):
        paiement = _verrouiller(proprietaire_id, transaction_id, environnement)
        token = paiement.reference_prestataire
        if not token_valide(token) or paiement.statut == StatutTransactionAbonnement.PREPAREE:
            raise ValidationError("Aucune facture PayTech lancee et exploitable n'est enregistree.")
        contexte = {nom: getattr(paiement, nom) for nom in CHAMPS_CONTEXTE}
        paiement.derniere_verification_le = timezone.now()
        paiement.save(update_fields=["derniere_verification_le", "modifie_le"])
    try:
        resultat = consulter_facture_paytech(
            token=token, transaction_id=paiement.pk,
            montant_attendu=contexte["montant"],
            environnement_attendu=environnement, devise_attendue=contexte["devise"],
        )
    except ErreurPayTech as erreur:
        with transaction.atomic(durable=True):
            paiement = _verrouiller(proprietaire_id, transaction_id, environnement)
            _anomalie(paiement, erreur.code)
        raise

    erreur = None
    nouvelle_confirmation = False
    with transaction.atomic(durable=True):
        paiement = _verrouiller(proprietaire_id, transaction_id, environnement)
        probleme = _correspondance(resultat, paiement, token, contexte)
        if not probleme and paiement.statut == StatutTransactionAbonnement.PAYEE and resultat["statut"] != "completed":
            probleme = "regression_apres_confirmation"
        if not probleme and resultat["statut"] == "pending" and paiement.statut in (StatutTransactionAbonnement.ECHOUEE, StatutTransactionAbonnement.ANNULEE):
            probleme = "regression_apres_etat_final"
        if probleme:
            _anomalie(paiement, probleme)
            erreur = _erreur(probleme)
        else:
            paiement.statut_prestataire = resultat["statut"]
            paiement.montant_verifie = resultat["montant"]
            paiement.dernier_code_prestataire = "1"
            paiement.derniere_verification_reussie_le = timezone.now()
            paiement.creation_resultat_incertain = False
            if paiement.motif_verification.startswith((PREFIXE_VERIFICATION, "Creation PayTech a examiner : ")):
                paiement.a_verifier = False
                paiement.motif_verification = ""
            if resultat["statut"] == "completed":
                nouvelle_confirmation = paiement.statut != StatutTransactionAbonnement.PAYEE
                paiement.statut = StatutTransactionAbonnement.PAYEE
                if paiement.paiement_confirme_le is None:
                    paiement.paiement_confirme_le = timezone.now()
            else:
                paiement.statut = StatutTransactionAbonnement.EN_ATTENTE
            paiement.full_clean()
            paiement.save(update_fields=[
                "statut_prestataire", "montant_verifie", "dernier_code_prestataire",
                "derniere_verification_reussie_le", "creation_resultat_incertain",
                "a_verifier", "motif_verification", "statut", "paiement_confirme_le", "modifie_le",
            ])
            if resultat["statut"] == "completed":
                _notification(paiement, TypeNotificationAbonnement.PAIEMENT_CONFIRME)
    if erreur is not None:
        raise erreur
    return paiement, nouvelle_confirmation
