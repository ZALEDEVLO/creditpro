import os

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

VARIABLE_SECRET = "CREDITPRO_NAFORE_OIDC_CLIENT_SECRET"


class Command(BaseCommand):
    help = (
        "Cree l'unique client OIDC de NAFORE DIAMA. Le secret est lu dans la variable "
        "d'environnement " + VARIABLE_SECRET + " et n'est jamais affiche."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--mettre-a-jour",
            action="store_true",
            help="Remplace le client existant (adresse de retour et secret).",
        )

    def handle(self, *args, **options):
        if getattr(settings, "CREDITPRO_NAFORE_OIDC_ENABLED", False) is not True:
            raise CommandError("Le SSO NAFORE n'est pas active (CREDITPRO_NAFORE_OIDC_ENABLED).")
        identifiant = getattr(settings, "CREDITPRO_NAFORE_OIDC_PROPRIETAIRE_ID", None)
        client_id = getattr(settings, "CREDITPRO_NAFORE_OIDC_CLIENT_ID", None)
        retour = getattr(settings, "CREDITPRO_NAFORE_OIDC_REDIRECT_URI", None)
        if type(identifiant) is not int or identifiant <= 0 or not client_id or not retour:
            raise CommandError("Reglages OIDC incomplets : proprietaire, client et adresse de retour.")
        secret = os.environ.get(VARIABLE_SECRET, "")
        if len(secret) < 40 or secret != secret.strip():
            raise CommandError(
                "Secret absent, trop court (40 caracteres minimum) ou avec des espaces : "
                + VARIABLE_SECRET
            )

        from oauth2_provider.models import get_application_model

        from credit.models import Proprietaire

        try:
            proprietaire = Proprietaire.objects.select_related("utilisateur").get(pk=identifiant)
        except Proprietaire.DoesNotExist:
            raise CommandError("Proprietaire associe introuvable.") from None
        utilisateur = proprietaire.utilisateur
        if not (
            proprietaire.actif
            and proprietaire.email_est_verifie
            and utilisateur.is_active
            and not utilisateur.is_staff
            and not utilisateur.is_superuser
        ):
            raise CommandError("Le proprietaire associe n'est pas utilisable pour le SSO.")

        Application = get_application_model()
        with transaction.atomic():
            if Application.objects.exclude(client_id=client_id).exists():
                raise CommandError("Une autre application OIDC existe deja. Aucune modification.")
            existante = Application.objects.select_for_update().filter(client_id=client_id).first()
            if existante is not None and not options["mettre_a_jour"]:
                raise CommandError("Le client existe deja. Utiliser --mettre-a-jour pour le remplacer.")
            application = existante or Application(client_id=client_id)
            application.user = utilisateur
            application.name = "NAFORE DIAMA"
            application.client_type = Application.CLIENT_CONFIDENTIAL
            application.authorization_grant_type = Application.GRANT_AUTHORIZATION_CODE
            application.redirect_uris = retour
            application.algorithm = Application.RS256_ALGORITHM
            application.skip_authorization = False
            application.client_secret = secret
            try:
                application.full_clean()
            except ValidationError as erreur:
                raise CommandError("Client invalide : " + "; ".join(erreur.messages)) from None
            application.save()

        self.stdout.write(
            "Client OIDC NAFORE " + ("mis a jour" if existante else "cree")
            + ". client_id : " + client_id
        )
        self.stdout.write("Valeur sub a reporter cote NAFORE (NAFORE_CREDITPRO_SSO_SUBJECT) : " + str(utilisateur.pk))