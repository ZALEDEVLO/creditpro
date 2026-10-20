from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from credit.models import Abonnement, Proprietaire
from credit.tests.abonnement_fixtures import (
    preparer_abonnements_mouvements,
)
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireImageViewsTests(TestCase):
    """Teste l'envoi et l'affichage privé des photos et logos."""

    def setUp(self):
        self.dossier = TemporaryDirectory()
        self.addCleanup(self.dossier.cleanup)

        self.reglages = override_settings(
            MEDIA_ROOT=self.dossier.name,
        )
        self.reglages.enable()
        self.addCleanup(self.reglages.disable)

        self.maintenant = timezone.now()

        self.utilisateur = get_user_model().objects.create_user(
            username="images_views",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire images",
            email="images-views@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_images_views",
            password=None,
        )

        self.autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="autre-images-views@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        self._connecter(self.client)

    def _connecter(self, client):
        client.force_login(self.utilisateur)

        session = client.session
        session[PREUVE_CONNEXION] = {
            "utilisateur_id": str(self.utilisateur.pk),
            "email": self.proprietaire.email,
            "email_verifie_le": (
                self.proprietaire.email_verifie_le.isoformat()
            ),
        }
        session.save()

    def _image(self):
        contenu = BytesIO()

        Image.new(
            "RGB",
            (32, 32),
            color="white",
        ).save(
            contenu,
            format="PNG",
        )

        return SimpleUploadedFile(
            "image.png",
            contenu.getvalue(),
            content_type="image/png",
        )

    def _url(self, action, type_image=None):
        return reverse(
            f"proprietaire_images:{action}",
            kwargs=(
                {"type_image": type_image}
                if type_image is not None
                else None
            ),
        )

    def _envoyer(self, type_image="photo", client=None):
        client = client or self.client

        return client.post(
            self._url("modifier", type_image),
            {
                f"{type_image}-fichier": self._image(),
            },
        )

    def _fichiers(self):
        return sorted(
            str(chemin.relative_to(self.dossier.name))
            for chemin in Path(self.dossier.name).rglob("*")
            if chemin.is_file()
        )

    def _etat(self):
        return list(
            Proprietaire.objects.order_by("pk").values()
        )

    # --------------------------------------------------
    # Page et enregistrement
    # --------------------------------------------------
    def test_page_images_et_lien_depuis_mon_espace(self):
        avant = self._etat()

        response = self.client.get(
            self._url("liste"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "credit/proprietaire/images.html",
        )
        self.assertContains(
            response,
            'enctype="multipart/form-data"',
            count=2,
        )

        response = self.client.get(
            reverse("credit:proprietaire_accueil"),
        )

        self.assertContains(
            response,
            f'href="{self._url("liste")}"',
        )

        self.assertEqual(self._etat(), avant)
        self.assertEqual(self._fichiers(), [])

    def test_envoi_photo_et_logo_redirige(self):
        for type_image in ("photo", "logo"):
            with self.subTest(type_image=type_image):
                response = self._envoyer(type_image)

                self.assertRedirects(
                    response,
                    self._url("liste"),
                    fetch_redirect_response=False,
                )

                self.proprietaire.refresh_from_db()

                self.assertTrue(
                    getattr(
                        self.proprietaire,
                        type_image,
                    ).name,
                )

        self.assertEqual(
            len(self._fichiers()),
            2,
        )

    # --------------------------------------------------
    # Affichage privé
    # --------------------------------------------------
    def test_affichage_image_protege_et_entetes(self):
        self._envoyer()

        response = self.client.get(
            self._url("afficher", "photo"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.streaming)
        self.assertEqual(
            response["Content-Type"],
            "image/png",
        )
        self.assertEqual(
            response["X-Content-Type-Options"],
            "nosniff",
        )
        self.assertIn(
            "inline;",
            response["Content-Disposition"],
        )
        self.assertIn(
            "no-store",
            response["Cache-Control"],
        )
        self.assertIn(
            "private",
            response["Cache-Control"],
        )

        contenu = b"".join(response.streaming_content)
        self.assertTrue(response.closed)

        with Image.open(BytesIO(contenu)) as image:
            self.assertEqual(
                image.format,
                "PNG",
            )
            self.assertEqual(
                image.size,
                (32, 32),
            )

    def test_absence_image_retourne_404(self):
        response = self.client.get(
            self._url("afficher", "photo"),
        )

        self.assertEqual(
            response.status_code,
            404,
        )

    def test_fichier_physique_absent_retourne_404(self):
        self._envoyer()
        self.proprietaire.refresh_from_db()

        self.proprietaire.photo.storage.delete(
            self.proprietaire.photo.name,
        )

        response = self.client.get(
            self._url("afficher", "photo"),
        )

        self.assertEqual(
            response.status_code,
            404,
        )

    # --------------------------------------------------
    # Validation et gestion des fichiers
    # --------------------------------------------------
    def test_image_invalide_reaffiche_erreur_sans_mutation(self):
        avant = self._etat()

        response = self.client.post(
            self._url("modifier", "photo"),
            {
                "photo-fichier": SimpleUploadedFile(
                    "photo.png",
                    b"pas une image",
                    content_type="image/png",
                ),
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Veuillez corriger les erreurs",
        )
        self.assertEqual(self._etat(), avant)
        self.assertEqual(self._fichiers(), [])

    def test_remplacement_et_suppression_depuis_formulaire(self):
        self._envoyer()
        self.proprietaire.refresh_from_db()

        ancien_nom = self.proprietaire.photo.name
        stockage = self.proprietaire.photo.storage

        with self.captureOnCommitCallbacks(execute=True):
            response = self._envoyer()

        self.assertEqual(
            response.status_code,
            302,
        )
        self.assertFalse(
            stockage.exists(ancien_nom),
        )
        self.assertEqual(
            len(self._fichiers()),
            1,
        )

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                self._url("modifier", "photo"),
                {
                    "photo-supprimer": "on",
                },
            )

        self.assertEqual(
            response.status_code,
            302,
        )

        self.proprietaire.refresh_from_db()

        self.assertFalse(
            self.proprietaire.photo,
        )
        self.assertEqual(
            self._fichiers(),
            [],
        )

    # --------------------------------------------------
    # Connexion et isolation
    # --------------------------------------------------
    def test_anonyme_refuse_affichage_et_modification(self):
        self._envoyer()

        avant = self._etat()
        fichiers_avant = self._fichiers()

        self.client.logout()

        for url in (
            self._url("liste"),
            self._url("afficher", "photo"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)

                self.assertEqual(
                    response.status_code,
                    302,
                )
                self.assertTrue(
                    response["Location"].startswith(
                        reverse("credit:connexion")
                    )
                )

        self.assertEqual(
            self._envoyer().status_code,
            302,
        )
        self.assertEqual(
            self._etat(),
            avant,
        )
        self.assertEqual(
            self._fichiers(),
            fichiers_avant,
        )

    def test_absence_preuve_retourne_403(self):
        self._envoyer()

        avant = self._etat()
        fichiers_avant = self._fichiers()

        session = self.client.session
        session.pop(PREUVE_CONNEXION, None)
        session.save()

        self.assertEqual(
            self.client.get(
                self._url("liste"),
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                self._url("afficher", "photo"),
            ).status_code,
            403,
        )
        self.assertEqual(
            self._envoyer().status_code,
            403,
        )

        self.assertEqual(
            self._etat(),
            avant,
        )
        self.assertEqual(
            self._fichiers(),
            fichiers_avant,
        )

    def test_identifiant_etranger_ne_selectionne_pas_autre_profil(self):
        self._envoyer()
        self.proprietaire.refresh_from_db()

        nom_propre = self.proprietaire.photo.name

        response = self.client.get(
            self._url("afficher", "photo"),
            {
                "proprietaire_id": self.autre.pk,
            },
        )

        self.assertEqual(
            response.status_code,
            200,
        )
        self.assertTrue(response.streaming)
        self.assertTrue(b"".join(response.streaming_content))
        self.assertTrue(response.closed)

        response = self.client.post(
            self._url("modifier", "logo"),
            {
                "logo-fichier": self._image(),
                "proprietaire_id": str(self.autre.pk),
            },
        )

        self.assertEqual(
            response.status_code,
            302,
        )

        self.autre.refresh_from_db()
        self.proprietaire.refresh_from_db()

        self.assertFalse(self.autre.photo)
        self.assertFalse(self.autre.logo)

        self.assertEqual(
            self.proprietaire.photo.name,
            nom_propre,
        )
        self.assertTrue(
            self.proprietaire.logo,
        )

    # --------------------------------------------------
    # Méthodes HTTP et CSRF
    # --------------------------------------------------
    def test_methodes_et_type_non_autorises(self):
        self.assertEqual(
            self.client.get(
                self._url("modifier", "photo"),
            ).status_code,
            405,
        )
        self.assertEqual(
            self.client.post(
                self._url("afficher", "photo"),
            ).status_code,
            405,
        )
        self.assertEqual(
            self.client.get(
                self._url("afficher", "email"),
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                self._url("modifier", "email"),
                {},
            ).status_code,
            404,
        )

    def test_csrf_obligatoire(self):
        client_csrf = Client(
            enforce_csrf_checks=True,
        )
        self._connecter(client_csrf)

        avant = self._etat()

        response = self._envoyer(
            client=client_csrf,
        )

        self.assertEqual(
            response.status_code,
            403,
        )
        self.assertEqual(
            self._etat(),
            avant,
        )
        self.assertEqual(
            self._fichiers(),
            [],
        )

        response = client_csrf.get(
            self._url("liste"),
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        nom_cookie_csrf = settings.CSRF_COOKIE_NAME

        self.assertIn(
            nom_cookie_csrf,
            client_csrf.cookies,
            (
                "Le cookie CSRF attendu est absent "
                "après la requête préalable."
            ),
        )

        token = client_csrf.cookies[nom_cookie_csrf].value

        response = client_csrf.post(
            self._url("modifier", "photo"),
            {
                "photo-fichier": self._image(),
                "csrfmiddlewaretoken": token,
            },
        )

        self.assertEqual(
            response.status_code,
            302,
        )

    # --------------------------------------------------
    # Abonnement et absence de route publique
    # --------------------------------------------------
    def test_images_accessibles_apres_expiration(self):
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

        avant_abonnements = list(
            Abonnement.objects.order_by("pk").values()
        )

        self.assertEqual(
            self._envoyer().status_code,
            302,
        )

        response = self.client.get(
            self._url("afficher", "photo"),
        )

        self.assertEqual(
            response.status_code,
            200,
        )
        self.assertTrue(response.streaming)
        self.assertTrue(b"".join(response.streaming_content))
        self.assertTrue(response.closed)

        self.assertEqual(
            list(
                Abonnement.objects.order_by("pk").values()
            ),
            avant_abonnements,
        )

    def test_aucune_route_publique_vers_fichiers(self):
        self._envoyer()
        self.proprietaire.refresh_from_db()

        url = (
            "/fichiers-prives/"
            + self.proprietaire.photo.name
        )

        response = self.client.get(url)

        self.assertEqual(
            response.status_code,
            404,
        )
