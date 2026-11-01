"""Accueil public : routage, acces et liens de compte."""

from django.test import SimpleTestCase, override_settings
from django.urls import resolve, reverse

from credit.public_views import accueil_public
from credit.views import tableau_de_bord


@override_settings(ALLOWED_HOSTS=["testserver"])
class AccueilPublicTests(SimpleTestCase):
    def test_racine_resout_accueil_public(self):
        self.assertEqual(
            reverse("credit:accueil_public"),
            "/",
        )
        self.assertEqual(
            resolve("/").func,
            accueil_public,
        )

    def test_tableau_de_bord_conserve_son_nom(self):
        self.assertEqual(
            reverse("credit:tableau_de_bord"),
            "/tableau-de-bord/",
        )
        self.assertEqual(
            resolve("/tableau-de-bord/").func,
            tableau_de_bord,
        )

    def test_accueil_accessible_sans_connexion(self):
        reponse = self.client.get(
            reverse("credit:accueil_public"),
        )

        self.assertEqual(reponse.status_code, 200)
        self.assertTemplateUsed(
            reponse,
            "credit/public/accueil.html",
        )
        self.assertContains(
            reponse,
            reverse("credit:connexion"),
        )
        self.assertContains(
            reponse,
            reverse("credit:inscription"),
        )

    def test_post_refuse(self):
        reponse = self.client.post(
            reverse("credit:accueil_public"),
        )

        self.assertEqual(reponse.status_code, 405)

    def test_head_accepte(self):
        reponse = self.client.head(
            reverse("credit:accueil_public"),
        )

        self.assertEqual(reponse.status_code, 200)
