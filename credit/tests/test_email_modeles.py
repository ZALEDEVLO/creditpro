from datetime import timedelta
from unittest.mock import patch
import uuid

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.core.exceptions import ValidationError
from django.db import DataError, IntegrityError, connection, transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase
from django.utils import timezone

from credit.models import (
    CodeVerificationEmail,
    Proprietaire,
    UsageCodeEmail,
)


class ModelesVerificationEmailTests(TestCase):
    """Vérifie les données de préparation du parcours email."""

    @classmethod
    def setUpTestData(cls):
        User = get_user_model()

        utilisateur = User.objects.create_user(
            username="email_proprietaire",
            password="Email-Test-2026!",
        )
        autre_utilisateur = User.objects.create_user(
            username="autre_email_proprietaire",
            password="Autre-Email-Test-2026!",
        )

        cls.proprietaire = Proprietaire.objects.create(
            utilisateur=utilisateur,
            nom="Propriétaire principal",
            email="awa@example.com",
        )
        cls.autre_proprietaire = Proprietaire.objects.create(
            utilisateur=autre_utilisateur,
            nom="Autre propriétaire",
            email="moussa@example.com",
        )

        # Empreinte de test seulement : aucun envoi d'email ici.
        cls.empreinte_test = make_password("123456")

    def creer_demande(self, **modifications):
        donnees = {
            "proprietaire": self.proprietaire,
            "usage": UsageCodeEmail.INSCRIPTION,
            "email_destinataire": "awa@example.com",
            "code_hache": self.empreinte_test,
        }
        donnees.update(modifications)

        return CodeVerificationEmail.objects.create(**donnees)

    # --------------------------------------------------
    # Adresse email et vérification
    # --------------------------------------------------
    def test_email_normalise_par_validation(self):
        self.proprietaire.email = "AWA@EXAMPLE.COM"

        self.proprietaire.full_clean()
        self.proprietaire.save()
        self.proprietaire.refresh_from_db()

        self.assertEqual(
            self.proprietaire.email,
            "awa@example.com",
        )

    def test_email_invalide_refuse_par_validation(self):
        self.proprietaire.email = "adresse-invalide"

        with self.assertRaises(ValidationError) as erreur:
            self.proprietaire.full_clean()

        self.assertIn(
            "email",
            erreur.exception.message_dict,
        )

    def test_unicite_email_insensible_a_la_casse_en_base(self):
        for email in ("awa@example.com", "AWA@EXAMPLE.COM"):
            with self.subTest(email=email):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        Proprietaire.objects.filter(
                            pk=self.autre_proprietaire.pk,
                        ).update(email=email)

                self.autre_proprietaire.refresh_from_db()
                self.assertEqual(
                    self.autre_proprietaire.email,
                    "moussa@example.com",
                )

    def test_email_null_autorise_pendant_transition(self):
        Proprietaire.objects.filter(
            pk__in=[
                self.proprietaire.pk,
                self.autre_proprietaire.pk,
            ],
        ).update(email=None)

        self.proprietaire.refresh_from_db()
        self.autre_proprietaire.refresh_from_db()

        self.assertIsNone(self.proprietaire.email)
        self.assertIsNone(self.autre_proprietaire.email)
        self.assertFalse(self.proprietaire.email_est_verifie)
        self.assertFalse(self.autre_proprietaire.email_est_verifie)

    def test_email_vide_refuse_en_base(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Proprietaire.objects.filter(
                    pk=self.proprietaire.pk,
                ).update(email="")

        self.proprietaire.refresh_from_db()
        self.assertEqual(self.proprietaire.email, "awa@example.com")

    def test_verification_sans_email_refusee_en_base(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Proprietaire.objects.filter(
                    pk=self.proprietaire.pk,
                ).update(
                    email=None,
                    email_verifie_le=timezone.now(),
                )

        self.proprietaire.refresh_from_db()
        self.assertIsNone(self.proprietaire.email_verifie_le)
        self.assertEqual(self.proprietaire.email, "awa@example.com")

    def test_etat_verification_distinct_de_activation(self):
        self.assertFalse(self.proprietaire.email_est_verifie)

        self.proprietaire.email_verifie_le = timezone.now()
        self.proprietaire.full_clean()
        self.proprietaire.save(update_fields=[
            "email_verifie_le",
            "modifie_le",
        ])

        self.proprietaire.refresh_from_db()
        self.assertTrue(self.proprietaire.email_est_verifie)

        self.proprietaire.actif = False
        self.proprietaire.save(update_fields=[
            "actif",
            "modifie_le",
        ])

        self.proprietaire.refresh_from_db()

        # Une suspension ne supprime pas la preuve de vérification.
        # Cela ne signifie pas que l'accès reste autorisé.
        self.assertTrue(self.proprietaire.email_est_verifie)
        self.assertFalse(self.proprietaire.actif)

    def test_compteurs_initialement_neutres(self):
        self.assertIsNone(
            self.proprietaire.code_dernier_envoi_le,
        )
        self.assertIsNone(
            self.proprietaire.codes_fenetre_debut,
        )
        self.assertEqual(
            self.proprietaire.codes_envois_fenetre,
            0,
        )
        self.assertEqual(
            self.proprietaire.codes_echecs_fenetre,
            0,
        )
        self.assertIsNone(
            self.proprietaire.codes_bloque_jusqua,
        )

    # --------------------------------------------------
    # Demandes de codes
    # --------------------------------------------------
    def test_demande_initiale_uuid_et_expiration(self):
        avant = timezone.now()
        demande = self.creer_demande()
        apres = timezone.now()

        demande.refresh_from_db()

        self.assertIsInstance(demande.pk, uuid.UUID)
        self.assertEqual(
            demande.proprietaire_id,
            self.proprietaire.pk,
        )
        self.assertEqual(
            demande.usage,
            UsageCodeEmail.INSCRIPTION,
        )
        self.assertEqual(
            demande.email_destinataire,
            "awa@example.com",
        )
        self.assertEqual(
            demande.code_hache,
            self.empreinte_test,
        )
        self.assertNotEqual(demande.code_hache, "123456")
        self.assertEqual(demande.tentatives, 0)
        self.assertIsNone(demande.envoye_le)
        self.assertIsNone(demande.utilise_le)
        self.assertIsNone(demande.invalide_le)

        self.assertGreaterEqual(
            demande.expire_le,
            avant + timedelta(minutes=5),
        )
        self.assertLessEqual(
            demande.expire_le,
            apres + timedelta(minutes=5),
        )

        # Une demande non envoyée n'est pas utilisable.
        self.assertFalse(demande.est_utilisable)

    def test_etats_utilisables_et_non_utilisables(self):
        maintenant = timezone.now()
        demande = self.creer_demande(
            envoye_le=maintenant,
            expire_le=maintenant + timedelta(minutes=5),
        )

        cas = (
            {
                "nom": "envoye",
                "envoye_le": maintenant,
                "utilise_le": None,
                "invalide_le": None,
                "tentatives": 0,
                "attendu": True,
            },
            {
                "nom": "non_envoye",
                "envoye_le": None,
                "utilise_le": None,
                "invalide_le": None,
                "tentatives": 0,
                "attendu": False,
            },
            {
                "nom": "deja_utilise",
                "envoye_le": maintenant,
                "utilise_le": maintenant,
                "invalide_le": None,
                "tentatives": 0,
                "attendu": False,
            },
            {
                "nom": "invalide",
                "envoye_le": maintenant,
                "utilise_le": None,
                "invalide_le": maintenant,
                "tentatives": 0,
                "attendu": False,
            },
            {
                "nom": "quatre_echecs",
                "envoye_le": maintenant,
                "utilise_le": None,
                "invalide_le": None,
                "tentatives": 4,
                "attendu": True,
            },
            {
                "nom": "cinq_echecs",
                "envoye_le": maintenant,
                "utilise_le": None,
                "invalide_le": None,
                "tentatives": 5,
                "attendu": False,
            },
        )

        for cas_test in cas:
            with self.subTest(etat=cas_test["nom"]):
                demande.envoye_le = cas_test["envoye_le"]
                demande.utilise_le = cas_test["utilise_le"]
                demande.invalide_le = cas_test["invalide_le"]
                demande.tentatives = cas_test["tentatives"]

                with patch(
                    "credit.models.timezone.now",
                    return_value=maintenant,
                ):
                    self.assertEqual(
                        demande.est_utilisable,
                        cas_test["attendu"],
                    )

    def test_expiration_a_la_limite_exacte(self):
        expiration = timezone.now() + timedelta(minutes=5)

        demande = self.creer_demande(
            envoye_le=timezone.now(),
            expire_le=expiration,
        )

        with patch(
            "credit.models.timezone.now",
            return_value=expiration - timedelta(seconds=1),
        ):
            self.assertFalse(demande.est_expire)
            self.assertTrue(demande.est_utilisable)

        with patch(
            "credit.models.timezone.now",
            return_value=expiration,
        ):
            self.assertTrue(demande.est_expire)
            self.assertFalse(demande.est_utilisable)

    # --------------------------------------------------
    # Contraintes en base
    # --------------------------------------------------
    def test_tentatives_hors_limites_refusees(self):
        for tentatives in (-1, 6):
            with self.subTest(tentatives=tentatives):
                erreur_attendue = (
                    DataError
                    if connection.vendor == "mysql" and tentatives == -1
                    else IntegrityError
                )
                with self.assertRaises(erreur_attendue):
                    with transaction.atomic():
                        self.creer_demande(
                            tentatives=tentatives,
                        )

        self.assertEqual(
            CodeVerificationEmail.objects.count(),
            0,
        )

    def test_usage_invalide_refuse(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.creer_demande(usage="inconnu")

        self.assertEqual(
            CodeVerificationEmail.objects.count(),
            0,
        )

    def test_empreinte_et_destinataire_vides_refuses(self):
        for champ in ("code_hache", "email_destinataire"):
            with self.subTest(champ=champ):
                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        self.creer_demande(**{champ: ""})

        self.assertEqual(
            CodeVerificationEmail.objects.count(),
            0,
        )

    def test_demande_protege_suppression_proprietaire(self):
        demande = self.creer_demande()

        with self.assertRaises(ProtectedError):
            self.proprietaire.delete()

        self.assertTrue(
            Proprietaire.objects.filter(
                pk=self.proprietaire.pk,
            ).exists()
        )
        self.assertTrue(
            CodeVerificationEmail.objects.filter(
                pk=demande.pk,
            ).exists()
        )