from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import RequestFactory, TestCase, override_settings
from django.utils import timezone
from PIL import Image

from credit.models import Proprietaire
from credit.proprietaire_image_forms import ImageProprietaireForm
from credit.proprietaire_image_services import (
    modifier_image_proprietaire,
)
from credit.proprietaire_images import TAILLE_MAX_IMAGE
from credit.views import PREUVE_CONNEXION


@override_settings(USE_TZ=True, TIME_ZONE="Africa/Dakar")
class ProprietaireImageServicesTests(TestCase):
    """Teste les images sans utiliser le stockage réel du projet."""

    def setUp(self):
        self.dossier = TemporaryDirectory()
        self.addCleanup(self.dossier.cleanup)

        self.reglages = override_settings(
            MEDIA_ROOT=self.dossier.name,
        )
        self.reglages.enable()
        self.addCleanup(self.reglages.disable)

        self.factory = RequestFactory()
        self.maintenant = timezone.now()

        self.utilisateur = get_user_model().objects.create_user(
            username="images_proprietaire",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=self.utilisateur,
            nom="Propriétaire images",
            email="images@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

        autre_utilisateur = get_user_model().objects.create_user(
            username="autre_images_proprietaire",
            password=None,
        )

        self.autre = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="autre-images@example.com",
            email_verifie_le=(
                self.maintenant - timedelta(days=1)
            ),
            actif=True,
        )

    def _requete(self):
        request = self.factory.post(
            "/mon-espace/images/",
        )
        request.user = self.utilisateur
        request.session = {
            PREUVE_CONNEXION: {
                "utilisateur_id": str(self.utilisateur.pk),
                "email": self.proprietaire.email,
                "email_verifie_le": (
                    self.proprietaire.email_verifie_le.isoformat()
                ),
            },
        }
        return request

    def _image(self, *, format="PNG", annexe=b""):
        contenu = BytesIO()

        Image.new(
            "RGB",
            (32, 32),
            color="white",
        ).save(
            contenu,
            format=format,
        )

        return SimpleUploadedFile(
            "nom-original-confidentiel.png",
            contenu.getvalue() + annexe,
            content_type="image/png",
        )

    def _fichiers(self):
        return sorted(
            str(chemin.relative_to(self.dossier.name))
            for chemin in Path(self.dossier.name).rglob("*")
            if chemin.is_file()
        )

    def _etat_base(self):
        return list(
            Proprietaire.objects.order_by("pk").values()
        )

    def test_formulaire_accepte_image_valide(self):
        formulaire = ImageProprietaireForm(
            data={},
            files={"fichier": self._image()},
        )

        self.assertTrue(
            formulaire.is_valid(),
            formulaire.errors,
        )

    def test_formulaire_refuse_absence_image_et_conflit(self):
        cas = (
            ImageProprietaireForm(
                data={},
                files={},
            ),
            ImageProprietaireForm(
                data={"supprimer": "on"},
                files={"fichier": self._image()},
            ),
        )

        for formulaire in cas:
            with self.subTest(
                suppression=formulaire.data.get("supprimer"),
            ):
                self.assertFalse(formulaire.is_valid())
                self.assertTrue(formulaire.non_field_errors())

    def test_enregistrement_photo_et_logo(self):
        for type_image in ("photo", "logo"):
            with self.subTest(type_image=type_image):
                modifier_image_proprietaire(
                    request=self._requete(),
                    type_image=type_image,
                    fichier=self._image(),
                )

                self.proprietaire.refresh_from_db()
                champ = getattr(
                    self.proprietaire,
                    type_image,
                )

                self.assertTrue(champ.name)
                self.assertTrue(
                    champ.storage.exists(champ.name),
                )
                self.assertNotIn(
                    "nom-original-confidentiel",
                    champ.name,
                )
                self.assertTrue(
                    champ.name.startswith(
                        f"proprietaires/{self.proprietaire.pk}/"
                    )
                )

        self.assertEqual(len(self._fichiers()), 2)

    def test_jpeg_conserve_format_canonique(self):
        modifier_image_proprietaire(
            request=self._requete(),
            type_image="photo",
            fichier=self._image(format="JPEG"),
        )

        self.proprietaire.refresh_from_db()
        photo = self.proprietaire.photo

        self.assertTrue(photo.name.endswith(".jpg"))

        with photo.storage.open(photo.name, "rb") as fichier:
            with Image.open(fichier) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (32, 32))

    def test_reencodage_elimine_donnees_annexes(self):
        marqueur = b"ANNEXE_CONFIDENTIELLE_TEST"

        modifier_image_proprietaire(
            request=self._requete(),
            type_image="photo",
            fichier=self._image(annexe=marqueur),
        )

        self.proprietaire.refresh_from_db()
        photo = self.proprietaire.photo

        with photo.storage.open(photo.name, "rb") as fichier:
            contenu = fichier.read()

        self.assertNotIn(marqueur, contenu)

        with Image.open(BytesIO(contenu)) as image:
            image.verify()

    def test_remplacement_supprime_ancien_apres_commit(self):
        modifier_image_proprietaire(
            request=self._requete(),
            type_image="photo",
            fichier=self._image(),
        )

        self.proprietaire.refresh_from_db()
        ancien_nom = self.proprietaire.photo.name
        stockage = self.proprietaire.photo.storage

        with self.captureOnCommitCallbacks(execute=True):
            modifier_image_proprietaire(
                request=self._requete(),
                type_image="photo",
                fichier=self._image(),
            )

            self.assertTrue(stockage.exists(ancien_nom))

        self.proprietaire.refresh_from_db()
        nouveau_nom = self.proprietaire.photo.name

        self.assertNotEqual(ancien_nom, nouveau_nom)
        self.assertFalse(stockage.exists(ancien_nom))
        self.assertTrue(stockage.exists(nouveau_nom))
        self.assertEqual(len(self._fichiers()), 1)

    def test_suppression_image_apres_commit(self):
        modifier_image_proprietaire(
            request=self._requete(),
            type_image="logo",
            fichier=self._image(),
        )

        self.proprietaire.refresh_from_db()
        ancien_nom = self.proprietaire.logo.name
        stockage = self.proprietaire.logo.storage

        with self.captureOnCommitCallbacks(execute=True):
            modifier_image_proprietaire(
                request=self._requete(),
                type_image="logo",
                supprimer=True,
            )

            self.assertTrue(stockage.exists(ancien_nom))

        self.proprietaire.refresh_from_db()

        self.assertFalse(self.proprietaire.logo)
        self.assertFalse(stockage.exists(ancien_nom))
        self.assertEqual(self._fichiers(), [])

    def test_suppression_absence_image_sans_erreur(self):
        modifier_image_proprietaire(
            request=self._requete(),
            type_image="photo",
            supprimer=True,
        )

        self.proprietaire.refresh_from_db()

        self.assertFalse(self.proprietaire.photo)
        self.assertEqual(self._fichiers(), [])

    def test_image_invalide_ou_trop_lourde_sans_mutation(self):
        fichiers = (
            SimpleUploadedFile(
                "photo.png",
                b"pas une image",
            ),
            SimpleUploadedFile(
                "photo.png",
                b"x" * (TAILLE_MAX_IMAGE + 1),
            ),
        )

        avant = self._etat_base()

        for fichier in fichiers:
            with self.subTest(taille=fichier.size):
                with self.assertRaises(ValidationError):
                    modifier_image_proprietaire(
                        request=self._requete(),
                        type_image="photo",
                        fichier=fichier,
                    )

                self.assertEqual(self._etat_base(), avant)
                self.assertEqual(self._fichiers(), [])

    def test_type_image_non_autorise_refuse(self):
        avant = self._etat_base()

        with self.assertRaises(ValidationError):
            modifier_image_proprietaire(
                request=self._requete(),
                type_image="email",
                fichier=self._image(),
            )

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(self._fichiers(), [])

    def test_absence_preuve_refuse_sans_fichier(self):
        request = self._requete()
        request.session.clear()
        avant = self._etat_base()

        with self.assertRaises(PermissionDenied):
            modifier_image_proprietaire(
                request=request,
                type_image="photo",
                fichier=self._image(),
            )

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(self._fichiers(), [])

    def test_espace_desactive_refuse_sans_fichier(self):
        Proprietaire.objects.filter(
            pk=self.proprietaire.pk,
        ).update(actif=False)

        avant = self._etat_base()

        with self.assertRaises(PermissionDenied):
            modifier_image_proprietaire(
                request=self._requete(),
                type_image="photo",
                fichier=self._image(),
            )

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(self._fichiers(), [])

    def test_autre_proprietaire_et_champs_sensibles_preserves(self):
        avant_autre = list(
            Proprietaire.objects.filter(
                pk=self.autre.pk,
            ).values()
        )
        email_avant = self.proprietaire.email
        verification_avant = self.proprietaire.email_verifie_le

        modifier_image_proprietaire(
            request=self._requete(),
            type_image="photo",
            fichier=self._image(),
        )

        self.proprietaire.refresh_from_db()

        self.assertEqual(
            self.proprietaire.email,
            email_avant,
        )
        self.assertEqual(
            self.proprietaire.email_verifie_le,
            verification_avant,
        )
        self.assertEqual(
            list(
                Proprietaire.objects.filter(
                    pk=self.autre.pk,
                ).values()
            ),
            avant_autre,
        )

    def test_echec_base_nettoie_nouveau_fichier(self):
        avant = self._etat_base()

        with patch.object(
            Proprietaire,
            "save",
            side_effect=RuntimeError("Échec simulé"),
        ):
            with self.assertRaises(RuntimeError):
                modifier_image_proprietaire(
                    request=self._requete(),
                    type_image="photo",
                    fichier=self._image(),
                )

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(self._fichiers(), [])

    def test_service_refuse_transaction_applicative_englobante(self):
        avant = self._etat_base()

        with transaction.atomic():
            with self.assertRaises(RuntimeError):
                modifier_image_proprietaire(
                    request=self._requete(),
                    type_image="photo",
                    fichier=self._image(),
                )

        self.assertEqual(self._etat_base(), avant)
        self.assertEqual(self._fichiers(), [])