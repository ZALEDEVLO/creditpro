from datetime import timedelta
from html.parser import HTMLParser

from django.contrib.auth import get_user_model
from django.templatetags.static import static
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from credit.models import Abonnement, Proprietaire
from credit.tests.abonnement_fixtures import preparer_abonnements_mouvements
from credit.views import PREUVE_CONNEXION


class LecteurImagesIdentite(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []
        self.styles = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img":
            self.images.append(attrs)
        elif tag == "link" and "stylesheet" in attrs.get("rel", "").split():
            self.styles.append(attrs.get("href", ""))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireIdentiteAccueilTests(TestCase):
    """Identités, URLs protégées et consultation sans mutation."""

    def setUp(self):
        self.maintenant = timezone.now()
        self.utilisateur = get_user_model().objects.create_user(
            username="identite_accueil_test", password=None,
        )
        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire identité",
            email="identite-accueil@example.com",
            email_verifie_le=self.maintenant - timedelta(days=1),
            nom_activite="Entreprise identité",
            telephone="771234567",
            telephone_professionnel="331234567",
            actif=True,
        )
        self.url = reverse("credit:proprietaire_accueil")
        self.url_photo = reverse(
            "proprietaire_images:afficher", kwargs={"type_image": "photo"},
        )
        self.url_logo = reverse(
            "proprietaire_images:afficher", kwargs={"type_image": "logo"},
        )
        self.client.force_login(self.utilisateur)
        session = self.client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": self.proprietaire.email_verifie_le.isoformat(),
        }
        session.save()

    def _referencer_images(self, *, photo=False, logo=False):
        # Références locales uniquement : aucun fichier créé ni ouvert.
        modifications = {}
        if photo:
            modifications["photo"] = "tests-identite/photo-confidentielle.png"
        if logo:
            modifications["logo"] = "tests-identite/logo-confidentiel.png"
        if modifications:
            Proprietaire.objects.filter(
                pk=self.proprietaire.pk).update(**modifications)
        self.proprietaire.refresh_from_db()

    def _etat_base(self):
        return {
            "proprietaires": list(Proprietaire.objects.order_by("pk").values()),
            "abonnements": list(Abonnement.objects.order_by("pk").values()),
        }

    def _lecteur(self, response):
        lecteur = LecteurImagesIdentite()
        lecteur.feed(response.content.decode(response.charset))
        return lecteur

    def _verifier_image_carte(self, response, *, url, alt):
        images = [
            image for image in self._lecteur(response).images
            if image.get("src") == url
            and "proprietaire-identite-image" in image.get("class", "").split()
        ]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].get("alt"), alt)

    def test_absence_images_affiche_initiales_et_actions(self):
        avant = self._etat_base()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-label="Aucune photo enregistrée"')
        self.assertContains(response, 'aria-label="Aucun logo enregistré"')
        self.assertNotContains(response, f'src="{self.url_photo}"')
        self.assertNotContains(response, f'src="{self.url_logo}"')
        self.assertContains(response, "Gérer ma photo")
        self.assertContains(response, "Gérer le logo")
        self.assertIn(
            static("credit/css/proprietaire_interface.css"),
            self._lecteur(response).styles,
        )
        self.assertEqual(self._etat_base(), avant)

    def test_photo_utilise_route_protegee_sans_mutation(self):
        self._referencer_images(photo=True)
        avant = self._etat_base()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'src="{self.url_photo}"')
        self._verifier_image_carte(
            response, url=self.url_photo,
            alt=f"Photo de {self.proprietaire.nom}",
        )
        self.assertNotContains(
            response, 'aria-label="Aucune photo enregistrée"')
        self.assertContains(response, 'aria-label="Aucun logo enregistré"')
        self.assertEqual(self._etat_base(), avant)

    def test_logo_utilise_route_protegee_sans_mutation(self):
        self._referencer_images(logo=True)
        avant = self._etat_base()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'src="{self.url_logo}"')
        self._verifier_image_carte(
            response, url=self.url_logo,
            alt=f"Logo de {self.proprietaire.nom_activite}",
        )
        self.assertNotContains(response, 'aria-label="Aucun logo enregistré"')
        self.assertContains(response, 'aria-label="Aucune photo enregistrée"')
        self.assertEqual(self._etat_base(), avant)

    def test_chemins_stockage_non_exposes_dans_html(self):
        self._referencer_images(photo=True, logo=True)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'src="{self.url_photo}"')
        self.assertContains(response, f'src="{self.url_logo}"')
        for chemin in (self.proprietaire.photo.name, self.proprietaire.logo.name):
            with self.subTest(chemin=chemin):
                self.assertNotContains(response, chemin)

    def test_identifiant_etranger_ne_change_pas_identite_affichee(self):
        self._referencer_images(photo=True, logo=True)
        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_identite_accueil_test", password=None,
        )
        autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="NOM-ETRANGER-CONFIDENTIEL",
            nom_activite="ENTREPRISE-ETRANGERE-CONFIDENTIELLE",
            email="autre-identite@example.com",
            email_verifie_le=self.maintenant - timedelta(days=1),
            photo="tests-identite/photo-etrangere.png",
            logo="tests-identite/logo-etranger.png",
            actif=True,
        )
        avant = self._etat_base()
        response = self.client.get(self.url, {"proprietaire_id": autre.pk})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.proprietaire.nom)
        self.assertContains(response, self.proprietaire.nom_activite)
        self.assertNotContains(response, autre.nom)
        self.assertNotContains(response, autre.nom_activite)
        self.assertNotContains(response, autre.photo.name)
        self.assertNotContains(response, autre.logo.name)
        self.assertEqual(self._etat_base(), avant)

    def test_absence_preuve_refuse_accueil_sans_mutation(self):
        self._referencer_images(photo=True, logo=True)
        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()
        avant = self._etat_base()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(
            response, f'src="{self.url_photo}"', status_code=403)
        self.assertNotContains(
            response, f'src="{self.url_logo}"', status_code=403)
        self.assertEqual(self._etat_base(), avant)

    def test_identites_affichees_apres_expiration_abonnement(self):
        self._referencer_images(photo=True, logo=True)
        preparer_abonnements_mouvements(self.proprietaire)
        Abonnement.objects.filter(proprietaire=self.proprietaire).update(
            debut_le=self.maintenant - timedelta(days=40),
            echeance_le=self.maintenant - timedelta(days=10),
            fin_grace_le=self.maintenant - timedelta(days=7),
        )
        avant = self._etat_base()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'src="{self.url_photo}"')
        self.assertContains(response, f'src="{self.url_logo}"')
        self.assertEqual(self._etat_base(), avant)
