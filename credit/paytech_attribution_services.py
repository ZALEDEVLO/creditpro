"""Attribution PayTech limitee au diagnostic SQLite isole.

Aucun reseau. Pas de branche production dans ce lot. Abonnement n'ayant
pas d'environnement, ne jamais enlever la garde pour contourner un refus.
L'appelant controle l'identite ; les preuves proviennent du service serveur.
"""
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import connection, transaction
from django.utils import timezone

from .abonnement_services import calculer_dates_abonnement
from .models import (
    Abonnement, CommandeAbonnement, NotificationAbonnement, ParametresAbonnement,
    Proprietaire, TransactionAbonnement, TypeNotificationAbonnement,
)
from .paytech_services import token_valide
from .transaction_abonnement_services import (
    _determiner_debut_propose, _verrouiller_proprietaire_autorise,
)

PREFIXE_ATTRIBUTION = "Attribution PayTech : "
CHAMPS_COMMANDE = (
    "proprietaire_id", "offre_id", "nom_offre_applique",
    "type_offre_applique", "montant", "devise", "environnement",
)


def _exiger_diagnostic_isole():
    base = Path(settings.BASE_DIR).resolve()
    nom = connection.settings_dict.get("NAME", "")
    chemin = Path(nom) if isinstance(nom, (str, Path)) and nom else None
    if (
        getattr(settings, "PAYTECH_DIAGNOSTIC_ATTRIBUTION_ENABLED", False) is not True
        or getattr(settings, "PAYTECH_ENV", None) != "test"
        or getattr(settings, "PAYTECH_PRODUCTION_CONFIRMED", False) is not False
        or getattr(settings, "PAYTECH_ENABLED", False) is not False
        or getattr(settings, "PAYDUNYA_ENABLED", False) is not False
        or settings.DEBUG is not False
        or settings.ROOT_URLCONF != "config.urls_paytech_diagnostic"
        or connection.vendor != "sqlite"
        or connection.settings_dict.get("ENGINE") != "django.db.backends.sqlite3"
        or chemin is None or chemin.is_symlink()
        or chemin.resolve() != base / "db_paytech_diagnostic.sqlite3"
    ):
        raise ImproperlyConfigured("Attribution autorisee exclusivement dans le diagnostic SQLite isole et explicitement active.")


def _preuves(paiement):
    if (
        paiement.prestataire != "paytech" or paiement.environnement != "test"
        or paiement.statut != "payee" or paiement.paiement_confirme_le is None
        or paiement.statut_prestataire != "completed"
        or paiement.derniere_verification_reussie_le is None
        or paiement.dernier_code_prestataire != "1"
        or paiement.montant_verifie != paiement.montant
        or paiement.devise != "XOF" or paiement.creation_resultat_incertain
        or not token_valide(paiement.reference_prestataire)
    ):
        raise ValidationError("Preuves serveur PayTech incompletes.", code="preuves_paytech_incompletes")
    if paiement.a_verifier and not paiement.motif_verification.startswith(PREFIXE_ATTRIBUTION):
        raise ValidationError("Une anomalie distincte doit etre examinee.", code="paiement_a_verifier")


def _notifier(paiement, type_notification):
    NotificationAbonnement.objects.get_or_create(
        transaction=paiement, type_notification=type_notification,
    )


def _commande_verrouillee(paiement):
    if paiement.commande_id is None:
        return None
    commande = CommandeAbonnement.objects.select_for_update().get(pk=paiement.commande_id)
    if any(getattr(commande, nom) != getattr(paiement, nom) for nom in CHAMPS_COMMANDE):
        raise ValidationError("Conditions de commande non correspondantes.", code="commande_non_correspondante")
    commande.full_clean()
    return commande


def _lever_alerte(paiement, erreur):
    paiement.refresh_from_db()
    if paiement.statut != "payee":
        return
    paiement.a_verifier = True
    if not paiement.motif_verification or paiement.motif_verification.startswith(PREFIXE_ATTRIBUTION):
        code = getattr(erreur, "code", None) or "validation_bloquante"
        paiement.motif_verification = PREFIXE_ATTRIBUTION + code
    paiement.save(update_fields=["a_verifier", "motif_verification", "modifie_le"])
    _notifier(paiement, TypeNotificationAbonnement.VERIFICATION_REQUISE)


def attribuer_periode_paytech_diagnostic(*, proprietaire_id, transaction_id):
    """Retourne (periode, creee). Aucun appel API et aucune attribution live.

    Proprietaire puis tentative et commande sont verrouilles. Le savepoint
    annule toute periode partielle ; une erreur conserve le paiement confirme.
    La repetition restitue la periode existante sans changer ses dates.
    """
    _exiger_diagnostic_isole()
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ImproperlyConfigured("Executer l'attribution hors d'une transaction appelante.")
    erreur = None
    resultat = None
    with transaction.atomic(durable=True):
        try:
            proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
            paiement = TransactionAbonnement.objects.select_for_update().get(
                pk=transaction_id, proprietaire=proprietaire,
                prestataire="paytech", environnement="test",
            )
        except (Proprietaire.DoesNotExist, TransactionAbonnement.DoesNotExist):
            raise ValidationError("Transaction PayTech de diagnostic introuvable.", code="transaction_introuvable") from None
        try:
            with transaction.atomic():
                _verrouiller_proprietaire_autorise(proprietaire_id)
                _preuves(paiement)
                paiement.full_clean()
                commande = _commande_verrouillee(paiement)
                if paiement.abonnement_id is not None:
                    periode = Abonnement.objects.select_for_update().get(pk=paiement.abonnement_id)
                    if paiement.attribution_effectuee_le is None:
                        raise ValidationError("Date d'attribution absente.", code="attribution_incoherente")
                    if commande is not None and commande.abonnement_id != periode.pk:
                        raise ValidationError("Liaison de commande incoherente.", code="liaison_commande_incoherente")
                    if paiement.motif_verification.startswith(PREFIXE_ATTRIBUTION):
                        paiement.a_verifier = False
                        paiement.motif_verification = ""
                        paiement.save(update_fields=["a_verifier", "motif_verification", "modifie_le"])
                    _notifier(paiement, TypeNotificationAbonnement.ABONNEMENT_ATTRIBUE)
                    resultat = (periode, False)
                else:
                    if commande is not None and commande.abonnement_id is not None:
                        raise ValidationError("Cette commande a deja une periode ; paiement supplementaire a examiner.", code="commande_deja_attribuee")
                    try:
                        parametres = ParametresAbonnement.objects.select_for_update().get(pk=1)
                    except ParametresAbonnement.DoesNotExist:
                        raise ValidationError("Parametres des abonnements absents.", code="parametres_absents") from None
                    parametres.full_clean()
                    maintenant = timezone.now()
                    debut = _determiner_debut_propose(proprietaire, maintenant=maintenant, parametres=parametres)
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
                    if commande is not None:
                        commande.abonnement = periode
                        commande.full_clean()
                        commande.save(update_fields=["abonnement"])
                    paiement.abonnement = periode
                    paiement.attribution_effectuee_le = maintenant
                    paiement.a_verifier = False
                    paiement.motif_verification = ""
                    paiement.full_clean()
                    paiement.save(update_fields=[
                        "abonnement", "attribution_effectuee_le", "a_verifier",
                        "motif_verification", "modifie_le",
                    ])
                    _notifier(paiement, TypeNotificationAbonnement.ABONNEMENT_ATTRIBUE)
                    resultat = (periode, True)
        except ValidationError as exc:
            _lever_alerte(paiement, exc)
            erreur = exc
    if erreur is not None:
        raise erreur
    return resultat
