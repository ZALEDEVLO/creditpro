"""File IPN PayTech : reception durable puis verification serveur.

Aucun appel distant a la reception. Le traitement differe doit etre execute
periodiquement par la commande traiter_ipn_paytech --appliquer, apres activation.
Ne stocke jamais le corps IPN, son HMAC, le telephone ou un token candidat.
"""
import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .models import EvenementIPNAbonnement, Proprietaire, TransactionAbonnement
from .paytech_configuration import environnement_api, headers_api
from .paytech_services import ErreurPayTech, token_valide
from .paytech_verification_services import verifier_paiement_abonnement_paytech
from .paytech_attribution_production_services import attribuer_periode_transaction_paytech


def exiger_reception_production():
    if settings.DEBUG is not False or environnement_api() != "prod" or getattr(settings, "PAYTECH_IPN_ENABLED", False) is not True:
        raise ImproperlyConfigured("Reception IPN PayTech de production non activee.")
    headers_api()


def exiger_traitement_production():
    if settings.DEBUG is not False or environnement_api() != "prod" or getattr(settings, "PAYTECH_TRAITEMENT_ENABLED", False) is not True:
        raise ImproperlyConfigured("Traitement PayTech de production non active.")
    headers_api()
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured("Executer le traitement hors transaction appelante.")


def enregistrer_annonce_paytech(annonce):
    """L'annonce doit provenir du parseur HMAC, pas d'un formulaire navigateur."""
    exiger_reception_production()
    if annonce.environnement != "production" or annonce.devise != "XOF":
        raise ValidationError("Contexte IPN incompatible.", code="contexte_ipn_incompatible")
    try:
        proprietaire_id = TransactionAbonnement.objects.values_list("proprietaire_id", flat=True).get(
            pk=annonce.transaction_id, prestataire="paytech", environnement="production",
        )
    except TransactionAbonnement.DoesNotExist:
        raise ValidationError("Notification non rattachee.", code="facture_non_rattachee") from None
    with transaction.atomic():
        Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        paiement = TransactionAbonnement.objects.select_for_update().get(
            pk=annonce.transaction_id, proprietaire_id=proprietaire_id,
            prestataire="paytech", environnement="production",
        )
        if paiement.montant != annonce.montant or paiement.devise != annonce.devise:
            raise ValidationError("Montant non correspondant.", code="montant_ipn_non_correspondant")
        if paiement.reference_prestataire is not None:
            if paiement.reference_prestataire != annonce.token:
                raise ValidationError("Reference non correspondante.", code="token_ipn_non_correspondant")
        elif paiement.statut != "creation_en_cours":
            raise ValidationError("Facture non rattachee.", code="facture_non_rattachee")
        # Si l'IPN precede la reponse de creation, conserver seulement le lien
        # vers la tentative. Le token non signe de l'IPN n'est jamais adopte.
        statut = "completed" if annonce.type_event == "sale_complete" else "cancelled"
        evenement = EvenementIPNAbonnement.objects.filter(
            transaction=paiement, statut_annonce=statut, resultat="a_traiter",
        ).order_by("recu_le", "pk").first()
        if evenement is None:
            evenement = EvenementIPNAbonnement.objects.create(transaction=paiement, statut_annonce=statut)
        paiement.dernier_ipn_valide_le = timezone.now()
        paiement.save(update_fields=["dernier_ipn_valide_le", "modifie_le"])
    return evenement


def _code_filtre(code):
    return code if isinstance(code, str) and re.fullmatch(r"[a-z_]{1,50}", code) else "rapprochement_a_examiner"


def _terminer(evenement_id, resultat, code):
    with transaction.atomic():
        evenement = EvenementIPNAbonnement.objects.select_for_update().get(pk=evenement_id)
        if evenement.resultat in ("traite", "sans_effet"):
            return
        evenement.resultat = resultat
        evenement.code_diagnostic = _code_filtre(code)
        evenement.traite_le = None if resultat == "a_traiter" else timezone.now()
        evenement.save(update_fields=["resultat", "code_diagnostic", "traite_le"])


def traiter_evenement_paytech(*, evenement_id):
    """Traite une ligne, sans jamais croire statut_annonce comme preuve.

    Retourne un etat de traitement et des booleens, jamais de donnees PayTech.
    Une erreur d'attribution conserve le paiement confirme et le journal.
    """
    exiger_traitement_production()
    evenement = EvenementIPNAbonnement.objects.select_related("transaction").get(
        pk=evenement_id, transaction__prestataire="paytech", transaction__environnement="production",
    )
    if evenement.resultat in ("traite", "sans_effet"):
        return {"etat": "sans_effet", "confirmation": False, "attribution": False}
    paiement = evenement.transaction
    if not token_valide(paiement.reference_prestataire):
        _terminer(evenement.pk, "a_traiter", "attente_reference_locale")
        return {"etat": "differe", "confirmation": False, "attribution": False}
    if paiement.derniere_verification_le is not None and (timezone.now() - paiement.derniere_verification_le).total_seconds() < 60:
        return {"etat": "differe", "confirmation": False, "attribution": False}
    if paiement.statut == "payee" and getattr(settings, "PAYTECH_ATTRIBUTION_ENABLED", False) is not True:
        _terminer(evenement.pk, "a_traiter", "attribution_desactivee")
        return {"etat": "differe", "confirmation": False, "attribution": False}
    try:
        paiement, nouvelle_confirmation = verifier_paiement_abonnement_paytech(
            proprietaire_id=paiement.proprietaire_id, transaction_id=paiement.pk,
        )
    except (ErreurPayTech, ValidationError) as erreur:
        _terminer(evenement.pk, "a_verifier", getattr(erreur, "code", None))
        return {"etat": "a_verifier", "confirmation": False, "attribution": False}
    if paiement.statut != "payee":
        _terminer(evenement.pk, "a_traiter", "statut_distant_en_attente")
        return {"etat": "differe", "confirmation": False, "attribution": False}
    if getattr(settings, "PAYTECH_ATTRIBUTION_ENABLED", False) is not True:
        _terminer(evenement.pk, "a_traiter", "attribution_desactivee")
        return {"etat": "differe", "confirmation": nouvelle_confirmation, "attribution": False}
    try:
        periode, nouvelle_attribution = attribuer_periode_transaction_paytech(
            proprietaire_id=paiement.proprietaire_id, transaction_id=paiement.pk,
        )
    except (ValidationError, ImproperlyConfigured) as erreur:
        _terminer(evenement.pk, "a_verifier", getattr(erreur, "code", None) or "attribution_non_aboutie")
        return {"etat": "a_verifier", "confirmation": nouvelle_confirmation, "attribution": False}
    etat = "traite" if nouvelle_confirmation or nouvelle_attribution else "sans_effet"
    _terminer(evenement.pk, etat, "paiement_et_attribution_valides" if etat == "traite" else "deja_applique")
    return {"etat": etat, "confirmation": nouvelle_confirmation, "attribution": nouvelle_attribution}
