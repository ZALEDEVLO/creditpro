"""Attribution PayTech de production, inactive par defaut et sans reseau.

Distincte du service de diagnostic. Ne jamais convertir une transaction TEST.
L'appelant verifie l'acces ; les preuves sont celles du service serveur.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .abonnement_services import calculer_dates_abonnement
from .models import (
    Abonnement, CommandeAbonnement, NotificationAbonnement, ParametresAbonnement,
    Proprietaire, TransactionAbonnement, TypeNotificationAbonnement,
)
from .paytech_configuration import environnement_api, headers_api
from .paytech_services import token_valide
from .transaction_abonnement_services import _determiner_debut_propose, _verrouiller_proprietaire_autorise

PREFIXE = "Attribution PayTech : "
CHAMPS_COMMANDE = (
    "proprietaire_id", "offre_id", "nom_offre_applique", "type_offre_applique",
    "montant", "devise", "environnement",
)


def exiger_attribution_production():
    if settings.DEBUG is not False or environnement_api() != "prod" or getattr(settings, "PAYTECH_ATTRIBUTION_ENABLED", False) is not True:
        raise ImproperlyConfigured("Attribution PayTech de production non activee.")
    headers_api()


def _notification(paiement, type_notification):
    NotificationAbonnement.objects.get_or_create(transaction=paiement, type_notification=type_notification)


def _preuves(paiement):
    if (
        paiement.prestataire != "paytech" or paiement.environnement != "production"
        or paiement.statut != "payee" or paiement.paiement_confirme_le is None
        or paiement.statut_prestataire != "completed"
        or paiement.derniere_verification_reussie_le is None
        or paiement.dernier_code_prestataire != "1"
        or paiement.montant_verifie != paiement.montant or paiement.devise != "XOF"
        or paiement.creation_resultat_incertain or not token_valide(paiement.reference_prestataire)
    ):
        raise ValidationError("Preuves PayTech de production incompletes.", code="preuves_paytech_incompletes")
    age = (timezone.now() - paiement.derniere_verification_reussie_le).total_seconds()
    # Politique locale : une attribution exige une verification de moins de 5 minutes.
    if age < -5 or age > 300:
        raise ValidationError("Une nouvelle verification serveur est necessaire.", code="verification_trop_ancienne")
    if paiement.a_verifier and not paiement.motif_verification.startswith(PREFIXE):
        raise ValidationError("Une autre anomalie doit etre resolue.", code="paiement_a_verifier")


def attribuer_periode_transaction_paytech(*, proprietaire_id, transaction_id):
    """Retourne (periode, creee). Production exclusivement ; aucun appel API."""
    exiger_attribution_production()
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured("Executer l'attribution hors d'une transaction appelante.")
    erreur = None
    resultat = None
    with transaction.atomic(durable=True):
        try:
            proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
            paiement = TransactionAbonnement.objects.select_for_update().get(
                pk=transaction_id, proprietaire=proprietaire,
                prestataire="paytech", environnement="production",
            )
        except (Proprietaire.DoesNotExist, TransactionAbonnement.DoesNotExist):
            raise ValidationError("Transaction PayTech de production introuvable.", code="transaction_introuvable") from None
        try:
            with transaction.atomic():
                _verrouiller_proprietaire_autorise(proprietaire_id)
                _preuves(paiement)
                paiement.full_clean()
                commande = None
                if paiement.commande_id is not None:
                    commande = CommandeAbonnement.objects.select_for_update().get(pk=paiement.commande_id)
                    if any(getattr(commande, nom) != getattr(paiement, nom) for nom in CHAMPS_COMMANDE):
                        raise ValidationError("Conditions de commande incoherentes.", code="commande_non_correspondante")
                    commande.full_clean()
                    paiement.commande = commande
                if paiement.abonnement_id is not None:
                    periode = Abonnement.objects.select_for_update().get(pk=paiement.abonnement_id)
                    if paiement.attribution_effectuee_le is None or (commande is not None and commande.abonnement_id != periode.pk):
                        raise ValidationError("Liaison d'attribution incoherente.", code="attribution_incoherente")
                    if paiement.motif_verification.startswith(PREFIXE):
                        paiement.a_verifier = False
                        paiement.motif_verification = ""
                        paiement.save(update_fields=["a_verifier", "motif_verification", "modifie_le"])
                    _notification(paiement, TypeNotificationAbonnement.ABONNEMENT_ATTRIBUE)
                    resultat = (periode, False)
                else:
                    if commande is not None:
                        autres = TransactionAbonnement.objects.filter(commande=commande).exclude(pk=paiement.pk)
                        if commande.abonnement_id is not None or autres.filter(abonnement__isnull=False).exists():
                            raise ValidationError("Commande deja servie ; paiement supplementaire a examiner.", code="commande_deja_attribuee")
                        premiere_payee = TransactionAbonnement.objects.filter(
                            commande=commande, statut="payee", paiement_confirme_le__isnull=False,
                        ).order_by("paiement_confirme_le", "cree_le", "pk").first()
                        if premiere_payee is not None and premiere_payee.pk != paiement.pk:
                            raise ValidationError("Un autre paiement de cet achat doit etre examine en premier.", code="autre_paiement_confirme")
                    try:
                        parametres = ParametresAbonnement.objects.select_for_update().get(pk=1)
                    except ParametresAbonnement.DoesNotExist:
                        raise ValidationError("Parametres absents.", code="parametres_absents") from None
                    parametres.full_clean()
                    maintenant = timezone.now()
                    debut = _determiner_debut_propose(proprietaire, maintenant=maintenant, parametres=parametres)
                    echeance, grace = calculer_dates_abonnement(paiement.type_offre_applique, debut, parametres=parametres)
                    periode = Abonnement(
                        proprietaire=proprietaire, offre_id=paiement.offre_id,
                        nom_offre_applique=paiement.nom_offre_applique,
                        type_offre_applique=paiement.type_offre_applique,
                        prix_applique=paiement.montant,
                        debut_le=debut, echeance_le=echeance, fin_grace_le=grace,
                    )
                    periode.full_clean()
                    periode.save(force_insert=True)
                    if commande is not None:
                        commande.abonnement = periode
                        commande.full_clean()
                        commande.save(update_fields=["abonnement"])
                    paiement.abonnement = periode
                    paiement.attribution_effectuee_le = maintenant
                    paiement.a_verifier = False
                    paiement.motif_verification = ""
                    paiement.full_clean()
                    paiement.save(update_fields=["abonnement", "attribution_effectuee_le", "a_verifier", "motif_verification", "modifie_le"])
                    _notification(paiement, TypeNotificationAbonnement.ABONNEMENT_ATTRIBUE)
                    resultat = (periode, True)
        except ValidationError as exc:
            paiement.refresh_from_db()
            if paiement.statut == "payee":
                paiement.a_verifier = True
                if not paiement.motif_verification or paiement.motif_verification.startswith(PREFIXE):
                    paiement.motif_verification = PREFIXE + (getattr(exc, "code", None) or "validation_bloquante")
                paiement.save(update_fields=["a_verifier", "motif_verification", "modifie_le"])
                _notification(paiement, TypeNotificationAbonnement.VERIFICATION_REQUISE)
            erreur = exc
    if erreur is not None:
        raise erreur
    return resultat
