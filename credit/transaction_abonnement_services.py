"""Preparation locale des transactions d'abonnement test/live.

Aucun appel PayDunya et aucune attribution de periode.
Les fonctions publiques exigent un proprietaire identifie par le serveur.
"""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .abonnement_services import _verifier_date
from .paydunya_configuration import environnement_configure
from .models import (
    Abonnement, EnvironnementPaiementAbonnement,
    MoyenPaiementAbonnement, OffreAbonnement, ParametresAbonnement,
    Proprietaire, StatutTransactionAbonnement, TransactionAbonnement,
    TypeOffreAbonnement,
)


_ENVIRONNEMENT_PAR_DEFAUT = object()


def _exiger_mode_test(environnement=_ENVIRONNEMENT_PAR_DEFAUT):
    # Nom historique conserve ; accepte le mode configure, jamais None explicite.
    attendu = environnement_configure()
    if environnement is _ENVIRONNEMENT_PAR_DEFAUT:
        environnement = attendu
    if environnement != attendu:
        raise ImproperlyConfigured(
            "L'environnement de la transaction ne correspond pas au deploiement.")


def _verrouiller_proprietaire_autorise(proprietaire_id):
    """A appeler dans atomic, apres controle d'acces de l'appelant."""
    try:
        proprietaire = Proprietaire.objects.select_for_update().get(pk=proprietaire_id)
    except Proprietaire.DoesNotExist:
        raise ValidationError(
            "Ce proprietaire n'existe pas.", code="proprietaire_introuvable",
        ) from None
    utilisateur = get_user_model().objects.select_for_update().get(
        pk=proprietaire.utilisateur_id,
    )
    if (
        not proprietaire.actif or not utilisateur.is_active
        or utilisateur.is_staff or utilisateur.is_superuser
        or not proprietaire.email_est_verifie
    ):
        raise ValidationError(
            "Ce compte proprietaire n'est pas autorise a effectuer cette operation.",
            code="proprietaire_non_autorise",
        )
    return proprietaire


def _determiner_debut_propose(proprietaire, *, maintenant, parametres):
    """Controle indicatif ; le debut definitif sera recalcule a l'attribution."""
    periodes = Abonnement.objects.filter(
        proprietaire=proprietaire, annule_le__isnull=True,
    )
    if periodes.filter(debut_le__gt=maintenant).exists():
        raise ValidationError(
            "Une periode future est deja attribuee.", code="periode_future_existante",
        )
    courantes = list(periodes.filter(
        debut_le__lte=maintenant, echeance_le__gt=maintenant,
    ).order_by("-debut_le", "-pk"))
    if len(courantes) > 1:
        raise ValidationError(
            "Plusieurs periodes sont en cours. Une verification est necessaire.",
            code="periodes_concurrentes",
        )
    if courantes:
        if not parametres.renouvellement_anticipe_autorise:
            raise ValidationError(
                "Le renouvellement avant echeance n'est pas autorise.",
                code="renouvellement_anticipe_interdit",
            )
        return courantes[0].echeance_le
    return maintenant


@transaction.atomic
def preparer_transaction_abonnement(*, proprietaire_id, offre_code,
                                    environnement=_ENVIRONNEMENT_PAR_DEFAUT, maintenant=None):
    """Retourne (transaction_locale, creee).

    Peut preparer localement avec PAYDUNYA_ENABLED=False : aucun reseau.
    Reutilise uniquement une preparation identique jamais lancee.
    Ne remplace pas silencieusement une transaction existante a examiner.
    """
    if environnement is _ENVIRONNEMENT_PAR_DEFAUT:
        environnement = environnement_configure()
    _exiger_mode_test(environnement)
    if not isinstance(offre_code, str) or not offre_code.strip() or len(offre_code) > 50:
        raise ValidationError(
            "Le code de l'offre est invalide.", code="offre_invalide")
    offre_code = offre_code.strip()
    maintenant = _verifier_date(
        timezone.now() if maintenant is None else maintenant)
    proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
    try:
        parametres = ParametresAbonnement.objects.select_for_update().get(pk=1)
    except ParametresAbonnement.DoesNotExist:
        raise ValidationError(
            "Les parametres des abonnements ne sont pas initialises.") from None
    parametres.full_clean()
    try:
        offre = OffreAbonnement.objects.select_for_update().get(
            code=offre_code, active=True,
            type_offre__in=[TypeOffreAbonnement.MENSUELLE,
                            TypeOffreAbonnement.ANNUELLE],
        )
    except OffreAbonnement.DoesNotExist:
        raise ValidationError(
            "Cette offre payante est indisponible.", code="offre_indisponible") from None
    offre.full_clean()
    _determiner_debut_propose(
        proprietaire, maintenant=maintenant, parametres=parametres)

    candidates = list(TransactionAbonnement.objects.select_for_update().filter(
        proprietaire=proprietaire, environnement=environnement,
    ).filter(
        Q(statut__in=[
            StatutTransactionAbonnement.PREPAREE,
            StatutTransactionAbonnement.CREATION_EN_COURS,
            StatutTransactionAbonnement.EN_ATTENTE,
        ])
        | Q(a_verifier=True)
        | Q(creation_resultat_incertain=True)
        | Q(statut=StatutTransactionAbonnement.PAYEE, abonnement__isnull=True)
    ).order_by("cree_le", "pk"))
    if candidates:
        if len(candidates) == 1:
            existante = candidates[0]
            reutilisable = (
                existante.statut == StatutTransactionAbonnement.PREPAREE
                and not existante.a_verifier
                and not existante.creation_resultat_incertain
                and existante.reference_prestataire is None
                and not existante.url_paiement
                and existante.facture_creee_le is None
                and existante.paiement_confirme_le is None
                and existante.abonnement_id is None
                and existante.offre_id == offre.pk
                and existante.nom_offre_applique == offre.nom
                and existante.type_offre_applique == offre.type_offre
                and existante.montant == offre.prix
                and existante.devise == "XOF"
                and existante.email_facturation == proprietaire.email
            )
            if reutilisable:
                return existante, False
        raise ValidationError(
            "Une transaction existe deja et doit etre reprise ou examinee avant une nouvelle preparation.",
            code="transaction_existante",
        )

    paiement = TransactionAbonnement(
        proprietaire=proprietaire, offre=offre,
        nom_offre_applique=offre.nom, type_offre_applique=offre.type_offre,
        montant=offre.prix, devise="XOF", environnement=environnement,
        statut=StatutTransactionAbonnement.PREPAREE,
        email_facturation=proprietaire.email, moyen_paiement="",
    )
    paiement.full_clean()
    paiement.save(force_insert=True)
    return paiement, True


@transaction.atomic
def choisir_moyen_paiement_abonnement(*, proprietaire_id, transaction_id, moyen_paiement):
    """Choix local facultatif ; n'impose pas un canal au checkout PayDunya.

    Ne prouve pas le moyen effectivement utilise. Aucune requete reseau.
    La future interface peut laisser ce champ vide et laisser le checkout choisir.
    """
    _exiger_mode_test()
    proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
    try:
        paiement = TransactionAbonnement.objects.select_for_update().get(
            pk=transaction_id, proprietaire=proprietaire,
            environnement=environnement_configure(),
        )
    except TransactionAbonnement.DoesNotExist:
        raise ValidationError(
            "Cette transaction est introuvable.", code="transaction_introuvable") from None
    if (
        paiement.statut != StatutTransactionAbonnement.PREPAREE
        or paiement.reference_prestataire is not None
        or paiement.creation_resultat_incertain or paiement.a_verifier
        or paiement.facture_creee_le is not None or paiement.url_paiement
        or paiement.paiement_confirme_le is not None or paiement.abonnement_id is not None
    ):
        raise ValidationError(
            "Le choix du moyen de paiement n'est plus modifiable.")
    if not isinstance(moyen_paiement, str) or moyen_paiement not in {
        "", MoyenPaiementAbonnement.WAVE, MoyenPaiementAbonnement.ORANGE_MONEY,
    }:
        raise ValidationError("Ce moyen de paiement n'est pas reconnu.")
    paiement.moyen_paiement = moyen_paiement
    paiement.full_clean()
    paiement.save(update_fields=["moyen_paiement", "modifie_le"])
    return paiement
