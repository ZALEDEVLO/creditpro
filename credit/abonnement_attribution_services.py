"""Attribution locale apres verification serveur d'un paiement test/live.

Ne jamais attribuer un paiement TEST sur une base de production : Abonnement
ne porte pas de champ d'environnement. Les periodes de test ouvrent donc
les droits ordinaires dans la base de developpement ou elles sont creees.
Aucun appel PayDunya n'est effectue par ce module.
"""
import re

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.utils import timezone

from .abonnement_services import calculer_dates_abonnement
from .paydunya_configuration import exiger_attribution, mode_configure, environnement_configure
from .paydunya_protocol import token_valide
from .models import (
    Abonnement, NotificationAbonnement, ParametresAbonnement, Proprietaire,
    StatutTransactionAbonnement, TypeNotificationAbonnement,
)
from .paydunya_lancement_services import _transaction_verrouillee
from .commande_abonnement_services import _commande_pour_transaction_verrouillee
from .transaction_abonnement_services import (
    _determiner_debut_propose, _verrouiller_proprietaire_autorise,
)


PREFIXE_ATTRIBUTION = "Attribution abonnement : "
PREFIXES_ATTRIBUTION = (PREFIXE_ATTRIBUTION, "Attribution sandbox : ")


def _exiger_attribution_test():
    if (
        not getattr(settings, "DEBUG", False)
        or getattr(settings, "PAYDUNYA_MODE", None) != "test"
        or not getattr(settings, "PAYDUNYA_ENABLED", False)
        or not getattr(settings, "PAYDUNYA_TEST_ATTRIBUTION_ENABLED", False)
    ):
        raise ImproperlyConfigured(
            "L'attribution sandbox exige DEBUG=True, le mode test, "
            "l'integration et l'attribution de test explicitement actives. "
            "Utiliser exclusivement une base de developpement isolee."
        )


def _verifier_preuves_locales(paiement):
    token = paiement.reference_prestataire
    if (
        paiement.statut != StatutTransactionAbonnement.PAYEE
        or paiement.paiement_confirme_le is None
        or paiement.statut_prestataire != "completed"
        or paiement.derniere_verification_reussie_le is None
        or paiement.dernier_code_prestataire != "00"
        or paiement.montant_verifie != paiement.montant
        or paiement.devise != "XOF"
        or paiement.creation_resultat_incertain
        or not isinstance(token, str) or len(token) > 255
        or not token_valide(token, mode_configure())
        or paiement.environnement != environnement_configure()
    ):
        raise ValidationError(
            "Les preuves locales de verification du paiement sont incompletes.",
            code="preuves_paiement_incompletes",
        )
    # Autoriser seulement la reprise d'une ancienne alerte d'attribution.
    if paiement.a_verifier and not paiement.motif_verification.startswith(PREFIXES_ATTRIBUTION):
        raise ValidationError(
            "Une anomalie de paiement doit etre resolue avant l'attribution.",
            code="paiement_a_verifier",
        )


def attribuer_periode_transaction(*, proprietaire_id, transaction_id):
    """Retourne (abonnement, cree).

    L'appelant doit verifier l'identite et l'autorisation de l'utilisateur.
    Une confirmation locale ne doit provenir que du service de verification.
    La repetition renvoie la periode liee sans modifier ses dates.
    """
    exiger_attribution()
    erreur = None
    resultat = None
    with transaction.atomic():
        try:
            proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
        except Proprietaire.DoesNotExist:
            raise ValidationError("Ce proprietaire est introuvable.") from None
        paiement = _transaction_verrouillee(proprietaire, transaction_id)
        try:
            # Le savepoint annule les ecritures partielles si une validation echoue.
            with transaction.atomic():
                _verrouiller_proprietaire_autorise(proprietaire_id)
                _verifier_preuves_locales(paiement)
                paiement.full_clean()
                commande = _commande_pour_transaction_verrouillee(paiement)
                if commande.abonnement_id is not None and commande.abonnement_id != paiement.abonnement_id:
                    raise ValidationError(
                        "Un autre paiement a deja finance cette commande. Traitement financier requis.",
                        code="paiement_supplementaire",
                    )
                if paiement.abonnement_id is not None:
                    periode = Abonnement.objects.select_for_update().get(pk=paiement.abonnement_id)
                    if paiement.attribution_effectuee_le is None:
                        raise ValidationError(
                            "La date d'attribution est absente.")
                    # full_clean de la transaction controle aussi la coherence
                    # du proprietaire, de l'offre et des conditions de la periode.
                    if commande.abonnement_id is None:
                        commande.abonnement = periode
                        commande.full_clean()
                        commande.save(update_fields=["abonnement"])
                    resultat = (periode, False)
                else:
                    try:
                        parametres = ParametresAbonnement.objects.select_for_update().get(pk=1)
                    except ParametresAbonnement.DoesNotExist:
                        raise ValidationError(
                            "Les parametres des abonnements sont absents.") from None
                    parametres.full_clean()
                    maintenant = timezone.now()
                    debut = _determiner_debut_propose(
                        proprietaire, maintenant=maintenant, parametres=parametres,
                    )
                    echeance, fin_grace = calculer_dates_abonnement(
                        paiement.type_offre_applique, debut, parametres=parametres,
                    )
                    periode = Abonnement(
                        proprietaire=proprietaire, offre_id=paiement.offre_id,
                        nom_offre_applique=paiement.nom_offre_applique,
                        type_offre_applique=paiement.type_offre_applique,
                        prix_applique=paiement.montant,
                        debut_le=debut, echeance_le=echeance, fin_grace_le=fin_grace,
                    )
                    periode.full_clean()
                    periode.save(force_insert=True)
                    paiement.abonnement = periode
                    paiement.attribution_effectuee_le = maintenant
                    paiement.a_verifier = False
                    paiement.motif_verification = ""
                    paiement.full_clean()
                    paiement.save(update_fields=[
                        "abonnement", "attribution_effectuee_le", "a_verifier",
                        "motif_verification", "modifie_le",
                    ])
                    commande.abonnement = periode
                    commande.full_clean()
                    commande.save(update_fields=["abonnement"])
                    NotificationAbonnement.objects.get_or_create(
                        transaction=paiement,
                        type_notification=TypeNotificationAbonnement.ABONNEMENT_ATTRIBUE,
                    )
                    resultat = (periode, True)
        except ValidationError as exc:
            # Retrouver l'etat apres annulation du savepoint, sans perdre
            # une confirmation de paiement deja enregistree.
            paiement.refresh_from_db()
            if paiement.statut == StatutTransactionAbonnement.PAYEE:
                paiement.a_verifier = True
                # Ne pas remplacer une alerte preexistante d'une autre origine.
                if not paiement.motif_verification or paiement.motif_verification.startswith(PREFIXES_ATTRIBUTION):
                    code = getattr(exc, "code", None) or "validation_bloquante"
                    if code == "paiement_supplementaire":
                        paiement.motif_verification = (
                            "Paiement supplementaire : commande deja financee ; rapprochement financier requis"
                        )
                    else:
                        paiement.motif_verification = PREFIXE_ATTRIBUTION + code
                paiement.save(
                    update_fields=["a_verifier", "motif_verification", "modifie_le"])
                NotificationAbonnement.objects.get_or_create(
                    transaction=paiement,
                    type_notification=TypeNotificationAbonnement.VERIFICATION_REQUISE,
                )
            erreur = exc
    # Hors du bloc pour conserver l'alerte et l'etat paye.
    # Si l'appelant ajoute son propre atomic puis laisse remonter cette
    # exception, il annulera aussi ce diagnostic : preferer un appel autonome.
    if erreur is not None:
        raise erreur
    return resultat


def attribuer_periode_transaction_test(**kwargs):
    _exiger_attribution_test()
    return attribuer_periode_transaction(**kwargs)
