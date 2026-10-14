from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from credit.models import (
    Abonnement,
    OffreAbonnement,
    ParametresAbonnement,
    RegleExpirationAbonnement,
)


class InitialiserParametresAbonnementTests(TestCase):
    def setUp(self):
        ParametresAbonnement.objects.all().delete()

    def _executer(self):
        sortie = StringIO()

        call_command(
            "initialiser_parametres_abonnement",
            stdout=sortie,
            no_color=True,
        )

        return sortie.getvalue()

    def test_creation_avec_valeurs_par_defaut(self):
        sortie = self._executer()

        self.assertEqual(
            ParametresAbonnement.objects.count(),
            1,
        )

        parametres = ParametresAbonnement.objects.get(pk=1)

        self.assertTrue(parametres.essai_active)
        self.assertEqual(parametres.duree_essai_jours, 30)
        self.assertEqual(
            parametres.regle_expiration,
            RegleExpirationAbonnement.DELAI_GRACE,
        )
        self.assertEqual(parametres.duree_grace_jours, 3)
        self.assertEqual(
            parametres.duree_grace_effective_jours,
            3,
        )
        self.assertEqual(
            parametres.seuil_expiration_jours,
            7,
        )
        self.assertIsNone(parametres.modifie_par_id)

        self.assertIn(
            "Configuration des abonnements créée.",
            sortie,
        )

        self.assertEqual(OffreAbonnement.objects.count(), 0)
        self.assertEqual(Abonnement.objects.count(), 0)

    def test_configuration_existante_conservee_integralement(self):
        administrateur = (
            get_user_model().objects.create_user(
                username="admin_test_initialisation_abonnement",
                password=None,
                is_active=True,
                is_staff=True,
                is_superuser=True,
            )
        )

        ParametresAbonnement.objects.create(
            pk=1,
            essai_active=False,
            duree_essai_jours=14,
            regle_expiration=(
                RegleExpirationAbonnement.LECTURE_SEULE
            ),
            duree_grace_jours=5,
            seuil_expiration_jours=4,
            renouvellement_anticipe_autorise=False,
            modifie_par=administrateur,
        )

        avant = (
            ParametresAbonnement.objects
            .values()
            .get(pk=1)
        )

        sortie = self._executer()

        apres = (
            ParametresAbonnement.objects
            .values()
            .get(pk=1)
        )

        self.assertEqual(apres, avant)
        self.assertEqual(
            ParametresAbonnement.objects.count(),
            1,
        )
        self.assertIn(
            "conservée sans modification",
            sortie,
        )

    def test_second_appel_ne_change_pas_la_configuration(self):
        self._executer()

        avant = (
            ParametresAbonnement.objects
            .values()
            .get(pk=1)
        )

        self._executer()

        apres = (
            ParametresAbonnement.objects
            .values()
            .get(pk=1)
        )

        self.assertEqual(apres, avant)
        self.assertEqual(
            ParametresAbonnement.objects.count(),
            1,
        )

    def test_echec_validation_annule_la_creation(self):
        with patch.object(
            ParametresAbonnement,
            "full_clean",
            side_effect=ValidationError(
                "Erreur de validation simulée."
            ),
        ):
            with self.assertRaisesMessage(
                CommandError,
                "Erreur de validation simulée.",
            ):
                self._executer()

        self.assertFalse(
            ParametresAbonnement.objects.exists(),
        )