"""Preparation locale des transactions d'abonnement.

Aucun appel reseau et aucune attribution de periode.
Les fonctions publiques exigent un proprietaire identifie par le serveur.
La selection PayTech reste explicite pendant la transition.
"""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .abonnement_services import _verifier_date
from .paydunya_configuration import environnement_configure
from .commande_abonnement_services import (
    _commande_pour_transaction_verrouillee,
    _creer_tentative_commande_verrouillee,
)
from .models import (
    CommandeAbonnement,
    Abonnement, EnvironnementPaiementAbonnement,
    MoyenPaiementAbonnement, OffreAbonnement, ParametresAbonnement,
    PrestatairePaiementAbonnement,
    Proprietaire, StatutTransactionAbonnement, TransactionAbonnement,
    TypeOffreAbonnement,
)

_ENVIRONNEMENT_PAR_DEFAUT = object()


def _verifier_prestataire(prestataire):
    if prestataire not in PrestatairePaiementAbonnement.values:
        raise ValidationError(
            "Ce prestataire de paiement n'est pas reconnu.",
            code="prestataire_invalide",
        )
    return prestataire


def _environnement_pour_prestataire(prestataire):
    _verifier_prestataire(prestataire)
    if prestataire == PrestatairePaiementAbonnement.PAYDUNYA:
        # Compatibilite transitoire avec les appelants historiques.
        return environnement_configure()
    valeur = getattr(settings, "PAYTECH_ENV", "test")
    if valeur == "test":
        return EnvironnementPaiementAbonnement.TEST
    if valeur == "prod":
        return EnvironnementPaiementAbonnement.PRODUCTION
    raise ImproperlyConfigured("PAYTECH_ENV doit valoir 'test' ou 'prod'.")


def _exiger_mode_test(
    environnement=_ENVIRONNEMENT_PAR_DEFAUT,
    *,
    prestataire=PrestatairePaiementAbonnement.PAYDUNYA,
):
    # Nom historique conserve ; aucun None explicite n'est accepte.
    attendu = _environnement_pour_prestataire(prestataire)
    if environnement is _ENVIRONNEMENT_PAR_DEFAUT:
        environnement = attendu
    if environnement != attendu:
        raise ImproperlyConfigured(
            "L'environnement de la transaction ne correspond pas au deploiement."
        )


def _verifier_prestataire_tentative(paiement, prestataire):
    if paiement.prestataire != prestataire:
        raise ValidationError(
            "Une tentative d'un autre prestataire existe pour cet achat. "
            "Elle est conservee ; un changement de prestataire exige "
            "un traitement explicite apres verification de l'historique.",
            code="prestataire_transaction_incompatible",
        )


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
def preparer_transaction_abonnement(
    *,
    proprietaire_id,
    offre_code,
    environnement=_ENVIRONNEMENT_PAR_DEFAUT,
    maintenant=None,
    prestataire=PrestatairePaiementAbonnement.PAYDUNYA,
):
    """Retourne (transaction_locale, creee), sans reseau.

    Le defaut historique evite de faire basculer implicitement les vues
    encore couplees a PayDunya. Les appelants PayTech doivent fournir
    prestataire="paytech". Une tentative d'un autre prestataire n'est
    jamais renommee, relancee ou remplacee par cette fonction.
    """
    _verifier_prestataire(prestataire)
    if environnement is _ENVIRONNEMENT_PAR_DEFAUT:
        environnement = _environnement_pour_prestataire(prestataire)
    _exiger_mode_test(environnement, prestataire=prestataire)
    if not isinstance(offre_code, str) or not offre_code.strip() or len(offre_code) > 50:
        raise ValidationError(
            "Le code de l'offre est invalide.", code="offre_invalide",
        )
    offre_code = offre_code.strip()
    maintenant = _verifier_date(
        timezone.now() if maintenant is None else maintenant,
    )
    proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
    try:
        parametres = ParametresAbonnement.objects.select_for_update().get(pk=1)
    except ParametresAbonnement.DoesNotExist:
        raise ValidationError(
            "Les parametres des abonnements ne sont pas initialises."
        ) from None
    parametres.full_clean()
    try:
        offre = OffreAbonnement.objects.select_for_update().get(
            code=offre_code, active=True,
            type_offre__in=[TypeOffreAbonnement.MENSUELLE,
                            TypeOffreAbonnement.ANNUELLE],
        )
    except OffreAbonnement.DoesNotExist:
        raise ValidationError(
            "Cette offre payante est indisponible.", code="offre_indisponible",
        ) from None
    offre.full_clean()
    _determiner_debut_propose(
        proprietaire, maintenant=maintenant, parametres=parametres,
    )

    preparation_conditions_differentes = (
        TransactionAbonnement.objects.select_for_update().filter(
            proprietaire=proprietaire, environnement=environnement,
            prestataire=prestataire,
            offre=offre, statut=StatutTransactionAbonnement.PREPAREE,
        ).exclude(
            nom_offre_applique=offre.nom,
            type_offre_applique=offre.type_offre,
            montant=offre.prix, devise="XOF",
        ).exists()
    )
    if preparation_conditions_differentes:
        raise ValidationError(
            "Les conditions de l'offre ont change. La preparation existante est conservee ; "
            "un choix explicite est necessaire avant un nouvel achat.",
            code="conditions_offre_modifiees",
        )

    # La commande represente l'achat, pas son prestataire.
    # Ne pas masquer son historique en filtrant les tentatives par prestataire.
    commande = CommandeAbonnement.objects.select_for_update().filter(
        proprietaire=proprietaire, environnement=environnement,
        offre=offre, nom_offre_applique=offre.nom,
        type_offre_applique=offre.type_offre, montant=offre.prix,
        devise="XOF", abonnement__isnull=True,
    ).order_by("-cree_le", "-pk").first()
    if commande is not None:
        existante = TransactionAbonnement.objects.select_for_update().filter(
            commande=commande,
        ).order_by("-cree_le", "-pk").first()
        if existante is not None:
            _verifier_prestataire_tentative(existante, prestataire)
            return existante, False
        return _creer_tentative_commande_verrouillee(
            commande, proprietaire, prestataire=prestataire,
        ), True

    ancienne = TransactionAbonnement.objects.select_for_update().filter(
        proprietaire=proprietaire, environnement=environnement,
        commande__isnull=True, offre=offre,
        nom_offre_applique=offre.nom, type_offre_applique=offre.type_offre,
        montant=offre.prix, devise="XOF", abonnement__isnull=True,
    ).filter(
        Q(statut__in=[StatutTransactionAbonnement.PREPAREE,
                      StatutTransactionAbonnement.CREATION_EN_COURS,
                      StatutTransactionAbonnement.EN_ATTENTE])
        | Q(a_verifier=True) | Q(creation_resultat_incertain=True)
        | Q(statut=StatutTransactionAbonnement.PAYEE)
    ).order_by("-cree_le", "-pk").first()
    if ancienne is not None:
        _verifier_prestataire_tentative(ancienne, prestataire)
        _commande_pour_transaction_verrouillee(ancienne)
        return ancienne, False

    commande = CommandeAbonnement(
        proprietaire=proprietaire, offre=offre,
        nom_offre_applique=offre.nom, type_offre_applique=offre.type_offre,
        montant=offre.prix, devise="XOF", environnement=environnement,
    )
    commande.full_clean()
    commande.save(force_insert=True)
    return _creer_tentative_commande_verrouillee(
        commande, proprietaire, prestataire=prestataire,
    ), True


@transaction.atomic
def choisir_moyen_paiement_abonnement(
    *,
    proprietaire_id,
    transaction_id,
    moyen_paiement,
    prestataire=PrestatairePaiementAbonnement.PAYDUNYA,
):
    """Choix local facultatif ; aucun appel au prestataire.

    Ne prouve pas le moyen effectivement utilise au checkout.
    Un appelant historique ne peut pas modifier une tentative PayTech.
    """
    _verifier_prestataire(prestataire)
    _exiger_mode_test(prestataire=prestataire)
    proprietaire = _verrouiller_proprietaire_autorise(proprietaire_id)
    try:
        paiement = TransactionAbonnement.objects.select_for_update().get(
            pk=transaction_id, proprietaire=proprietaire,
            environnement=_environnement_pour_prestataire(prestataire),
            prestataire=prestataire,
        )
    except TransactionAbonnement.DoesNotExist:
        raise ValidationError(
            "Cette transaction est introuvable.", code="transaction_introuvable",
        ) from None
    if (
        paiement.statut != StatutTransactionAbonnement.PREPAREE
        or paiement.reference_prestataire is not None
        or paiement.creation_resultat_incertain or paiement.a_verifier
        or paiement.facture_creee_le is not None or paiement.url_paiement
        or paiement.paiement_confirme_le is not None or paiement.abonnement_id is not None
    ):
        raise ValidationError("Le choix du moyen de paiement n'est plus modifiable.")
    if not isinstance(moyen_paiement, str) or moyen_paiement not in {
        "", MoyenPaiementAbonnement.WAVE, MoyenPaiementAbonnement.ORANGE_MONEY,
    }:
        raise ValidationError("Ce moyen de paiement n'est pas reconnu.")
    paiement.moyen_paiement = moyen_paiement
    paiement.full_clean()
    paiement.save(update_fields=["moyen_paiement", "modifie_le"])
    return paiement
