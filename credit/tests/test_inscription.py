from unittest.mock import patch

from django.contrib.auth import SESSION_KEY, get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase, override_settings

from credit.inscription_forms import InscriptionProprietaireForm
from credit.inscription_services import creer_compte_proprietaire
from credit.models import CodeVerificationEmail, Proprietaire


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    AUTH_PASSWORD_VALIDATORS=[
        {
            "NAME": (
                "django.contrib.auth.password_validation."
                "MinimumLengthValidator"
            ),
            "OPTIONS": {"min_length": 10},
        },
        {
            "NAME": (
                "django.contrib.auth.password_validation."
                "CommonPasswordValidator"
            ),
        },
        {
            "NAME": (
                "django.contrib.auth.password_validation."
                "NumericPasswordValidator"
            ),
        },
        {
            "NAME": (
                "django.contrib.auth.password_validation."
                "UserAttributeSimilarityValidator"
            ),
        },
    ],
)
class InscriptionProprietaireTests(TestCase):
    """Vérifie le formulaire et la création atomique du compte."""

    mot_de_passe = "CreditPro!2026-K8vR"

    @classmethod
    def setUpTestData(cls):
        cls.utilisateur_existant = get_user_model().objects.create_user(
            username="proprietaire_existant",
            email="awa@example.com",
            password=cls.mot_de_passe,
        )

        cls.proprietaire_existant = Proprietaire.objects.create(
            utilisateur=cls.utilisateur_existant,
            nom="Propriétaire existant",
            telephone="771000001",
            email="awa@example.com",
        )

    def donnees_valides(self, **modifications):
        donnees = {
            "username": "nouveau_proprietaire",
            "email": "moussa@example.com",
            "nom": "Moussa Fall",
            "telephone": "772345678",
            "nom_activite": "Activité Moussa",
            "adresse": "Thiès",
            "password1": self.mot_de_passe,
            "password2": self.mot_de_passe,
        }
        donnees.update(modifications)
        return donnees

    def creer(self, **modifications):
        return creer_compte_proprietaire(
            **self.donnees_valides(**modifications)
        )

    def verifier_aucune_creation(self):
        self.assertEqual(get_user_model().objects.count(), 1)
        self.assertEqual(Proprietaire.objects.count(), 1)
        self.assertEqual(CodeVerificationEmail.objects.count(), 0)

    # --------------------------------------------------
    # Validation du formulaire
    # --------------------------------------------------
    def test_formulaire_valide(self):
        form = InscriptionProprietaireForm(
            data=self.donnees_valides(),
        )

        self.assertTrue(form.is_valid(), form.errors.as_json())

        self.assertEqual(
            list(form.fields),
            [
                "username",
                "email",
                "nom",
                "telephone",
                "nom_activite",
                "adresse",
                "password1",
                "password2",
            ],
        )
        self.assertEqual(
            form.cleaned_data["email"],
            "moussa@example.com",
        )
        self.verifier_aucune_creation()

    def test_champs_obligatoires(self):
        champs = (
            "username",
            "email",
            "nom",
            "telephone",
            "password1",
            "password2",
        )

        for champ in champs:
            with self.subTest(champ=champ):
                form = InscriptionProprietaireForm(
                    data=self.donnees_valides(**{champ: ""}),
                )

                self.assertFalse(form.is_valid())
                self.assertIn(champ, form.errors)

        self.verifier_aucune_creation()

    def test_email_invalide_refuse(self):
        with self.assertRaises(ValidationError) as erreur:
            self.creer(email="adresse-invalide")

        self.assertIn("email", erreur.exception.message_dict)
        self.verifier_aucune_creation()

    def test_mots_de_passe_faibles_refuses(self):
        mots_de_passe = (
            "abc",
            "123456789012",
            "password123",
        )

        for mot_de_passe in mots_de_passe:
            with self.subTest(mot_de_passe=mot_de_passe):
                with self.assertRaises(ValidationError) as erreur:
                    self.creer(
                        password1=mot_de_passe,
                        password2=mot_de_passe,
                    )

                self.assertIn(
                    "password2",
                    erreur.exception.message_dict,
                )
                self.verifier_aucune_creation()

    def test_confirmation_mot_de_passe_differente_refusee(self):
        with self.assertRaises(ValidationError) as erreur:
            self.creer(
                password2="Autre-MotDePasse-2026!",
            )

        self.assertIn(
            "password2",
            erreur.exception.message_dict,
        )
        self.verifier_aucune_creation()

    # --------------------------------------------------
    # Création du compte et du profil
    # --------------------------------------------------
    def test_creation_complete_sans_privileges(self):
        proprietaire = self.creer()
        proprietaire.refresh_from_db()

        utilisateur = proprietaire.utilisateur

        self.assertEqual(
            utilisateur.username,
            "nouveau_proprietaire",
        )
        self.assertEqual(
            utilisateur.email,
            "moussa@example.com",
        )
        self.assertTrue(
            utilisateur.check_password(self.mot_de_passe)
        )
        self.assertNotEqual(
            utilisateur.password,
            self.mot_de_passe,
        )

        self.assertFalse(utilisateur.is_staff)
        self.assertFalse(utilisateur.is_superuser)
        self.assertTrue(utilisateur.is_active)

        self.assertEqual(proprietaire.nom, "Moussa Fall")
        self.assertEqual(proprietaire.telephone, "772345678")
        self.assertEqual(proprietaire.email, "moussa@example.com")
        self.assertEqual(
            proprietaire.nom_activite,
            "Activité Moussa",
        )
        self.assertEqual(proprietaire.adresse, "Thiès")
        self.assertTrue(proprietaire.actif)

        self.assertIsNone(proprietaire.email_verifie_le)
        self.assertFalse(proprietaire.email_est_verifie)
        self.assertEqual(proprietaire.codes_envois_fenetre, 0)
        self.assertEqual(proprietaire.codes_echecs_fenetre, 0)

        self.assertEqual(get_user_model().objects.count(), 2)
        self.assertEqual(Proprietaire.objects.count(), 2)

    def test_activite_et_adresse_facultatives(self):
        proprietaire = self.creer(
            nom_activite="",
            adresse="",
        )
        proprietaire.refresh_from_db()

        self.assertEqual(proprietaire.nom_activite, "")
        self.assertEqual(proprietaire.adresse, "")

    def test_normalisation_des_informations(self):
        proprietaire = self.creer(
            username="  nouveau_proprietaire  ",
            email="  MOUSSA@EXAMPLE.COM  ",
            nom="  Moussa Fall  ",
            telephone="  +221 772345678  ",
            nom_activite="  Activité Moussa  ",
            adresse="  Thiès  ",
        )
        proprietaire.refresh_from_db()

        self.assertEqual(
            proprietaire.utilisateur.username,
            "nouveau_proprietaire",
        )
        self.assertEqual(
            proprietaire.utilisateur.email,
            "moussa@example.com",
        )
        self.assertEqual(proprietaire.email, "moussa@example.com")
        self.assertEqual(proprietaire.nom, "Moussa Fall")
        self.assertEqual(
            proprietaire.telephone,
            "+221 772345678",
        )
        self.assertEqual(
            proprietaire.nom_activite,
            "Activité Moussa",
        )
        self.assertEqual(proprietaire.adresse, "Thiès")

    # --------------------------------------------------
    # Doublons
    # --------------------------------------------------
    def test_nom_utilisateur_deja_pris_refuse(self):
        with self.assertRaises(ValidationError) as erreur:
            self.creer(username="proprietaire_existant")

        self.assertIn(
            "username",
            erreur.exception.message_dict,
        )
        self.verifier_aucune_creation()

    def test_email_deja_pris_refuse_sans_distinction_de_casse(self):
        for email in (
            "awa@example.com",
            "AWA@EXAMPLE.COM",
        ):
            with self.subTest(email=email):
                with self.assertRaises(ValidationError) as erreur:
                    self.creer(email=email)

                self.assertIn(
                    "email",
                    erreur.exception.message_dict,
                )
                self.verifier_aucune_creation()

    # --------------------------------------------------
    # Annulation des créations partielles
    # --------------------------------------------------
    def test_echec_validation_profil_annule_creation_compte(self):
        with patch(
            "credit.inscription_services.Proprietaire.full_clean",
            side_effect=ValidationError({
                "nom": "Erreur de validation simulée.",
            }),
        ):
            with self.assertRaises(ValidationError):
                self.creer()

        self.verifier_aucune_creation()
        self.assertFalse(
            get_user_model().objects.filter(
                username="nouveau_proprietaire",
            ).exists()
        )

    def test_erreur_integrite_annule_creation_compte(self):
        with patch(
            "credit.inscription_services.Proprietaire.save",
            side_effect=IntegrityError("Conflit simulé"),
        ):
            with self.assertRaises(ValidationError) as erreur:
                self.creer()

        self.assertEqual(
            erreur.exception.code,
            "conflit_inscription",
        )
        self.verifier_aucune_creation()

    # --------------------------------------------------
    # Séparation des responsabilités
    # --------------------------------------------------
    def test_creation_ne_declenche_ni_email_ni_session(self):
        proprietaire = self.creer()

        self.assertIsNotNone(proprietaire.pk)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(CodeVerificationEmail.objects.count(), 0)
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_champs_de_privileges_envoyes_ignores(self):
        donnees = self.donnees_valides()
        donnees.update({
            "is_staff": "on",
            "is_superuser": "on",
            "is_active": "",
            "actif": "",
            "email_verifie_le": "2026-10-07",
        })

        form = InscriptionProprietaireForm(data=donnees)

        self.assertTrue(form.is_valid(), form.errors.as_json())

        utilisateur = form.save(commit=False)

        self.assertFalse(utilisateur.is_staff)
        self.assertFalse(utilisateur.is_superuser)
        self.assertTrue(utilisateur.is_active)
        self.assertIsNone(utilisateur.pk)

        self.assertNotIn("is_staff", form.fields)
        self.assertNotIn("is_superuser", form.fields)
        self.assertNotIn("is_active", form.fields)
        self.assertNotIn("actif", form.fields)
        self.assertNotIn("email_verifie_le", form.fields)

        self.verifier_aucune_creation()