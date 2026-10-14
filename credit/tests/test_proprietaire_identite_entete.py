from datetime import timedelta
import re

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Abonnement, Proprietaire
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireIdentiteEnteteTests(TestCase):
    """Teste le HTML des identités dans l'en-tête partagé."""

    def setUp(self):
        self.maintenant = timezone.now()

        self.utilisateur = get_user_model().objects.create_user(
            username="identite_entete_test",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire en-tête",
            nom_activite="Entreprise en-tête",
            email="identite-entete@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        self.url = reverse(
            "credit:proprietaire_accueil",
        )

        self.url_photo = reverse(
            "proprietaire_images:afficher",
            kwargs={"type_image": "photo"},
        )

        self.url_logo = reverse(
            "proprietaire_images:afficher",
            kwargs={"type_image": "logo"},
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

    # --------------------------------------------------
    # Outils communs
    # --------------------------------------------------
    def _referencer_images(self, *, photo=False, logo=False):
        """Ajoute des références fictives pour tester le HTML."""

        # Aucun fichier n'est créé ou ouvert par ces tests.
        modifications = {}

        if photo:
            modifications["photo"] = (
                "tests-entete/photo-confidentielle.png"
            )

        if logo:
            modifications["logo"] = (
                "tests-entete/logo-confidentiel.png"
            )

        if modifications:
            Proprietaire.objects.filter(
                pk=self.proprietaire.pk,
            ).update(**modifications)

        self.proprietaire.refresh_from_db()

    def _entete(self, response):
        """Extrait uniquement l'en-tête global de la page."""

        html = response.content.decode(response.charset)

        entetes = re.findall(
            r'<header class="workspace-header">(.*?)</header>',
            html,
            flags=re.DOTALL,
        )

        self.assertEqual(len(entetes), 1)

        return entetes[0]

    def _etat_base(self):
        """Capture les données pour vérifier l'absence de mutation."""

        return {
            "proprietaires": list(
                Proprietaire.objects.order_by("pk").values()
            ),
            "abonnements": list(
                Abonnement.objects.order_by("pk").values()
            ),
        }

    # --------------------------------------------------
    # Remplacements et bouton Mon compte
    # --------------------------------------------------
    def test_sans_images_conserve_remplacements_et_mon_compte(self):
        avant = self._etat_base()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        entete = self._entete(response)

        self.assertIn(
            'class="owner-header-fallback"',
            entete,
        )
        self.assertIn(
            'class="company-header-fallback"',
            entete,
        )
        self.assertNotIn(
            f'src="{self.url_photo}"',
            entete,
        )
        self.assertNotIn(
            f'src="{self.url_logo}"',
            entete,
        )
        self.assertIn("Mon compte", entete)
        self.assertIn(
            '<use href="#layout-account"></use>',
            entete,
        )

        self.assertContains(
            response,
            "proprietaire_entete.css",
        )
        self.assertContains(
            response,
            "proprietaire_entete.js",
        )

        self.assertEqual(
            self._etat_base(),
            avant,
        )

    # --------------------------------------------------
    # Images protégées dans l'en-tête
    # --------------------------------------------------
    def test_photo_utilise_route_protegee_dans_entete(self):
        self._referencer_images(photo=True)

        avant = self._etat_base()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        entete = self._entete(response)

        self.assertIn(
            'class="owner-photo-image owner-header-image"',
            entete,
        )
        self.assertIn(
            f'src="{self.url_photo}"',
            entete,
        )
        self.assertNotIn(
            f'src="{self.url_logo}"',
            entete,
        )
        self.assertIn(
            'class="owner-header-fallback"',
            entete,
        )

        self.assertEqual(
            self._etat_base(),
            avant,
        )

    def test_logo_utilise_route_protegee_dans_entete(self):
        self._referencer_images(logo=True)

        avant = self._etat_base()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        entete = self._entete(response)

        self.assertIn(
            'class="company-logo-image owner-header-image"',
            entete,
        )
        self.assertIn(
            f'src="{self.url_logo}"',
            entete,
        )
        self.assertNotIn(
            f'src="{self.url_photo}"',
            entete,
        )
        self.assertIn(
            '<use href="#layout-company"></use>',
            entete,
        )

        self.assertEqual(
            self._etat_base(),
            avant,
        )

    def test_chemins_stockage_non_exposes(self):
        self._referencer_images(
            photo=True,
            logo=True,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        for chemin in (
            self.proprietaire.photo.name,
            self.proprietaire.logo.name,
        ):
            with self.subTest(chemin=chemin):
                self.assertNotContains(
                    response,
                    chemin,
                )

    # --------------------------------------------------
    # Présence sur les pages du compte
    # --------------------------------------------------
    def test_entete_partage_sur_pages_du_compte(self):
        self._referencer_images(
            photo=True,
            logo=True,
        )

        avant = self._etat_base()

        routes = (
            "credit:proprietaire_accueil",
            "credit:proprietaire_profil",
            "credit:proprietaire_entreprise",
            "proprietaire_images:liste",
            "proprietaire_abonnement:detail",
            "proprietaire_securite:detail",
        )

        for route in routes:
            with self.subTest(route=route):
                response = self.client.get(
                    reverse(route),
                )

                self.assertEqual(
                    response.status_code,
                    200,
                )
                self.assertTemplateUsed(
                    response,
                    "credit/base.html",
                )

                entete = self._entete(response)

                self.assertIn(
                    f'src="{self.url_photo}"',
                    entete,
                )
                self.assertIn(
                    f'src="{self.url_logo}"',
                    entete,
                )
                self.assertIn(
                    self.proprietaire.nom,
                    entete,
                )
                self.assertIn(
                    self.proprietaire.nom_activite,
                    entete,
                )

        self.assertEqual(
            self._etat_base(),
            avant,
        )

    # --------------------------------------------------
    # Isolation entre propriétaires
    # --------------------------------------------------
    def test_identifiant_etranger_ignore(self):
        self._referencer_images(
            photo=True,
            logo=True,
        )

        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_identite_entete_test",
            password=None,
        )

        autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="NOM-ETRANGER-ENTETE",
            nom_activite="ENTREPRISE-ETRANGERE-ENTETE",
            email="autre-entete@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            photo="tests-entete/photo-etrangere.png",
            logo="tests-entete/logo-etranger.png",
            actif=True,
        )

        avant = self._etat_base()

        response = self.client.get(
            self.url,
            {
                "proprietaire_id": autre.pk,
            },
        )

        self.assertEqual(response.status_code, 200)

        entete = self._entete(response)

        self.assertIn(
            self.proprietaire.nom,
            entete,
        )
        self.assertIn(
            self.proprietaire.nom_activite,
            entete,
        )
        self.assertNotIn(
            autre.nom,
            entete,
        )
        self.assertNotIn(
            autre.nom_activite,
            entete,
        )
        self.assertNotContains(
            response,
            autre.photo.name,
        )
        self.assertNotContains(
            response,
            autre.logo.name,
        )

        self.assertEqual(
            self._etat_base(),
            avant,
        )

    # --------------------------------------------------
    # Consultation après expiration
    # --------------------------------------------------
    def test_entete_conserve_images_apres_expiration(self):
        self._referencer_images(
            photo=True,
            logo=True,
        )

        preparer_abonnements_mouvements(
            self.proprietaire,
        )

        Abonnement.objects.filter(
            proprietaire=self.proprietaire,
        ).update(
            debut_le=(
                self.maintenant - timedelta(days=40)
            ),
            echeance_le=(
                self.maintenant - timedelta(days=10)
            ),
            fin_grace_le=(
                self.maintenant - timedelta(days=7)
            ),
        )

        avant = self._etat_base()

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

        entete = self._entete(response)

        self.assertIn(
            f'src="{self.url_photo}"',
            entete,
        )
        self.assertIn(
            f'src="{self.url_logo}"',
            entete,
        )

        self.assertEqual(
            self._etat_base(),
            avant,
        )