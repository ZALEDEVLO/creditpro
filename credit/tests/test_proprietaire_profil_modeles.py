from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image

from credit.models import Proprietaire
from credit.proprietaire_images import (
    TAILLE_MAX_IMAGE,
    chemin_image_proprietaire,
    valider_image_proprietaire,
)


class ProprietaireProfilModeleTests(TestCase):
    """Teste les nouveaux champs du profil et la validation des images."""

    def setUp(self):
        utilisateur = get_user_model().objects.create_user(
            username="profil_modele_test",
            password=None,
        )

        self.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Propriétaire de test",
            email="connexion@example.com",
        )

    def _image(self, *, format="PNG", taille=(32, 32)):
        contenu = BytesIO()

        Image.new(
            "RGB",
            taille,
            color="white",
        ).save(
            contenu,
            format=format,
        )

        return SimpleUploadedFile(
            "image.png",
            contenu.getvalue(),
            content_type="image/png",
        )

    def test_nouveaux_champs_facultatifs(self):
        self.proprietaire.full_clean()

        self.assertFalse(self.proprietaire.photo)
        self.assertFalse(self.proprietaire.logo)

        self.assertEqual(
            self.proprietaire.email_professionnel,
            "",
        )

        self.assertEqual(
            self.proprietaire.secteur_activite,
            "",
        )

        self.assertEqual(
            self.proprietaire.description_activite,
            "",
        )

    def test_informations_entreprise_enregistrees_email_connexion_preserve(
        self,
    ):
        self.proprietaire.email_professionnel = (
            "Contact@Entreprise.Example"
        )
        self.proprietaire.secteur_activite = " Commerce "
        self.proprietaire.description_activite = (
            " Vente de fournitures "
        )

        self.proprietaire.full_clean()
        self.proprietaire.save()
        self.proprietaire.refresh_from_db()

        self.assertEqual(
            self.proprietaire.email,
            "connexion@example.com",
        )

        self.assertIsNone(
            self.proprietaire.email_verifie_le,
        )

        self.assertEqual(
            self.proprietaire.email_professionnel,
            "contact@entreprise.example",
        )

        self.assertEqual(
            self.proprietaire.secteur_activite,
            "Commerce",
        )

        self.assertEqual(
            self.proprietaire.description_activite,
            "Vente de fournitures",
        )

    def test_email_professionnel_invalide_refuse(self):
        self.proprietaire.email_professionnel = "pas-un-email"

        with self.assertRaises(ValidationError) as erreur:
            self.proprietaire.full_clean()

        self.assertIn(
            "email_professionnel",
            erreur.exception.message_dict,
        )

    def test_description_trop_longue_refusee(self):
        self.proprietaire.description_activite = "x" * 2001

        with self.assertRaises(ValidationError) as erreur:
            self.proprietaire.full_clean()

        self.assertIn(
            "description_activite",
            erreur.exception.message_dict,
        )

    def test_images_png_et_jpeg_acceptees(self):
        for format in ("PNG", "JPEG"):
            with self.subTest(format=format):
                valider_image_proprietaire(
                    self._image(format=format),
                )

    def test_faux_fichier_image_refuse(self):
        fichier = SimpleUploadedFile(
            "photo.png",
            b"ceci n'est pas une image",
            content_type="image/png",
        )

        with self.assertRaises(ValidationError):
            valider_image_proprietaire(fichier)

    def test_fichier_trop_lourd_refuse(self):
        fichier = SimpleUploadedFile(
            "photo.png",
            b"x" * (TAILLE_MAX_IMAGE + 1),
        )

        with self.assertRaises(ValidationError):
            valider_image_proprietaire(fichier)

    def test_format_et_dimensions_refuses(self):
        fichiers = (
            self._image(format="GIF"),
            self._image(taille=(4097, 1)),
        )

        for fichier in fichiers:
            with self.subTest(
                nom=fichier.name,
                poids=fichier.size,
            ):
                with self.assertRaises(ValidationError):
                    valider_image_proprietaire(fichier)

    def test_chemin_genere_sans_nom_fourni(self):
        premier = chemin_image_proprietaire(
            self.proprietaire,
            "../../nom-confidentiel.PNG",
        )

        second = chemin_image_proprietaire(
            self.proprietaire,
            "../../nom-confidentiel.PNG",
        )

        self.assertNotEqual(premier, second)

        self.assertTrue(
            premier.startswith(
                f"proprietaires/{self.proprietaire.pk}/"
            )
        )

        self.assertTrue(
            premier.endswith(".png"),
        )

        self.assertNotIn(
            "nom-confidentiel",
            premier,
        )

        self.assertNotIn(
            "..",
            premier,
        )