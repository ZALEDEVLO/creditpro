"""Verification serveur des factures test/live, sans attribution de periode.

L'appelant doit controler l'acces au proprietaire. Pour une future IPN,
les identifiants devront etre retrouves depuis une transaction connue,
pas acceptes comme une autorisation fournie par l'emetteur.
"""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    NotificationAbonnement, Proprietaire, StatutTransactionAbonnement,
    TypeNotificationAbonnement,
)
from .paydunya_services import ErreurPayDunya, _configuration, consulter_facture as consulter_facture_sandbox
from .paydunya_configuration import mode_configure, environnement_configure, exiger_sandbox
from .paydunya_protocol import token_valide, liens_facture
from .paydunya_lancement_services import (
    _exiger_execution_hors_transaction, _transaction_verrouillee,
)


PREFIXE_VERIFICATION = "Verification PayDunya : "


def _notification(paiement, type_notification):
    NotificationAbonnement.objects.get_or_create(
        transaction=paiement, type_notification=type_notification,
    )


def _verrouiller(proprietaire_id, transaction_id):
    try:
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
    except Proprietaire.DoesNotExist:
        raise ValidationError("Ce proprietaire est introuvable.") from None
    return _transaction_verrouillee(proprietaire, transaction_id)


def _marquer_anomalie(paiement, code):
    paiement.a_verifier = True
    paiement.motif_verification = PREFIXE_VERIFICATION + code
    paiement.save(update_fields=["a_verifier",
                  "motif_verification", "modifie_le"])
    _notification(paiement, TypeNotificationAbonnement.VERIFICATION_REQUISE)


def _verifier_correspondance(resultat, paiement, token_attendu):
    if not isinstance(resultat, dict):
        return "structure_verification_invalide"
    if paiement.reference_prestataire != token_attendu:
        return "reference_locale_modifiee"
    if resultat.get("mode") != mode_configure() or paiement.environnement != environnement_configure():
        return "mode_non_correspondant"
    if resultat.get("token") != token_attendu:
        return "token_non_correspondant"
    if resultat.get("transaction_id") != str(paiement.pk):
        return "transaction_non_correspondante"
    montant = resultat.get("montant")
    if (
        not isinstance(montant, Decimal) or not montant.is_finite()
        or montant != paiement.montant or paiement.devise != "XOF"
    ):
        return "montant_non_correspondant"
    statut = resultat.get("statut")
    if not isinstance(statut, str) or statut not in {"pending", "completed", "cancelled", "failed"}:
        return "statut_non_reconnu"
    if resultat.get("response_code") != "00":
        return "code_verification_non_accepte"
    return None


def verifier_paiement_abonnement(*, proprietaire_id, transaction_id):
    """Retourne (transaction_locale, paiement_nouvellement_confirme).

    Ne cree ni facture ni periode. Ne deduit jamais un paiement d'un
    parametre navigateur ou de la seule reception d'une notification.
    Une erreur conserve les confirmations deja enregistrees.
    """
    _exiger_execution_hors_transaction()
    _configuration()
    with transaction.atomic(durable=True):
        paiement = _verrouiller(proprietaire_id, transaction_id)
        token = paiement.reference_prestataire
        import re
        if not token_valide(token, mode_configure()):
            raise ValidationError(
                "Aucun token de facture sandbox exploitable n'est enregistre.")
        if paiement.statut == StatutTransactionAbonnement.PREPAREE:
            raise ValidationError(
                "Cette transaction n'a pas encore ete lancee.")
        paiement.derniere_verification_le = timezone.now()
        paiement.save(update_fields=["derniere_verification_le", "modifie_le"])

    try:
        resultat = consulter_facture_sandbox(token=token)
    except ErreurPayDunya:
        with transaction.atomic(durable=True):
            paiement = _verrouiller(proprietaire_id, transaction_id)
            _marquer_anomalie(paiement, "consultation_non_aboutie")
        raise

    erreur = None
    nouvellement_confirme = False
    with transaction.atomic(durable=True):
        paiement = _verrouiller(proprietaire_id, transaction_id)
        code_anomalie = _verifier_correspondance(resultat, paiement, token)
        if code_anomalie:
            _marquer_anomalie(paiement, code_anomalie)
            erreur = ErreurPayDunya(code_anomalie)
        elif paiement.statut == StatutTransactionAbonnement.PAYEE and resultat["statut"] != "completed":
            _marquer_anomalie(paiement, "regression_apres_confirmation")
            erreur = ErreurPayDunya("regression_apres_confirmation")
        else:
            statut = resultat["statut"]
            # Une observation pending ancienne ne doit pas effacer un etat final.
            if (
                statut == "pending"
                and paiement.statut in (StatutTransactionAbonnement.ECHOUEE, StatutTransactionAbonnement.ANNULEE)
            ):
                _marquer_anomalie(paiement, "regression_apres_etat_final")
                erreur = ErreurPayDunya("regression_apres_etat_final")
            else:
                paiement.statut_prestataire = statut
                paiement.montant_verifie = resultat["montant"]
                paiement.dernier_code_prestataire = "00"
                paiement.derniere_verification_reussie_le = timezone.now()
                paiement.creation_resultat_incertain = False
                # Ne pas effacer une alerte d'attribution ou une alerte manuelle.
                if paiement.motif_verification.startswith((
                    PREFIXE_VERIFICATION, "Creation PayDunya a examiner : ",
                )):
                    paiement.a_verifier = False
                    paiement.motif_verification = ""
                if statut == "completed":
                    nouvellement_confirme = paiement.statut != StatutTransactionAbonnement.PAYEE
                    paiement.statut = StatutTransactionAbonnement.PAYEE
                    if paiement.paiement_confirme_le is None:
                        paiement.paiement_confirme_le = timezone.now()
                    recu = resultat.get("url_recu")
                    recus_autorises = liens_facture(token, mode_configure(), recu=True)
                    if isinstance(recu, str) and recu in recus_autorises:
                        paiement.url_recu = recu
                elif statut == "pending":
                    paiement.statut = StatutTransactionAbonnement.EN_ATTENTE
                elif statut == "failed":
                    paiement.statut = StatutTransactionAbonnement.ECHOUEE
                else:
                    paiement.statut = StatutTransactionAbonnement.ANNULEE
                paiement.full_clean()
                paiement.save(update_fields=[
                    "statut_prestataire", "montant_verifie", "dernier_code_prestataire",
                    "derniere_verification_reussie_le", "creation_resultat_incertain",
                    "a_verifier", "motif_verification", "statut", "paiement_confirme_le",
                    "url_recu", "modifie_le",
                ])
                notifications = {
                    "completed": TypeNotificationAbonnement.PAIEMENT_CONFIRME,
                    "failed": TypeNotificationAbonnement.PAIEMENT_ECHOUE,
                    "cancelled": TypeNotificationAbonnement.PAIEMENT_ANNULE,
                }
                if statut in notifications:
                    _notification(paiement, notifications[statut])
                if statut == "completed" and paiement.url_recu:
                    _notification(
                        paiement, TypeNotificationAbonnement.RECU_DISPONIBLE)
    # Lever apres la validation du bloc pour conserver le diagnostic.
    if erreur is not None:
        raise erreur
    return paiement, nouvellement_confirme


def verifier_paiement_abonnement_test(**kwargs):
    exiger_sandbox()
    return verifier_paiement_abonnement(**kwargs)
