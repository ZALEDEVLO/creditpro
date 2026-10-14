from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from credit.models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    RegleExpirationAbonnement,
    TypeOffreAbonnement,
)


# ==================================================
# CONFIGURATION DE L'ESSAI POUR LES TESTS
# ==================================================
def preparer_configuration_essai():
    """Prépare la configuration et l'offre d'essai des tests.

    Ne crée aucun propriétaire ni aucune période d'abonnement.

    Réservé aux tests. Ne doit pas être utilisé par les vues
    ou les services de production.

    Les objets existants ne sont pas écrasés.
    """

    parametres, _ = ParametresAbonnement.objects.get_or_create(
        pk=1,
        defaults={
            "essai_active": True,
            "duree_essai_jours": 30,
            "regle_expiration": (
                RegleExpirationAbonnement.DELAI_GRACE
            ),
            "duree_grace_jours": 3,
            "seuil_expiration_jours": 7,
            "renouvellement_anticipe_autorise": True,
        },
    )

    offre, _ = OffreAbonnement.objects.get_or_create(
        code="essai",
        defaults={
            "nom": "Essai gratuit",
            "type_offre": TypeOffreAbonnement.ESSAI,
            "prix": Decimal("0"),
            "description": (
                "Offre d'essai utilisée par les tests "
                "d'inscription et de vérification email."
            ),
            "active": True,
        },
    )

    parametres.full_clean()
    offre.full_clean()

    if (
        offre.type_offre != TypeOffreAbonnement.ESSAI
        or offre.prix != Decimal("0")
    ):
        raise ValueError(
            "L'offre d'essai des tests doit être "
            "de type essai et gratuite."
        )

    return parametres, offre


# ==================================================
# PÉRIODES VALABLES POUR LES TESTS FINANCIERS
# ==================================================
def preparer_abonnements_mouvements(*proprietaires):
    """Prépare des propriétaires éligibles avec une période valable.

    Réservé aux données de départ des tests financiers.
    Ne doit pas être utilisé par les vues ou services de production.
    """

    maintenant = timezone.now()

    offre, _ = OffreAbonnement.objects.get_or_create(
        code="mensuelle",
        defaults={
            "nom": "Mensuelle",
            "type_offre": TypeOffreAbonnement.MENSUELLE,
            "prix": Decimal("3000"),
            "description": "Offre utilisée par les tests financiers.",
            "active": True,
        },
    )

    offre.full_clean()

    if offre.type_offre != TypeOffreAbonnement.MENSUELLE:
        raise ValueError(
            "L'offre mensuelle des tests doit être de type mensuel."
        )

    for proprietaire in proprietaires:
        champs_modifies = []

        if not proprietaire.email:
            proprietaire.email = (
                f"proprietaire-mouvements-{proprietaire.pk}"
                "@example.com"
            )
            champs_modifies.append("email")

        if proprietaire.email_verifie_le is None:
            proprietaire.email_verifie_le = (
                maintenant - timedelta(days=1)
            )
            champs_modifies.append("email_verifie_le")

        if champs_modifies:
            proprietaire.save(
                update_fields=champs_modifies,
            )

        abonnement = Abonnement(
            proprietaire=proprietaire,
            offre=offre,
            nom_offre_applique=offre.nom,
            type_offre_applique=offre.type_offre,
            prix_applique=offre.prix,
            debut_le=maintenant - timedelta(days=1),
            echeance_le=maintenant + timedelta(days=30),
            fin_grace_le=maintenant + timedelta(days=33),
        )

        abonnement.full_clean()
        abonnement.save()