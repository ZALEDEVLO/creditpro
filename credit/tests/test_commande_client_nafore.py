import os
from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from oauth2_provider.models import get_application_model

from credit.models import Proprietaire

SECRET = "s" * 48
RETOUR = "https://nafore.example/liaison/creditpro/retour/"


class CommandeClientNaforeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=User.objects.create_user(username="client-nafore"),
            nom="Proprietaire commande", email="commande@example.com",
            email_verifie_le=timezone.now(),
        )

    def reglages(self, **modifs):
        valeurs = dict(
            CREDITPRO_NAFORE_OIDC_ENABLED=True,
            CREDITPRO_NAFORE_OIDC_PROPRIETAIRE_ID=self.proprietaire.pk,
            CREDITPRO_NAFORE_OIDC_CLIENT_ID="nafore-test-client",
            CREDITPRO_NAFORE_OIDC_REDIRECT_URI=RETOUR,
            OAUTH2_PROVIDER={"OIDC_RSA_PRIVATE_KEY": "cle-factice-de-test", "ALLOWED_REDIRECT_URI_SCHEMES": ["https"]},
        )
        valeurs.update(modifs)
        return override_settings(**valeurs)

    def lancer(self, secret=SECRET, *args):
        sortie = StringIO()
        environnement = {"CREDITPRO_NAFORE_OIDC_CLIENT_SECRET": secret}
        with mock.patch.dict(os.environ, environnement):
            call_command("creer_client_nafore_oidc", *args, stdout=sortie)
        return sortie.getvalue()

    def test_desactive_refuse(self):
        with self.reglages(CREDITPRO_NAFORE_OIDC_ENABLED=False):
            with self.assertRaises(CommandError):
                self.lancer()
        self.assertEqual(get_application_model().objects.count(), 0)

    def test_secret_trop_court_ou_avec_espaces_refuse(self):
        with self.reglages():
            for secret in ("", "court", SECRET + " "):
                with self.subTest(secret=len(secret)):
                    with self.assertRaises(CommandError):
                        self.lancer(secret)
        self.assertEqual(get_application_model().objects.count(), 0)

    def test_creation_conforme_sans_afficher_le_secret(self):
        with self.reglages():
            sortie = self.lancer()
        application = get_application_model().objects.get()
        self.assertEqual(application.client_id, "nafore-test-client")
        self.assertEqual(application.redirect_uris, RETOUR)
        self.assertEqual(application.client_type, "confidential")
        self.assertEqual(application.authorization_grant_type, "authorization-code")
        self.assertEqual(application.algorithm, "RS256")
        self.assertFalse(application.skip_authorization)
        self.assertEqual(application.user_id, self.proprietaire.utilisateur_id)
        self.assertNotEqual(application.client_secret, SECRET)
        self.assertTrue(check_password(SECRET, application.client_secret))
        self.assertNotIn(SECRET, sortie)
        self.assertIn(str(self.proprietaire.utilisateur_id), sortie)

    def test_deuxieme_lancement_exige_mettre_a_jour(self):
        with self.reglages():
            self.lancer()
            with self.assertRaises(CommandError):
                self.lancer()
            self.lancer("t" * 48, "--mettre-a-jour")
        application = get_application_model().objects.get()
        self.assertTrue(check_password("t" * 48, application.client_secret))

    def test_autre_application_existante_refusee(self):
        Application = get_application_model()
        Application.objects.create(
            user=self.proprietaire.utilisateur, client_id="autre", client_secret="x" * 48,
            name="Autre", client_type="confidential",
            authorization_grant_type="authorization-code",
            redirect_uris="https://autre.example/retour/", algorithm="RS256",
        )
        with self.reglages():
            with self.assertRaises(CommandError):
                self.lancer()
        self.assertEqual(Application.objects.count(), 1)

    def test_proprietaire_inutilisable_refuse(self):
        Proprietaire.objects.filter(pk=self.proprietaire.pk).update(actif=False)
        with self.reglages():
            with self.assertRaises(CommandError):
                self.lancer()
        self.assertEqual(get_application_model().objects.count(), 0)

    def test_adresse_http_refusee(self):
        with self.reglages(CREDITPRO_NAFORE_OIDC_REDIRECT_URI="http://nafore.example/retour/"):
            with self.assertRaises(CommandError):
                self.lancer()
        self.assertEqual(get_application_model().objects.count(), 0)