from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Proprietaire
from credit.views import PREUVE_CONNEXION

URL_SSO = "https://nafore.example/liaison/creditpro/connexion/"


class MaBoutiqueDepartTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=User.objects.create_user(username="boutique-depart"),
            nom="Proprietaire depart", email="depart@example.com",
            email_verifie_le=timezone.now(),
        )
        cls.autre = Proprietaire.objects.create(
            utilisateur=User.objects.create_user(username="autre-depart"),
            nom="Autre proprietaire", email="autre-depart@example.com",
            email_verifie_le=timezone.now(),
        )

    def connecter(self, proprietaire=None):
        proprietaire = proprietaire or self.proprietaire
        proprietaire.refresh_from_db()
        self.client.force_login(proprietaire.utilisateur)
        session = self.client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(proprietaire.utilisateur_id),
            "email": proprietaire.email,
            "email_verifie_le": proprietaire.email_verifie_le.isoformat(),
        }
        session.save()

    def reglage(self, url=URL_SSO):
        return override_settings(
            CREDITPRO_MA_BOUTIQUE_PREPARATION_ACTIVE=True,
            CREDITPRO_MA_BOUTIQUE_PROPRIETAIRE_ID=self.proprietaire.pk,
            CREDITPRO_MA_BOUTIQUE_SSO_URL=url,
        )

    def ouvrir(self):
        return self.client.get(reverse("ma_boutique:preparation"))

    def test_depart_redirige_vers_nafore(self):
        self.connecter()
        with self.reglage():
            reponse = self.ouvrir()
        self.assertEqual(reponse.status_code, 302)
        self.assertEqual(reponse["Location"], URL_SSO)
        self.assertEqual(reponse["Referrer-Policy"], "no-referrer")
        self.assertIn("no-store", reponse["Cache-Control"])

    def test_adresse_invalide_reste_en_preparation(self):
        self.connecter()
        invalides = [
            "http://nafore.example/liaison/creditpro/connexion/",
            "https://nafore.example/liaison/creditpro/connexion/?x=1",
            "https://nafore.example/autre/",
            "https://user:mdp@nafore.example/liaison/creditpro/connexion/",
            "",
            None,
        ]
        for url in invalides:
            with self.subTest(url=url):
                with self.reglage(url):
                    reponse = self.ouvrir()
                self.assertEqual(reponse.status_code, 503)
                self.assertNotIn("Location", reponse)

    def test_autre_proprietaire_refuse(self):
        self.connecter(self.autre)
        with self.reglage():
            self.assertEqual(self.ouvrir().status_code, 404)

    def test_anonyme_redirige_vers_connexion(self):
        with self.reglage():
            reponse = self.ouvrir()
        self.assertRedirects(reponse, reverse("credit:connexion"), fetch_redirect_response=False)

    def test_post_refuse(self):
        self.connecter()
        with self.reglage():
            reponse = self.client.post(reverse("ma_boutique:preparation"))
        self.assertEqual(reponse.status_code, 405)

    def test_libelle_du_bouton(self):
        self.connecter()
        with self.reglage():
            pret = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertContains(pret, 'data-ma-boutique="preparation"')
        self.assertNotContains(pret, "NAFORE DIAMA \u2014 pr\u00e9paration")
        with self.reglage(None):
            attente = self.client.get(reverse("credit:tableau_de_bord"))
        self.assertContains(attente, "NAFORE DIAMA \u2014 pr\u00e9paration")
