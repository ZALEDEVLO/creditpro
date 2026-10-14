from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from credit.models import OffreAbonnement, TypeOffreAbonnement


class Command(BaseCommand):
    help = (
        "Crée les offres initiales CréditPro "
        "sans modifier les offres déjà présentes."
    )

    requires_migrations_checks = True

    def handle(self, *args, **options):
        definitions = [
            {
                "code": "essai",
                "nom": "Essai gratuit",
                "type_offre": TypeOffreAbonnement.ESSAI,
                "prix": Decimal("0"),
                "description": (
                    "Essai gratuit sans paiement préalable. "
                    "La durée est définie dans les paramètres "
                    "des abonnements."
                ),
                "active": True,
            },
            {
                "code": "mensuelle",
                "nom": "Mensuelle",
                "type_offre": TypeOffreAbonnement.MENSUELLE,
                "prix": Decimal("3000"),
                "description": (
                    "Accès aux fonctionnalités CréditPro "
                    "pour un mois calendaire."
                ),
                "active": True,
            },
            {
                "code": "annuelle",
                "nom": "Annuelle",
                "type_offre": TypeOffreAbonnement.ANNUELLE,
                "prix": Decimal("30000"),
                "description": (
                    "Accès aux mêmes fonctionnalités "
                    "pour douze mois calendaires."
                ),
                "active": True,
            },
        ]

        resultats = []
        divergences = []

        try:
            with transaction.atomic():
                for definition in definitions:
                    valeurs = definition.copy()
                    code = valeurs.pop("code")

                    offre, creee = OffreAbonnement.objects.get_or_create(
                        code=code,
                        defaults=valeurs,
                    )

                    offre.full_clean()

                    resultats.append({
                        "offre": offre,
                        "creee": creee,
                    })

                    if not creee:
                        champs_differents = [
                            champ
                            for champ, valeur in valeurs.items()
                            if getattr(offre, champ) != valeur
                        ]

                        if champs_differents:
                            divergences.append({
                                "code": code,
                                "champs": champs_differents,
                            })

        except ValidationError as erreur:
            raise CommandError(
                "Initialisation annulée : "
                + " ".join(erreur.messages)
            ) from erreur

        for resultat in resultats:
            offre = resultat["offre"]

            prix = f"{offre.prix:,.0f}".replace(",", " ")

            if resultat["creee"]:
                message = (
                    f"Offre créée : {offre.nom} "
                    f"— {prix} FCFA — code : {offre.code}"
                )

                self.stdout.write(
                    self.style.SUCCESS(message)
                )
            else:
                message = (
                    f"Offre déjà présente, conservée : {offre.nom} "
                    f"— {prix} FCFA — code : {offre.code}"
                )

                self.stdout.write(message)

        for divergence in divergences:
            self.stdout.write(
                self.style.WARNING(
                    f"L'offre '{divergence['code']}' diffère "
                    "de la configuration initiale pour : "
                    + ", ".join(divergence["champs"])
                    + ". Aucune valeur existante n'a été remplacée."
                )
            )

        self.stdout.write(
            self.style.SUCCESS(
                "Initialisation terminée. "
                "Aucun abonnement n'a été attribué."
            )
        )