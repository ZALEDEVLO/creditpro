from datetime import timedelta
import re

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Proprietaire
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireNavigationTests(TestCase):
    def setUp(self):
        self.utilisateur = get_user_model().objects.create_user(
            username="navigation_mon_espace",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire navigation",
            email="navigation-espace@example.com",
            email_verifie_le=timezone.now() - timedelta(days=1),
            actif=True,
        )

        self.client.force_login(self.utilisateur)

        session = self.client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": (
                self.proprietaire.email_verifie_le.isoformat()
            ),
        }
        session.save()

        self.routes = (
            "credit:proprietaire_accueil",
            "credit:proprietaire_profil",
            "credit:proprietaire_entreprise",
            "proprietaire_images:liste",
            "proprietaire_abonnement:detail",
            "proprietaire_securite:detail",
        )

    def _navigation(self, response):
        html = response.content.decode(response.charset)

        navigations = re.findall(
            r'<nav\b[^>]*aria-label="Rubriques de Mon espace"[^>]*>'
            r"(.*?)</nav>",
            html,
            flags=re.DOTALL,
        )

        self.assertEqual(len(navigations), 1)

        return navigations[0]

    def test_exactement_trois_onglets_sur_toutes_pages(self):
        attendus = [
            reverse("credit:proprietaire_accueil"),
            reverse("proprietaire_abonnement:detail"),
            reverse("proprietaire_securite:detail"),
        ]

        for route in self.routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))

                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(
                    response,
                    "credit/proprietaire/navigation.html",
                )

                navigation = self._navigation(response)

                self.assertEqual(
                    re.findall(r'href="([^"]+)"', navigation),
                    attendus,
                )

                for libelle in (
                    "Profil et entreprise",
                    "Abonnement",
                    "Sécurité",
                ):
                    self.assertIn(libelle, navigation)

                for ancien_libelle in (
                    "Vue d’ensemble",
                    "Mon profil",
                    "Mon entreprise",
                    "Photo et logo",
                ):
                    self.assertNotIn(
                        ancien_libelle,
                        navigation,
                    )

    def test_onglet_selectionne_selon_page(self):
        for route in self.routes:
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                navigation = self._navigation(response)

                liens = re.findall(
                    r"<a\b([^>]*)>(.*?)</a>",
                    navigation,
                    flags=re.DOTALL,
                )

                selectionnes = [
                    attributs
                    for attributs, _ in liens
                    if 'aria-current="page"' in attributs
                ]

                self.assertEqual(len(selectionnes), 1)

                if route.startswith("proprietaire_abonnement:"):
                    attendu = reverse(
                        "proprietaire_abonnement:detail",
                    )
                elif route.startswith("proprietaire_securite:"):
                    attendu = reverse(
                        "proprietaire_securite:detail",
                    )
                else:
                    attendu = reverse(
                        "credit:proprietaire_accueil",
                    )

                self.assertIn(
                    f'href="{attendu}"',
                    selectionnes[0],
                )

    def test_securite_consultable_sans_abonnement_sans_mutation(self):
        avant = list(
            Proprietaire.objects.order_by("pk").values()
        )

        response = self.client.get(
            reverse("proprietaire_securite:detail"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.proprietaire.email)
        self.assertContains(response, self.utilisateur.username)
        self.assertNotContains(response, self.utilisateur.password)

        self.assertEqual(
            list(Proprietaire.objects.order_by("pk").values()),
            avant,
        )

    def test_securite_refuse_absence_preuve(self):
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        response = self.client.get(
            reverse("proprietaire_securite:detail"),
        )

        self.assertEqual(response.status_code, 403)

    def test_securite_anonyme_redirige_connexion(self):
        self.client.logout()

        url = reverse("proprietaire_securite:detail")
        response = self.client.get(url)

        self.assertRedirects(
            response,
            f"{reverse('credit:connexion')}?next={url}",
            fetch_redirect_response=False,
        )

    def test_securite_refuse_methodes_modification(self):
        avant = list(
            Proprietaire.objects.order_by("pk").values()
        )

        url = reverse("proprietaire_securite:detail")

        for methode in ("post", "put", "patch", "delete"):
            with self.subTest(methode=methode):
                response = getattr(self.client, methode)(
                    url,
                    {"email": "autre@example.com"},
                )
                self.assertEqual(response.status_code, 405)

        self.assertEqual(
            list(Proprietaire.objects.order_by("pk").values()),
            avant,
        )

    def test_securite_ignore_identifiant_etranger(self):
        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_navigation_mon_espace",
            password=None,
        )

        autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire confidentiel",
            email="autre-confidentiel@example.com",
            email_verifie_le=timezone.now() - timedelta(days=1),
            actif=True,
        )

        response = self.client.get(
            reverse("proprietaire_securite:detail"),
            {"proprietaire_id": autre.pk},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.proprietaire.email)
        self.assertNotContains(response, autre.email)
        self.assertNotContains(response, autre_utilisateur.username)