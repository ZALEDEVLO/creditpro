from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from credit.models import ParametresAbonnement


class Command(BaseCommand):
    help = (
        "Crée les paramètres initiaux des abonnements "
        "sans modifier une configuration déjà présente."
    )

    requires_migrations_checks = True

    def handle(self, *args, **options):
        try:
            with transaction.atomic():
                parametres, cree = (
                    ParametresAbonnement.objects.get_or_create(
                        pk=1,
                    )
                )

                parametres.full_clean()

        except ValidationError as erreur:
            raise CommandError(
                "Initialisation annulée : "
                + " ".join(erreur.messages)
            ) from erreur

        if cree:
            self.stdout.write(
                self.style.SUCCESS(
                    "Configuration des abonnements créée."
                )
            )
        else:
            self.stdout.write(
                "Configuration des abonnements déjà présente, "
                "conservée sans modification."
            )

        self.stdout.write(
            f"Essai activé : "
            f"{'oui' if parametres.essai_active else 'non'}"
        )

        self.stdout.write(
            f"Durée de l'essai : "
            f"{parametres.duree_essai_jours} jour(s)"
        )

        self.stdout.write(
            f"Règle d'expiration : "
            f"{parametres.get_regle_expiration_display()}"
        )

        self.stdout.write(
            f"Grâce effective : "
            f"{parametres.duree_grace_effective_jours} jour(s)"
        )

        self.stdout.write(
            f"Seuil d'échéance proche : "
            f"{parametres.seuil_expiration_jours} jour(s)"
        )

        self.stdout.write(
            self.style.SUCCESS(
                "Initialisation terminée. "
                "Aucune offre ni aucun abonnement n'a été modifié."
            )
        )